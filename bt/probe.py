import sys, re
sys.path.insert(0, ".")
from desk import net
from desk.collect import parse_feed
from desk.text import AI_TERMS
from urllib.parse import urlsplit
for u in """https://www.whitehouse.gov/news/feed/
https://www.whitehouse.gov/presidential-actions/feed/
https://www.whitehouse.gov/feed/
https://www.theguardian.com/technology/artificialintelligenceai/rss
https://www.theguardian.com/politics/rss
https://rss.politico.com/technology.xml
https://rss.politico.com/congress.xml
https://www.politico.eu/section/technology/feed/
https://thehill.com/policy/technology/feed/
https://feeds.npr.org/1019/rss.xml
https://feeds.npr.org/1014/rss.xml
https://www.ofcom.org.uk/rss
https://www.aisi.gov.uk/feed
https://www.aisi.gov.uk/blog/rss.xml
https://www.gov.uk/government/organisations/ai-security-institute.atom
https://www.gov.uk/government/organisations/department-for-science-innovation-and-technology.atom
https://www.gov.uk/search/news-and-communications.atom?keywords=artificial+intelligence&order=updated-newest
https://www.justice.gov/feeds/opa/justice-news.xml
https://www.commerce.gov/feeds/news
https://www.bis.gov/rss.xml
https://news.un.org/feed/subscribe/en/news/all/rss.xml
https://www.europarl.europa.eu/rss/doc/press-releases/en.xml
https://digital-strategy.ec.europa.eu/en/rss.xml
https://fedscoop.com/feed/
https://statescoop.com/feed/
https://defensescoop.com/feed/
https://www.nextgov.com/rss/all/
https://feeds.bbci.co.uk/news/politics/rss.xml
https://www.congress.gov/rss/most-viewed-bills.xml""".split():
    p = urlsplit(u)
    try: rob = net.request(f"https://{p.netloc}/robots.txt").decode("utf-8", "replace"); m = re.search(r"(?ims)^user-agent:\s*\*\s*$(.*?)(?=^user-agent:|\Z)", rob); dis = [d for d in re.findall(r"(?im)^disallow:\s*(\S+)", m.group(1) if m else "") if p.path.startswith(d.split("*")[0]) and len(d.split("*")[0]) > 0]
    except Exception as e: dis = "robots:" + repr(e)[:40]
    try:
        f = parse_feed(net.request(u)); a = [i["title"] for i in f if AI_TERMS.search(i["title"] + i["summary"][:300])]
        print("FEED", u, len(f), "undated", sum(not i["date"] for i in f), "AI", len(a), "robots", dis, "|", " / ".join(x[:80] for x in a[:3]))
    except Exception as e: print("FEED", u, "FAIL", repr(e)[:80], "robots", dis)
