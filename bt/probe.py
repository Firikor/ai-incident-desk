import gzip, json, os, sys, time
sys.path.insert(0, ".")
from desk.pipeline import Desk
W = json.load(gzip.open("bt/data.json.gz"))["new2"]; end = W["start"] + 20 * 3600
ls, ds = [], []
for t, l, d in W["items"]:
    if t <= end: ls += l; ds += d
env = {"GEMINI_API_KEY": os.environ["GEMINI_API_KEY"]}; t0 = time.time()
cfg = json.load(open("config.json")); cfg["limits"]["triage_batches_per_run"] = 2; cfg["limits"]["verify_batches_per_run"] = 2
d = Desk(cfg, {}, env, now=end, log=lambda m: print("GEMLOG", round(time.time() - t0), m, flush=True)); d.c.run = lambda *a: (ls, ds)
d.run()
print("GEM calls", d.llm.calls, d.llm.errors, "seconds", round(time.time() - t0))
for i in d.state["incidents"].values(): print("GEMR", i["status"], i["importance"], i["headline"] or i["claim"], "|", i["summary"][:160], "|", [(e["publisher"], e["title"][:90]) for e in i["evidence"]][:2])
