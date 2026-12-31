import json, os, sys, time, urllib.request
sys.path.insert(0, ".")
from desk.collect import Collector
cfg = json.load(open("config.json")); l, d = Collector(cfg, {}).read_techmeme_page({"url": "https://www.techmeme.com/"})
print("TM", len(l), len(d)); [print("TMI", time.strftime("%m-%d", time.gmtime(x["date"])), x["source"], "|", x["title"][:90], "|", x["text"][:60]) for x in l[:60]]
for m in ("openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"):
    r = urllib.request.Request("https://api.groq.com/openai/v1/chat/completions", data=json.dumps({"model": m, "max_tokens": 5, "messages": [{"role": "user", "content": "Say ok"}]}).encode(), headers={"User-Agent": "AIIncidentDesk/1.0", "Content-Type": "application/json", "Authorization": "Bearer " + os.environ["GROQ_API_KEY"]})
    try: h = urllib.request.urlopen(r).headers
    except urllib.error.HTTPError as e: h = e.headers; print("GROQERR", m, e.code, e.read(300))
    print("GROQ", m, h.get("x-ratelimit-remaining-requests"), h.get("x-ratelimit-reset-requests"), h.get("retry-after"))
