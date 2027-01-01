import sys, re, time
sys.path.insert(0, ".")
from desk import net
from urllib.parse import quote
for u in ("https://a16z.com/author/anne-neuberger/", "https://www.csis.org/people/anne-neuberger", "https://www.cnas.org/people/anne-neuberger", "https://igp.sipa.columbia.edu/distinguished-fellows/anne-neuberger", "https://cisac.fsi.stanford.edu/node/37699", "https://en.wikipedia.org/wiki/Anne_Neuberger"):
    try:
        b = net.request(u).decode("utf-8", "replace"); print("WD", u, len(b), sorted(set(re.findall(r"(?:twitter|x)\.com/@?(\w{2,20})", b)))[:12])
    except Exception as x: print("WD fail", u, repr(x)[:80])
time.sleep(5)
for h in ("GaryMarcus", "DarioAmodei", "karpathy", "emollick", "MarshaBlackburn", "kevinnbass", "SenSchumer", "thsottiaux"):
    try: print("WDH", h, [x["title"] for x in net.get_json("https://www.wikidata.org/w/api.php?format=json&action=query&list=search&srsearch=" + quote("haswbstatement:P2002=" + h))["query"]["search"]])
    except Exception as x: print("WDH fail", h, repr(x)[:60])
    time.sleep(6)
