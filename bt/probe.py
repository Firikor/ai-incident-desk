import json, os, re, urllib.request, urllib.error
def go(url, data=None, head=None):
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(data).encode() if data else None, headers={"User-Agent": "AIIncidentDesk/1.0", "Content-Type": "application/json", **(head or {})}), timeout=60)
        return r.status, dict(r.headers), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e: return e.code, dict(e.headers), e.read(400).decode("utf-8", "replace")
    except Exception as e: return 0, {}, repr(e)
s, h, b = go("https://www.techmeme.com/robots.txt"); print("ROBOTS", s, b[:600].replace("\n", " | "))
s, h, b = go("https://www.techmeme.com/"); print("TM", s, len(b), b.count('class="ourh"'), b.count("<strong"))
i = b.find('class="ourh"'); print("TMHTML", b[max(0, i - 700):i + 700].replace("\n", " "))
k = {"Authorization": "Bearer " + os.environ["GROQ_API_KEY"]}
for m in ("openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"):
    s, h, b = go("https://api.groq.com/openai/v1/chat/completions", {"model": m, "max_tokens": 5, "messages": [{"role": "user", "content": "Say ok"}]}, k)
    print("GROQ", m, s, {a.lower(): v for a, v in h.items() if "ratelimit" in a.lower() or "retry" in a.lower()}, b[:200] if s != 200 else "")
g = {"Authorization": "Bearer " + os.environ["GH"]}
s, h, b = go("https://models.github.ai/catalog/models", None, g); print("GHM", s, re.findall(r'"id":\s*"([^"]+)"', b)[:60] or b[:300])
s, h, b = go("https://models.github.ai/inference/chat/completions", {"model": "openai/gpt-4.1-mini", "max_tokens": 5, "messages": [{"role": "user", "content": "Say ok"}]}, g); print("GHI", s, {a.lower(): v for a, v in h.items() if "ratelimit" in a.lower()}, b[:300])
