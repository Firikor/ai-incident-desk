import json, re, sys, html
sys.path.insert(0, ".")
from desk import net
from desk.collect import read_x_post, parse_feed
for u in json.load(open("bt/urls.json")):
    try:
        if "//x.com/" in u:
            p = read_x_post(u); print("LINK ok", u, "|", p["handle"], "|", p["text"][:110].replace("\n", " "))
        else:
            b = net.request(u).decode("utf-8", "replace"); t = re.search(r"(?is)<title[^>]*>(.*?)</title>", b); print("LINK ok", u, "|", html.unescape(re.sub(r"\s+", " ", t.group(1)))[:110] if t else "no title")
    except Exception as e: print("LINK FAIL", u, "|", re.sub(r"[^\x20-\x7e]", "", repr(e))[:40])
for u in """https://www.nsa.gov/DesktopModules/ArticleCS/RSS.ashx?ContentType=1&Site=920&max=20
https://www.nsa.gov/Press-Room/Press-Releases-Statements/RSS/
https://www.fcc.gov/news-events/headlines/rss
https://www.fcc.gov/rss.xml
https://www.fcc.gov/news-events/daily-digest/rss.xml
https://blog.google/rss/
https://blog.google/technology/safety-security/rss/
https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=1652044&type=8-K&count=10&output=atom""".split():
    try:
        f = parse_feed(net.request(u)); print("FEED", u, len(f), "|", " / ".join(i["title"][:70] for i in f[:3]))
    except Exception as e: print("FEED FAIL", u, re.sub(r"[^\x20-\x7e]", "", repr(e))[:60])
