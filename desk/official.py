"""Finds the official page behind a story, such as an NSA statement that news articles link to.

Many agencies block automated readers, so the page itself often cannot be opened. What can be checked: how many of the
articles link to it, and whether its address and link text are about this story. It is shown to the reader and labelled as
such. It never counts towards "confirmed"."""
import html
import re
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from . import net, verify
from .text import clean_url, host, on_domain, strip_html, tokens

OFFICIAL = re.compile(r"(\.gov|\.mil|\.gov\.\w\w|\.europa\.eu|\.int)$")
NOT_A_SOURCE = re.compile(r"(^|\.)(x|twitter|facebook|linkedin|youtube|youtu|instagram|threads|reddit|wikipedia|bsky|t|google|apple|amazon|amzn|tiktok|whatsapp|telegram|substack|medium|github|archive)\.\w+$")
ALIAS = {"house": "congress", "senate": "congress", "parliament": "parliament", "europa": "eu"}
SERVICE_PAGE = re.compile(r"/(support|help|contact|login|log-in|sign-?in|privacy|terms|about|careers|faq|subscribe|newsletter)[\w-]*/?$", re.I)
_robots = {}


def allowed(url):
    h = host(url)
    if h not in _robots:
        r = RobotFileParser()
        try:
            r.parse(net.request(f"https://{h}/robots.txt", retries=0).decode("utf-8", "replace").splitlines())
        except (net.HttpError, ValueError):
            r.parse([])
        _robots[h] = r
    return _robots[h].can_fetch(net.UA, url)


def links_in(page, base):
    """{address: link text} for links to other sites that point at a page, not at a home page."""
    out = {}
    for h, text in re.findall(r"""(?is)<a\b[^>]*?href=["']([^"'#]+)["'#][^>]*>(.*?)</a>""", page):
        url = clean_url(urljoin(base, html.unescape(h)))
        if url and host(url).split(".")[-2:] != host(base).split(".")[-2:] and len(urlsplit(url).path.strip("/")) > 5:
            out[url] = (out.get(url, "") + " " + strip_html(text)).strip()
    return out


def words(url, text=""):
    return set(tokens(re.sub(r"[^A-Za-z0-9]+", " ", urlsplit(url).path) + " " + text))


def choose(story, cited, weigh, news_domains=(), companies=()):
    """cited: {address: {publisher: link text}}. Returns the address that is most clearly the source of this story, or None."""
    about = set(tokens(" ".join([story["headline"], story["claim"], story["summary"]] + [e["title"] + " " + e.get("text", "") for e in story["evidence"]])))
    named = set(re.findall(r"\w+", " ".join(story["headline"].split()[:4]).lower()))  # who it is about comes first in a headline
    best, top = None, 0
    for url, by in cited.items():
        h = host(url)
        if NOT_A_SOURCE.search(h) or on_domain(url, news_domains) or SERVICE_PAGE.search(urlsplit(url).path):
            continue
        labels = {ALIAS.get(x, x) for x in re.split(r"[.-]", h)[:-1]}
        mine = bool(labels & named)  # nsa.gov for a story about the NSA
        if on_domain(url, companies) and not mine:
            continue  # another company's statement, mentioned in passing
        shared = {w for w in words(url, " ".join(by.values())) & about if w not in labels}
        if OFFICIAL.search(h) or mine:
            good = len(shared) >= 2 and (mine or len(by) >= 2) or len(shared) >= 1 and len(by) >= 3
        else:
            good = len(shared) >= 2 and len(by) >= 2  # for example the researchers who found a flaw
        score = sum(map(weigh, shared)) + 6 * (len(by) - 1) + 6 * mine
        if good and score > top:
            best, top = url, score
    return best


def name_of(url, collector):
    p, _ = collector.publisher(url)
    if p:
        return p["name"]
    for domain, name in {"house.gov": "US House of Representatives", "senate.gov": "US Senate", "defense.gov": "US Defense Department"}.items():
        if on_domain(url, [domain]):
            return name
    label = host(url).removeprefix("www.").split(".")
    if label[0] == "governor" and len(label) == 3:
        return "Governor of " + label[1].capitalize()
    return label[-2].upper() if len(label) == 2 and len(label[0]) <= 4 else ".".join(label)


def find(desk, story, limit=6):
    """Sets story["official"] = {name, url, by, opened} if the articles lead to one."""
    story.pop("official", None)  # the wording or the rules may have changed since
    about = set(re.findall(r"\w{3,}", story["headline"].lower()))
    direct = [e for e in story["evidence"] if verify.is_direct(e) and set(re.findall(r"\w{3,}", e["publisher"].lower())) & about]
    if direct or story["status"] == verify.DISPUTED:
        return
    cited, read = {}, 0
    for e in verify.strongest_first(story, desk.cfg["roundup"]["strongest_news"]):
        if e["kind"] != "news" or "//x.com/" in e["url"] or read >= limit:
            continue
        try:
            if not allowed(e["url"]):
                continue
            page = net.request(e["url"], retries=0).decode("utf-8", "replace")
        except (net.HttpError, ValueError):
            continue
        read += 1
        for url, text in links_in(page, e["url"]).items():
            cited.setdefault(url, {})[e["publisher"]] = text
    news = [d for p in desk.cfg["trusted"] if p.get("kind") != "authority" for d in p["domains"]]
    url = choose(story, cited, desk.weigh, news, [d for p in desk.cfg["companies"] for d in p["domains"]])
    if not url:
        return
    try:
        opened = bool(allowed(url) and net.request(url, retries=0))
    except (net.HttpError, ValueError):
        opened = False
    story["official"] = {"name": name_of(url, desk.c), "url": url, "by": sorted(cited[url]), "opened": opened}
    desk.log(f" official  {story['official']['name']}  {url}  (linked by {', '.join(cited[url])}{'' if opened else '; could not be opened'})")
