import sys, json
sys.path.insert(0, ".")
from desk import net
from urllib.parse import quote
def w(q): return net.get_json("https://www.wikidata.org/w/api.php?format=json&" + q)
for name, handle in [("Anne Neuberger","AnneNeuberger"),("Chuck Schumer","SenSchumer"),("Sam Altman","sama"),("Yann LeCun","ylecun"),("Gary Marcus","GaryMarcus"),("Tibo","thsottiaux"),("Dario Amodei","DarioAmodei"),("Jan Leike","janleike"),("Andrej Karpathy","karpathy"),("Ethan Mollick","emollick"),("Marsha Blackburn","MarshaBlackburn"),("Kevin Bass","kevinnbass")]:
    try:
        ids = [x["id"] for x in w("action=wbsearchentities&language=en&type=item&limit=5&search=" + quote(name))["search"]]
        e = w("action=wbgetentities&props=claims|labels|descriptions&languages=en&ids=" + "|".join(ids))["entities"] if ids else {}
        for i, v in e.items():
            hs = [(c["mainsnak"].get("datavalue", {}).get("value"), c["rank"], "P582" in c.get("qualifiers", {})) for c in v.get("claims", {}).get("P2002", [])]
            if hs: print("WD", name, handle, i, v["labels"].get("en", {}).get("value"), "|", v["descriptions"].get("en", {}).get("value"), hs)
        print("WD-", name, len(ids), "results")
        r = w("action=query&list=search&srsearch=" + quote("haswbstatement:P2002=" + handle)); print("WDH", handle, [x["title"] for x in r["query"]["search"]])
    except Exception as x: print("WD fail", name, repr(x)[:150])
for u in ("https://cyber.fsi.stanford.edu/people/anne-neuberger","https://x.com/AnneNeuberger"): pass
