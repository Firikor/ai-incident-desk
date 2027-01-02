import json, os, sys, time
sys.path.insert(0, ".")
from desk import net
from desk.llm import LLM
from desk.roundup import PLAIN
p = [x for x in json.load(open("config.json"))["ai_providers"] if x["name"] == "Gemini"]
print("GEM key is set:", bool(os.environ.get("GEMINI_API_KEY", "").strip()))
llm = LLM({"ai_providers": p}, {"ai": {}}, dict(os.environ))
lanes = llm._lanes(); print("GEM models chosen:", [m for _, m in lanes], llm.errors)
q = {"reports": [{"id": "a", "headline": "NSA flags vulnerable encryption algorithms", "summary": "The NSA listed cryptographic algorithms that AI-assisted discovery could weaken and urged a faster shift to post-quantum cryptography."}]}
for lane in lanes[:3] + lanes[:2]:
    one = LLM({"ai_providers": p}, {"ai": {}}, dict(os.environ)); one.lanes = [lane]; t = time.time()
    try: print("GEM OK", lane[1], round(time.time() - t, 1), json.dumps(one.ask(PLAIN, q), ensure_ascii=False)[:400])
    except Exception as e: print("GEM FAIL", lane[1], repr(e)[:150], one.errors)
    print("GEM sec", round(time.time() - t, 1)); time.sleep(3)
