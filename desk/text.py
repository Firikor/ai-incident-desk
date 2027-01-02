"""Text helpers shared by collection, matching and publishing."""
import html
import math
import re
from collections import Counter
from urllib.parse import urlsplit, urlunsplit

STOP = set("""a an and are as at be been but by can could did do does for from had has have he her his how i if in into is
it its just more new not now of on or our out over says said she so than that the their them then there they this to up us
was we were what when which who will with would you your about after all also any before being via amid latest report
reports first using use used""".split())

AI_TERMS = re.compile(r"""\b(ai|a\.i\.|agi|llms?|gpt[-\w.]*|chatgpt|openai|anthropic|claude|opus|sonnet|fable|mythos|gemini|deepmind|deepseek|qwen|
mistral|llama|grok|xai|copilot|codex|hugging\s?face|chatbots?|deepfakes?|artificial\s+intelligence|machine\s+learning|
neural|agentic|language\s+models?|foundation\s+models?|frontier\s+models?|generative|jailbreak\w*|prompt\s+injection|metr|
arc-agi|benchmarks?|midjourney|perplexity|super\s?intelligence|ai-\w+|sora|cursor|nvidia)\b""", re.I | re.X)

GOVERNMENT = re.compile(r"\b(governments?|ministers?|ministry|senat(e|ors?)|congress\w*|parliament\w*|house (democrats|republicans)|lawmakers?|legislat\w+|white house|downing street|pentagon|"
                        r"president (?!of)\w+|prime minister|governor|regulat\w+|executive order|ai act|online safety act|(new|proposed|draft|signs?|signed|passes|passed) (law|bill|rules?)|laws?|bills?|supreme court|courts?|judge|tribunal|"
                        r"attorneys? general|european (commission|union)|eu|treaty|hearing|testif\w+|export controls?|sanctions?|nsa|cisa|fbi|fca|ftc|doj|nist|aisi|cabinet|state of emergency|cyber emergency)\b", re.I)
SIGNAL_TERMS = {
    "security": re.compile(r"\b(hack\w*|breach\w*|leak\w*|exploit\w*|vulnerabilit\w+|malware|ransomware|stolen|exfiltrat\w+|jailbreak\w*|prompt injection|cve-\d+|zero-day|attack\w*|compromis\w+|backdoor\w*)\b", re.I),
    "record": re.compile(r"\b(record|state[- ]of[- ]the[- ]art|sota|beats?|surpass\w*|outperform\w*|tops|highest score|breakthrough|solve[sd]?|gold medal|leaderboard|proved|proof)\b", re.I),
    "government": GOVERNMENT,
    "capability": re.compile(r"\b(launch\w*|releas\w+|introduc\w+|roll(s|ed|ing)? out|rollout|unveil\w*|announc\w+|debut\w*|open[- ]?(source|weight)\w*|now available|capabilit\w+|can now)\b", re.I),
    "incident": re.compile(r"\b(outage|down|lawsuit|sue[sd]?|suing|alleg\w+|probes?|violat\w+|illegal\w*|halt(s|ed)?|bans?|orders? \w+ to|unauthori[sz]ed|safety incidents?|killed|death|harm\w*|recall\w*|banned|suspend\w*|shut\s?down|wrongful\w*|error|failure|fail(ed|s)|crash\w*|deepfake\w*|scam\w*|fraud|misalign\w*|rogue|deleted|removed|silently|sabotag\w+|investigat\w+)\b", re.I),
    "statement": re.compile(r"\b(warns?|warned|says|said|tells|told|calls (for|on)|pledg\w+|declar\w+|propos\w+|urges?|vows?|demands?|admits?|resign\w*|steps down|quits|predicts?|statement|testif\w+|apologi\w+|risk (report|rating|level)|denies|denied|ceo|co-?founder)\b", re.I),
}
CATEGORIES = tuple(SIGNAL_TERMS)
# What a regulator or safety agency does when something matters to the public.
OFFICIAL_ACTION = re.compile(r"\b(warn\w*|urg(e|es|ed|ing)|alerts?|advis(es|ed|ory|ories)|caution\w*|beware|stay in control|threats?|unsafe|recall\w*|"
                             r"ban(s|ned)?|fin(es|ed)|sue[sd]?|charg(es|ed)|investigat\w+|probe\w*|enforcement|suspend\w*|halt\w*|scams?|fraud\w*|"
                             r"malicious\w*|attack\w*|exploit\w*|vulnerabilit\w+|take action)\b", re.I)
# Business news and routine product posts. Only used to rank leads when no AI key is set.
ROUTINE = re.compile(r"\b(raises?|raised|funding|valuation|series [a-f]|ipo|s-1|shares?|stock|bonds?|debt|loan|revenue|earnings|quarter(ly)?|profit|investors?|invests?|"
                     r"acquir\w+|acquisition|merger|stake|deal|lease|data cent(er|re)s?|gigawatts?|hir(es|ing|ed)|appoints?|ads?|advert\w+|pricing|partner\w*|"
                     r"customers? (stor|use)\w*|how .{3,40} (uses?|helps?|built|is using)|helps|office|webinar|podcast|tips|review|opinion|interview|profile|q&a)\b", re.I)
MAJOR = re.compile(r"\b(openai|anthropic|claude|opus|chatgpt|gpt-\d[\w.]*|google|gemini|deepmind|meta|microsoft|nvidia|xai|grok|deepseek|mistral|amazon|apple|hugging face)\b", re.I)

AI_FIRMS = re.compile(r"\b(openai|anthropic|claude|chatgpt|gpt-\d[\w.]*|gemini|deepmind|xai|grok|deepseek|mistral|hugging face)\b", re.I)  # named alone, these still mean AI; Microsoft or Apple do not


def strip_html(s):
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s or "")
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"\s+", " ", s).strip()


def clip(s, n):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1].rsplit(" ", 1)[0] + "…"


def drop_absences(s):
    """Removes sentences about what a source left out ("He did not mention ..."). They tell the reader nothing."""
    s = re.sub(r",?\s+(?:but|and|though|although)\s+(?:it\s+)?(?:do|does|did) not (?:mention|specify|state|provide|include|detail|elaborate)\w*\b[^.!?]*", "", s or "", flags=re.I)
    keep = [x for x in re.split(r"(?<=[.!?])\s+", s) if not re.search(
        r"\b(?:(?:do|does|did) not|doesn't|didn't|no) (?:mention|specify|state|say|provide|include|detail|elaborate)\w*\b|\bnot (?:mentioned|specified|stated) in\b"
        r"|\bno (?:further|other|additional) (?:details|information)\b", x, re.I)]
    return " ".join(keep)


def tokens(s):
    out = []
    for w in re.findall(r"[a-z0-9][a-z0-9.+-]*", re.sub("[\u2010-\u2013]", "-", (s or "").lower().replace("’", "'"))):  # AI likes odd hyphens
        w = w.strip(".-+")
        if len(w) < 2 or w in STOP:
            continue
        if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.append(w)
    return out


def jaccard(a, b):
    a, b = set(tokens(a)), set(tokens(b))
    return len(a & b) / len(a | b) if a and b else 0.0


def numbers(s):
    """Figures in a text, so that a summary can be refused if it states one that no source states. An amount of money
    counts with its currency too: $5,000 is not £5,000."""
    return {n.replace(",", "").replace(" ", "").rstrip(".") for n in re.findall(r"\d[\d,]*(?:\.\d+)?|[$£€¥]\s?\d[\d,]*(?:\.\d+)?", s or "")} \
        | {n.replace(",", "").rstrip(".") for n in re.findall(r"(?<=[$£€¥])\s?(\d[\d,]*(?:\.\d+)?)", s or "")}


def normal(s):
    s = (s or "").lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    # A full stop only counts inside a word or number (5.5), not where a sentence happens to end.
    return [w for w in (w.strip(".'") for w in re.sub(r"[^a-z0-9%$.' ]+", " ", re.sub(r"\s+", " ", s)).split()) if w]


def names(s):
    """Capitalised words and anything with a digit: who and what a headline is about."""
    return set(tokens(" ".join(re.findall(r"\b(?:[A-Z][\w.&'-]*|\w*\d[\w.-]*)", (s or "").replace("’", "'")))))


COMMON_NAMES = {"prime minister", "white house", "chief executive", "united states", "united kingdom", "european union", "new year", "big tech"}
CALENDAR = set("monday tuesday wednesday thursday friday saturday sunday january february march april may june july august september october november december".split())


def foreign_names(s, known):
    """Names in s that the known text does not contain. Free models sometimes fill in a name from memory, such as last
    year's prime minister. Spelling out an abbreviation that the text does use is fine."""
    s = (s or "").replace("’", "'")
    words = s.split()
    if sum(w[:1].isupper() for w in words) > 0.8 * len(words) and len(words) > 5:
        return []  # a headline in title case: capitals say nothing here
    have, short = set(tokens(known)) | set(normal(known)), {w.replace(".", "") for w in re.findall(r"\b[A-Z][A-Z.]+\b", known or "")}
    out = []
    cap = r"[A-Z][\w'-]*[a-z][\w'-]*"
    for run in re.findall(rf"{cap}(?:\s+(?:(?:of|for|and|the)\s+)*{cap})+", s):
        ws = [re.sub(r"'s?$", "", w) for w in run.split()]
        ws = ws[1:] if ws[0] in ("The", "A", "An") else ws
        # The abbreviation must be spelled out in full: "RS" inside "RSI" does not vouch for a person with those initials.
        spelled = set()
        for i in range(len(ws)):
            for j in range(i + 2, len(ws) + 1):
                part = ws[i:j]
                if part[0][0].isupper() and part[-1][0].isupper() and {"".join(w[0] for w in part if w[0].isupper()), "".join(w[0] for w in part).upper()} & short:
                    spelled |= set(range(i, j))
        caps = [i for i, w in enumerate(ws) if w[0].isupper()]
        for i, j in zip(caps, caps[1:]):
            a, b = ws[i], ws[j]
            if any(set(tokens(w)) & have or w.lower() in have or w.lower() in CALENDAR for w in (a, b)) or f"{a} {b}".lower() in COMMON_NAMES:
                continue
            if not {i, j} <= spelled:
                out.append(f"{a} {b}")
    return out


def keep_qualifiers(s, known):
    """Puts back a dropped "incoming", "former" or "acting": without it, somebody is given a job they do not hold."""
    for m in re.finditer(r"\b((?i:incoming|outgoing|former|acting|interim))\s+([A-Z][\w'.-]*\s+[A-Z][\w'-]*)", known or ""):
        word, title = m.group(1).lower(), re.escape(m.group(2))
        bare = rf"(?<!{word} )(?<!{word.capitalize()} )\b{title}\b"
        if not re.search(bare, known):
            s = re.sub(bare, lambda t: (word if t.start() else word.capitalize()) + " " + t.group(0), s or "")
    return s


def versions(s):
    """Model versions such as gpt-6.2 or 5.6. Two headlines naming different versions are about different things."""
    return set(re.findall(r"\b\d{1,2}\.\d{1,2}\b", s or ""))


def contains_quote(source, quote):
    q, s = normal(quote), normal(source)
    return len(q) >= 3 and any(s[i:i + len(q)] == q for i in range(len(s) - len(q) + 1))


def host(url):
    return (urlsplit(url).hostname or "").lower()


def on_domain(url, domains):
    h = host(url)
    return any(h == d or h.endswith("." + d) for d in domains)


def clean_url(url):
    """Drop tracking parameters so that the same article is only counted once."""
    p = urlsplit(html.unescape((url or "").strip()))
    if p.scheme not in ("http", "https") or not p.hostname:
        return ""
    keep = "&".join(q for q in p.query.split("&") if q and not re.search(r"token|gift", q.split("=")[0] + q.split("=")[-1][:20], re.I) and not re.match(r"(utm_|at_|ref=|ref_|source=|cmp|ftag|smid|mod=|taid|accesstoken|sharetype|share|traffic_source|token|st=|reflink|unlocked_article_code|gift|syn-|srnd|itid|leadsource|segmentid|embedded-checkout)", q, re.I))
    return urlunsplit(("https", p.netloc.lower(), p.path, keep, ""))


USER_PAGE = re.compile(r"https://(github\.com|huggingface\.co)/.+/(issues|discussions|pull)\b")  # written by users, on a company's page
X_LINK = re.compile(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/(\w{1,20})/status/(\d{5,25})", re.I)


def x_post(text):
    m = X_LINK.search(text or "")
    return (m.group(1), f"https://x.com/{m.group(1)}/status/{m.group(2)}") if m else None


class Index:
    """Scores trusted headlines against a claim; rare shared words count for more."""

    def __init__(self, docs):
        self.docs = [(d, set(tokens(d["title"] + " " + d.get("snippet", "")))) for d in docs]
        df = Counter(t for _, ts in self.docs for t in ts)
        n = len(self.docs) + 1
        self.idf = lambda t: math.log(1 + n / (1 + df.get(t, 0)))

    def search(self, query, k=8, floor=0.22):
        q = set(tokens(query))
        total = sum(self.idf(t) for t in q) or 1
        hits = []
        for d, ts in self.docs:
            shared = q & ts
            if len(shared) >= 2:
                s = sum(self.idf(t) for t in shared) / total
                if s >= floor:
                    hits.append((s, d))
        hits.sort(key=lambda h: -h[0])
        return [d for _, d in hits[:k]]
