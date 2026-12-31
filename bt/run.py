import gzip, json, os, sys, time
sys.path.insert(0, ".")
from desk.pipeline import Desk
cfg = json.load(open("config.json")); W = json.load(gzip.open("bt/data.json.gz"))
calls = {"Groq/openai/gpt-oss-120b": 48, "Groq/qwen/qwen3.8-27b": 1, "Groq/openai/gpt-oss-20b": 3}
day = time.strftime("%Y-%m-%d", time.gmtime())
for name in ("dec", "oct"):
    w = W[name]; st = {"ai": {"day": day, "calls": calls}}; t = w["start"]; its = w["items"]; k = 0; first = {}; seen = {}; paused = 0
    while t < w["end"]:
        t += 6 * 3600; ls, ds = [], []
        while k < len(its) and its[k][0] <= t: ls += its[k][1]; ds += its[k][2]; k += 1
        d = Desk(cfg, st, dict(os.environ), now=t, log=lambda m: print("   ", m, flush=True)); d.c.run = lambda *a: (ls, ds)
        d.lim = dict(d.lim, news_searches_per_run=0, x_lookups_per_run=20, triage_batches_per_run=8, verify_batches_per_run=8)
        try: d.run()
        except Exception as e: print("ERROR", repr(e)[:300], flush=True)
        st = d.state; calls = st["ai"]["calls"]; paused += d.catching_up
        print("STEP", name, time.strftime("%m-%d %H:%M", time.gmtime(t)), "waiting", len(st["pending"]), calls, d.llm.errors, flush=True)
        for i in st["incidents"].values(): seen[i["id"]] = i; i["status"] != "held" and first.setdefault(i["id"], t)
        for g in d.merged: seen.pop(g, None)
    for i in seen.values():
        print("RESULT " + json.dumps({"w": name, "first": first.get(i["id"]), **{x: i[x] for x in ("status", "headline", "summary", "claim", "importance", "category")}, "ev": [[e["publisher"], e["stance"], e["title"][:160]] for e in i["evidence"]][:6]}, ensure_ascii=False), flush=True)
    print("DONE", name, "paused steps", paused, flush=True)
