import json, os, sys, time
sys.path.insert(0, ".")
from desk import net
B = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
H = {"Authorization": "Bearer " + os.environ["GEMINI_API_KEY"]}
msg = [{"role": "system", "content": 'Put the headline in plain words. Reply with JSON only: {"plain":"..."}'}, {"role": "user", "content": '{"headline":"NSA flags vulnerable encryption algorithms"}'}]
def go(m, **k):
    t = time.time()
    try:
        r = json.loads(net.request(B, data={"model": m, "messages": msg, "max_tokens": 2200, **k}, timeout=150, retries=0, headers=H))
        print("GEM", m, k, "OK", round(time.time() - t, 1), r.get("usage"), r["choices"][0]["message"].get("content", "")[:80].replace("\n", " "), flush=True)
    except Exception as e: print("GEM", m, k, "FAIL", round(time.time() - t, 1), getattr(e, "status", ""), str(e)[:260].replace("\n", " "), flush=True)
    time.sleep(8)
J = {"type": "json_object"}
for m in ("gemini-4-hydrogen", "gemini-3.8-flash"):
    go(m, temperature=0.1, response_format=J, reasoning_effort="low")
    go(m, response_format=J, reasoning_effort="low")
    go(m, reasoning_effort="low")
    go(m, response_format=J, reasoning_effort="minimal")
    go(m, response_format=J, reasoning_effort="none")
    go(m)
