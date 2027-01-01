import json, re, sys, html
sys.path.insert(0, ".")
from desk import net
from urllib.parse import urlsplit, urljoin
for s in json.load(open("bt/arts.json")):
    print("STORY", s["h"])
    for p, u in s["u"]:
        try: b = net.request(u).decode("utf-8", "replace")
        except Exception as e: print("ART blocked", p); continue
        out = []
        for h, t in re.findall(r'(?is)<a\b[^>]*?href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', b):
            h = html.unescape(h); host = (urlsplit(h).hostname or "")
            if re.search(r"(\.gov|\.mil|\.gov\.uk|europa\.eu)$", host) or re.search(r"(anthropic|openai|wakefield)\.", host): out.append((h[:170], re.sub(r"\s+", " ", re.sub("<[^>]+>", "", t)).strip()[:70]))
        print("ART", p, len(b), "OFFICIAL", len(out))
        for x in list(dict.fromkeys(out))[:10]: print("   OL", *x, sep=" | ")
