"""Reads every source and turns it into leads (things to check) and trusted headlines (things to check against)."""
import hashlib
import html
import json
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urljoin
from zoneinfo import ZoneInfo

from . import net
from .text import USER_PAGE, X_LINK, clean_url, clip, host, on_domain, strip_html, x_post

SHARED_HOSTS = {"substack", "github", "medium", "youtube", "wordpress", "blogspot", "google", "arxiv", "linkedin", "reddit", "twitter"}


SPEAKS = r" (says|said|confirms|admits|announces|apologi[sz]es|releases|launches|unveils|discloses|acknowledges|denies)\b"


def sid(url):
    return hashlib.sha1(url.encode()).hexdigest()[:14]


MONTHS = {m: n for n, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


def when(s):
    """Reads the date formats that feeds really use, not only the ones the standards allow. None if there is no date."""
    s = re.sub(r"\s+", " ", s or "").strip()
    if not s:
        return None
    standard = re.match(r"([A-Za-z]{3,9},? )?\d{1,2} [A-Za-z]{3} \d{2,4} \d", s)  # the mail parser guesses wrongly at anything else
    for read in ([parsedate_to_datetime] if standard else []) + [lambda x: datetime.fromisoformat(x.replace("Z", "+00:00"))]:
        try:
            d = read(s)
            return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
        except (ValueError, TypeError, IndexError):
            continue
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)? ([A-Za-z]{3})[a-z]*\.?,? (20\d\d)", s)
    day, month, year = m.groups() if m else (None, None, None)
    if not m:
        m = re.search(r"\b([A-Za-z]{3})[a-z]*\.? (\d{1,2})(?:st|nd|rd|th)?,? (20\d\d)", s)
        month, day, year = m.groups() if m else (None, None, None)
    if not m:
        m = re.search(r"\b(20\d\d)-(\d\d)-(\d\d)", s)
        year, month, day = m.groups() if m else (None, None, None)
    if not m:
        m = re.search(r"\b(\d{1,2})/(\d{1,2})/(20\d\d)", s)
        if m and int(m.group(2)) > 12:
            month, day, year = m.groups()  # American order
        elif m:
            day, month, year = m.groups()
    if not m:
        return None
    clock = re.search(r"\b(\d{1,2}):(\d\d)", s)
    pm = re.search(r"\bp\.?m\b", s, re.I)
    try:
        month = int(month) if month.isdigit() else MONTHS[month.lower()]
        h, mi = (int(clock.group(1)), int(clock.group(2))) if clock else (0, 0)
        return datetime(int(year), month, int(day), h + 12 if pm and h < 12 else h, mi, tzinfo=timezone.utc).timestamp()
    except (ValueError, KeyError):
        return None


def parse_feed(raw):
    """RSS or Atom to plain dicts. Falls back to reading item by item if the file is damaged."""
    if b"<!ENTITY" in raw[:4000]:
        raise ValueError("feed declares XML entities")
    try:
        nodes = [n for n in ET.fromstring(raw.lstrip()).iter() if n.tag.split("}")[-1] in ("item", "entry")]
    except ET.ParseError:
        nodes = []
        head = re.search(rb"<(?:rss|feed|rdf:RDF)\b[^>]*>", raw)
        ns = b" ".join(re.findall(rb'xmlns(?::\w+)?="[^"]*"', head.group(0))) if head else b""
        for m in re.finditer(rb"<(item|entry)\b.*?</\1>", raw, re.S):
            try:
                nodes.append(ET.fromstring(b"<r " + ns + b">" + m.group(0) + b"</r>")[0])
            except ET.ParseError:
                continue
        if not nodes:
            raise ValueError("not a readable feed")
    out = []
    for n in nodes:
        f = {}
        for c in n:
            tag = c.tag.split("}")[-1]
            if tag == "link" and c.get("href"):
                if c.get("rel", "alternate") == "alternate":
                    f["link"] = c.get("href")
            elif tag == "content" and c.get("url"):
                continue
            else:
                f.setdefault(tag, "".join(c.itertext()))
        link = clean_url(f.get("link") or f.get("guid") or f.get("id") or "")
        if not link:
            continue
        date = when(f.get("pubDate") or f.get("published") or f.get("updated") or f.get("date"))
        if not date:
            m = re.search(r"(20\d\d)[-/](\d\d)[-/](\d\d)", link)
            date = when("-".join(m.groups())) if m else None
        out.append({"title": strip_html(f.get("title")), "link": link, "date": date,
                    "summary": f.get("description") or f.get("summary") or "",
                    "body": f.get("encoded") or f.get("content") or ""})
    return out


def lead(url, title, source, date, kind="lead", text="", x=None, ai=False):
    s = {"id": sid(url), "url": url, "title": clip(title, 300), "text": clip(text, 600), "source": source,
         "kind": kind, "date": date, "ai": ai}
    if x:
        s["x_handle"], s["x_url"] = x
    return s


def doc(url, title, snippet, pub, kind, date):
    return {"id": sid(url), "url": url, "title": clip(title, 300), "snippet": clip(snippet, 320),
            "publisher": pub["name"], "group": pub.get("group", pub["name"]), "kind": kind, "date": date}


class Collector:
    def __init__(self, cfg, state, now=None):
        self.cfg, self.state, self.now = cfg, state, now or time.time()
        self.publishers = [(p, p.get("kind", "news")) for p in cfg["trusted"]] + [(p, "company") for p in cfg["companies"]]

    def publisher(self, url):
        if USER_PAGE.match(url or ""):
            return None, None
        owner = re.match(r"https://github\.com/([\w-]+)/", url or "")
        for p, kind in self.publishers:
            if on_domain(url, p["domains"]) or (owner and owner.group(1).lower() in p.get("github", [])):
                return p, kind
        return None, None

    def own_site(self, url, title):
        """An organisation's own website speaks for that organisation: fireworks.ai for a story about Fireworks."""
        label = (host(url).removeprefix("www.").split(".") or [""])
        label = label[-3] if len(label) > 2 and label[-2] in ("co", "com", "org", "gov", "ac") else label[-2] if len(label) > 1 else ""
        if len(label) > 3 and label not in SHARED_HOSTS and re.search(r"\b" + re.escape(label) + r"\b", re.sub(r"[^\w ]", "", title), re.I):
            return {"name": label.capitalize() + " (own site)", "domains": [host(url)]}, "company"
        return None, None

    # Each reader returns (leads, trusted headlines).
    def read_publisher(self, p, kind, feed=None):
        if feed:
            items = parse_feed(net.request(feed))
        else:
            items = self.read_page(p)
        leads, docs = [], []
        for i in items[:60]:
            if not i["title"]:
                continue
            snip = strip_html(i["summary"])
            leads.append(lead(i["link"], i["title"], p["name"], i["date"], kind, snip,
                              ai=kind == "company" and p["name"] not in ("Microsoft", "NVIDIA", "Google") or p.get("ai_only", False)))
            if on_domain(i["link"], p["domains"]):
                docs.append(doc(i["link"], i["title"], snip, p, kind, i["date"]))
        return leads, docs

    def read_page(self, p):
        """For companies that offer no feed: reads the links on their news page."""
        page = net.request(p["page"]).decode("utf-8", "replace")
        out, seen = [], set()
        for block in re.split(r"<(?:article|li)\b", page)[1:]:
            m = re.search(r'<a\b[^>]*href="([^"]+)"[^>]*>(?:\s*<(?!/a|a\b)[^>]*>)*?\s*<h[1-4]\b[^>]*>(.*?)</h[1-4]>', block, re.S)
            link = urljoin(p["page"], html.unescape(m.group(1))) if m else ""
            if not link or link in seen or not on_domain(link, p["domains"]):
                continue
            seen.add(link)
            shown = re.search(r">\s*([A-Z][a-z]{2})[a-z]* (\d{1,2}), (20\d\d)", block)
            about = re.search(r"<p\b[^>]*>(?!\s*<a)(.*?)</p>", block[m.end():], re.S)
            out.append({"title": strip_html(m.group(2)), "link": link, "body": "", "summary": about.group(1) if about else "",
                        "date": when(f"{shown.group(2)} {shown.group(1)} {shown.group(3)} 00:00:00 +0000") if shown else None})
        if not out:
            raise ValueError("no news links found on the page; its layout may have changed")
        return out

    def read_techmeme(self, src):
        leads, docs = [], []
        for i in parse_feed(net.request(src["url"])):
            m = re.search(r'<b>\s*<a\s+href="([^"]+)"[^>]*>(.*?)</a>\s*</b>(.*)', i["summary"], re.S | re.I)
            if m:
                self.techmeme_item(m.groups(), i["date"], leads, docs)
        return leads, docs

    def read_techmeme_page(self, src):
        """Techmeme's list of every headline of the last few days. The feed only holds the newest 15, too few for a few runs a day."""
        page, leads, docs = net.request(src["url"]).decode("utf-8", "replace"), [], []
        row = r'^\s*<td>\s*(\d+):(\d\d) ([AP])M.*?pml="(\d\d)(\d\d)(\d\d)p\d+".*?</cite>.*?<a\b[^>]*?href="([^"]+)"[^>]*>(.*?)</a>()'
        for m in filter(None, (re.match(row, r, re.S | re.I) for r in re.split(r'<tr class="ritem">', page, flags=re.I)[1:])):
            hour, minute, half, *day = m.groups()[:6]
            t = datetime(2000 + int(day[0]), int(day[1]), int(day[2]), int(hour) % 12 + 12 * (half.upper() == "P"), int(minute), tzinfo=ZoneInfo("America/New_York"))
            self.techmeme_item(m.groups()[6:], min(t.timestamp(), self.now), leads, docs)
        if len(leads) < 15:
            raise ValueError("too few headlines found; the page layout may have changed")
        return leads, docs

    def techmeme_item(self, m, date, leads, docs):
        url, title, extra = clean_url(html.unescape(m[0])), strip_html(m[1]), strip_html(m[2]).lstrip("—- ")
        if not url:
            return
        p, kind = self.publisher(url)
        x = x_post(url)
        if not p and not x:  # Techmeme's editors chose this link, so its address can be trusted to be the real one
            p, kind = self.own_site(url, title)
        if x and not p:
            # "OpenAI says ..." above an X post by one of its staff: the editors vouch that the company is speaking.
            who = next((c for c, k in self.publishers if k == "company" and re.match(re.escape(c["name"]) + SPEAKS, title)), None)
            if who:
                p, kind = dict(who, name=who["name"] + " staff on X", group=who.get("group", who["name"])), "company"
        leads.append(lead(x[1] if x else url, title, f"{p['name']} via Techmeme" if p else "Techmeme", date, kind or "lead", extra, x))
        if p:
            docs.append(doc(x[1] if x else url, title, extra, p, kind, date))

    def read_newsletter(self, src):
        """Newsletters that recap AI Twitter: every paragraph that links an X post becomes a lead."""
        leads, used = [], set()
        for i in parse_feed(net.request(src["url"]))[:4]:
            if i["date"] and self.now - i["date"] > 3 * 86400:
                continue
            for m in re.finditer(r"<(li|p)\b[^>]*>(.*?)</\1>", i["body"] or i["summary"], re.S):
                x, words = x_post(html.unescape(m.group(2))), strip_html(m.group(2))
                if not x or x[1] in used or len(words) < 40:
                    continue
                used.add(x[1])
                # The number inside an X link encodes when the post was made.
                posted = ((int(x[1].rsplit("/", 1)[1]) >> 22) + 1288834974657) / 1000
                leads.append(lead(x[1], clip(words, 280), src["name"], posted if posted < self.now else i["date"], "lead", words, x, ai=True))
        return leads, []

    def read_feed(self, src):
        leads = []
        for i in parse_feed(net.request(src["url"]))[:30]:
            x = x_post(i["link"]) or x_post(html.unescape(i["summary"]))
            leads.append(lead(i["link"], i["title"] or strip_html(i["summary"]), src["name"], i["date"], "lead", strip_html(i["summary"]), x))
        return leads, []

    def read_hn(self, src):
        """Everything readers voted up, on any topic; the relevance filter comes later. X links are stored there under either name."""
        base = "https://hn.algolia.com/api/v1/search_by_date?tags=story&hitsPerPage=100"
        if src.get("in_url"):
            hits = []
            for site in ("x.com", "twitter.com"):
                hits += net.get_json(f"{base}&query={site}&restrictSearchableAttributes=url").get("hits", [])
        else:
            hits = net.get_json(f"{base}&numericFilters=points%3E{int(src['min_points'])}").get("hits", [])
        leads, docs = [], []
        for h in hits:
            link, title, points = clean_url(h.get("url")), h.get("title"), int(h.get("points") or 0)
            x, date = x_post(link), when(h.get("created_at"))
            if not link or (src.get("in_url") and not x):
                continue
            # By 80 points moderators and readers have seen the title, so it can stand for the page it links to.
            p, kind = self.publisher(link) if points >= 80 else (None, None)
            s = lead(x[1] if x else link, title, f"{p['name']} via Hacker News" if p else "Hacker News", date, kind or "lead", "", x)
            s["points"] = points
            leads.append(s)
            if p:
                # Kept apart from the same page found elsewhere, whose headline may say more. One outlet still counts once.
                s["id"] = sid("hn " + link)
                docs.append(dict(doc(link, title, "", p, kind, date), id=s["id"]))
        return leads, docs

    def read_bluesky(self, src):
        url = f"https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed?actor={quote(src['actor'])}&limit=30&filter=posts_no_replies"
        leads = []
        for e in net.get_json(url).get("feed", []):
            post = e.get("post", {})
            if e.get("reason") or post.get("author", {}).get("handle") != src["actor"]:
                continue  # a repost
            rec, ext = post.get("record", {}), (post.get("embed") or {}).get("external") or {}
            words = rec.get("text", "")
            link = f"https://bsky.app/profile/{src['actor']}/post/{post.get('uri', '').rsplit('/', 1)[-1]}"
            leads.append(lead(link, words, src["name"], when(rec.get("createdAt")), "lead",
                              f"{words} {ext.get('title', '')} {ext.get('description', '')}", x_post(ext.get("uri", ""))))
        return leads, []

    def read_x_api(self, key):
        """Optional. Official X search, spread over the month so the budget is never passed."""
        t = datetime.fromtimestamp(self.now, timezone.utc)
        month, spend = t.strftime("%Y-%m"), self.state["x_api"]
        if spend.get("month") != month:
            spend.update(month=month, usd=0.0)
        cost = 10 * 0.005
        allowed = self.cfg["limits"]["x_monthly_budget_usd"] * min(1, (t.day - 1 + t.hour / 24) / 30 + 0.02)
        if spend["usd"] + cost > allowed:
            return [], []
        accounts = list(self.cfg["people"]) + [h for c in self.cfg["companies"] for h in c.get("x", [])]
        turn = spend.get("turn", 0)
        spend["turn"] = turn + 1
        chunk = [accounts[(turn // 2 * 12 + k) % len(accounts)] for k in range(12)]
        q = self.cfg["x_search"] if turn % 2 else "(" + " OR ".join(f"from:{a}" for a in chunk) + ") -is:retweet -is:reply"
        spend["usd"] = round(spend["usd"] + cost, 4)  # counted before the call, so a failure can only overcount
        data = net.get_json(f"https://api.x.com/2/tweets/search/recent?max_results=10&tweet.fields=created_at&query={quote(q)}",
                            headers={"Authorization": f"Bearer {key}"}, retries=0)
        leads = []
        for d in data.get("data", []):
            url = f"https://x.com/i/status/{d['id']}"
            leads.append(lead(url, d["text"], "X", when(d.get("created_at")), "lead", d["text"], ("i", url), ai=True))
        return leads, []

    def run(self, x_key="", pasted=""):
        jobs = []
        for p, k in self.publishers:
            feeds = p.get("feeds") or ([p["feed"]] if "feed" in p else [])
            jobs += [(p["name"] + (f" ({n})" if n > 1 else ""), self.read_publisher, (p, k, f)) for n, f in enumerate(feeds, 1)]
            if "page" in p:
                jobs.append((p["name"], self.read_publisher, (p, k)))
        jobs += [(s["name"], getattr(self, "read_" + s["type"]), (s,)) for s in self.cfg["leads"]]
        if x_key:
            jobs.append(("X API", self.read_x_api, (x_key,)))

        def do(job):
            try:
                return job[0], job[1](*job[2]), None
            except Exception as e:  # one broken source must never stop the others
                return job[0], ([], []), clip(f"{type(e).__name__}: {e}", 160)

        leads, docs, health = [], [], self.state["health"]
        with ThreadPoolExecutor(8) as pool:
            for name, (ls, ds), err in pool.map(do, jobs):
                h = health.setdefault(name, {"last_ok": None})
                h["error"], h["count"] = err, len(ls)
                h["undated"] = sum(s["date"] is None for s in ls)
                if not err:
                    h["last_ok"] = self.now
                    # Undated items cannot be told apart from old ones, so the first visit only takes note of them.
                    first = name not in self.state["met"]
                    self.state["met"][name] = True
                    for s in ls:
                        if s["date"] is None:
                            if first:
                                self.state["seen"].setdefault(s["id"], self.now)
                            s["date"] = self.now
                        s["date"] = min(s["date"], self.now)
                    for d in ds:
                        if d["date"] is None:
                            d["date"] = 0 if first else self.now
                    leads += ls
                    docs += ds
        for name in set(health) - {j[0] for j in jobs}:
            del health[name]
        for m in X_LINK.finditer(pasted or ""):
            url = f"https://x.com/{m.group(1)}/status/{m.group(2)}"
            s = lead(url, url, "Pasted by hand", self.now, "lead", "", (m.group(1), url), ai=True)
            s["pasted"] = True
            leads.append(s)
        return leads, docs


def read_x_post(url):
    """X's free embed service: confirms that a post exists, who wrote it and what it says."""
    d = net.get_json(f"https://publish.x.com/oembed?omit_script=1&dnt=true&url={quote(url, safe='')}")
    body = re.search(r"<p\b[^>]*>(.*?)</p>", d.get("html", ""), re.S)
    handle = (d.get("author_url") or "").rstrip("/").rsplit("/", 1)[-1]
    if not body or not handle:
        raise ValueError("unexpected reply from X")
    return {"handle": handle, "name": clip(d.get("author_name"), 60), "text": clip(strip_html(body.group(1)), 600)}


def search_news(words, days=3):
    """GDELT: a free, open index of world news. Returns (url, title, date)."""
    words = [w for w in re.findall(r"[A-Za-z0-9]+", words) if len(w) > 2][:5]
    if len(words) < 2:
        return []
    q = quote(" ".join(words) + " sourcelang:english")
    raw = net.request(f"https://api.gdeltproject.org/api/v2/doc/doc?query={q}&mode=artlist&format=json&maxrecords=75&timespan={days}d&sort=hybridrel")
    arts = json.loads(raw.decode("utf-8", "replace"), strict=False).get("articles", []) if raw.strip().startswith(b"{") else []
    out = []
    for a in arts:
        try:
            d = datetime.strptime(a.get("seendate", ""), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            d = None
        out.append((clean_url(a.get("url")), strip_html(a.get("title")), d))
    return [o for o in out if o[0] and o[1]]
