import gzip, json, os, re, sys, time, urllib.request
sys.path.insert(0, ".")
from desk import verify, net
from desk.pipeline import Desk
b = net.request("https://www.techmeme.com/river").decode("utf-8", "replace")
print("TMR", len(b), b.lower().count("<tr"), b.lower().count("ritem"))
for i in (int(len(b) * .1), int(len(b) * .7)): print("TMHTML", re.sub(r"\s+", " ", b[i:i + 1800]), flush=True)
cfg = json.load(open("config.json")); W = json.load(gzip.open("bt/data.json.gz"))
day = time.strftime("%Y-%m-%d", time.gmtime()); calls = {"Groq/openai/gpt-oss-120b": 90, "Groq/qwen/qwen3.8-27b": 48, "Groq/openai/gpt-oss-20b": 78}
name = ""
def out(tag, **k): print(tag + " " + json.dumps({"w": name, **k}, ensure_ascii=False), flush=True)
tri = Desk.triage_ai
def triage_ai(self, batch, *a):
    c0 = dict(self.llm.calls); r = tri(self, batch, *a); lane = [k for k, v in self.llm.calls.items() if v != c0.get(k, 0)][-1:]; print("ASK", lane, "retry" if a else "first", len(batch), flush=True); kept = {i.get("n"): i for i in r if i.get("keep") is not False}
    for n, s in enumerate(batch, 1):
        i = kept.get(n); out("TRI", t=self.now, title=s["title"][:200], src=s["source"], **({"claim": i.get("claim"), "imp": i.get("importance"), "cat": i.get("category"), "same": i.get("same_as")} if i else {}))
    return r
Desk.triage_ai = triage_ai
ask = Desk.__init__
def init(self, *a, **k):
    ask(self, *a, **k); real = self.llm.ask
    def spy(system, payload, max_tokens=2200):
        r = real(system, payload, max_tokens)
        if "claims" in payload:
            src = {c["id"]: c for c in payload["claims"]}
            for a in r.get("claims", []):
                c = isinstance(a, dict) and src.get(str(a.get("id")))
                if c: out("JUD", id=c["id"], claim=c["claim"], src=[[s["n"], s["publisher"], s["title"][:160]] for s in c["sources"]], st=a.get("stances"), head=a.get("headline"))
        return r
    self.llm.ask = spy
Desk.__init__ = init
for name in ("new1", "new2"):
    w = W[name]; st = {"ai": {"day": day, "calls": calls}}; t = w["start"]; its = w["items"]; k = 0; first = {}; seen = {}; paused = 0
    while t < w["end"]:
        t = min(t + 8 * 3600, w["end"]); ls, ds = [], []
        while k < len(its) and its[k][0] <= t: ls += its[k][1]; ds += its[k][2]; k += 1
        d = Desk(cfg, st, dict(os.environ), now=t, log=lambda m: print("   ", m, flush=True)); d.c.run = lambda *a: (ls, ds)
        try: d.run()
        except Exception as e: print("ERROR", repr(e)[:300], flush=True)
        st = d.state; calls = st["ai"]["calls"]; paused += d.catching_up
        print("STEP", name, time.strftime("%m-%d %H:%M", time.gmtime(t)), "waiting", len(st["pending"]), calls, d.llm.errors, flush=True)
        for i in st["incidents"].values(): seen[i["id"]] = i; i["status"] != "held" and first.setdefault(i["id"], t)
        for g in d.merged: seen.pop(g, None)
    for i in seen.values():
        out("RESULT", first=first.get(i["id"]), **{x: i[x] for x in ("status", "headline", "summary", "claim", "importance", "category")}, ev=[[e["publisher"], e["stance"], e["title"][:160]] for e in i["evidence"]][:6])
    print("DONE", name, "paused steps", paused, flush=True)
