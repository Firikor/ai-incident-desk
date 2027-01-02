"""Free AI, with fallback: if one provider is out of quota the next one takes over."""
import json
import re
import time
from datetime import datetime, timezone

from . import net


class OutOfQuota(Exception):
    pass


def parse_json(s):
    s = re.sub(r"(?is)<think>.*?</think>", "", s or "")
    a, b = s.find("{"), s.rfind("}")
    if a < 0 or b < a:
        raise ValueError("no JSON in the reply")
    d = json.loads(s[a:b + 1], strict=False)
    if not isinstance(d, dict):
        raise ValueError("reply is not a JSON object")
    return d


class Best:
    def __init__(self, llm):
        self.llm, self.enabled = llm, llm.enabled

    def ask(self, system, payload, max_tokens=2200):
        return self.llm.ask(system, payload, max_tokens, best_only=True)


class LLM:
    def __init__(self, cfg, state, env):
        self.providers = [dict(p, key=env.get(p["key_env"], "").strip()) for p in cfg["ai_providers"]]
        self.providers = [p for p in self.providers if p["key"]]
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if state["ai"].get("day") != day:
            state["ai"] = {"day": day, "calls": {}}
        self.calls, self.lanes, self.down, self.last = state["ai"]["calls"], None, set(), {}
        self.errors, self.used = {}, {}

    @property
    def enabled(self):
        return bool(self.providers)

    def _lanes(self):
        """Asks each provider what it offers today, so a retired model never breaks the desk."""
        if self.lanes is None:
            self.lanes = []
            for p in self.providers:
                try:
                    data = net.get_json(p["base"] + "/models", headers={"Authorization": "Bearer " + p["key"]})
                    ids = [m["id"].removeprefix("models/") for m in data.get("data", [])]
                except Exception as e:
                    self.errors[p["name"]] = f"cannot list models: {type(e).__name__} {getattr(e, 'status', '')}".strip()
                    continue
                if p.get("must_match"):
                    ids = [i for i in ids if re.search(p["must_match"], i)]
                ids = [i for i in ids if not re.search(r"guard|embed|image|tts|audio|live|vision|coder", i)]
                chosen = []
                for want in p["prefer"]:
                    hits = [i for i in ids if re.search(want, i) and i not in chosen]
                    hits.sort(key=lambda i: [int(n) for n in re.findall(r"\d+", i)], reverse=True)
                    chosen += hits[:1]
                if not chosen:
                    self.errors[p["name"]] = "none of the preferred free models is offered; edit ai_providers in config.json"
                self.lanes += [(p, m) for m in chosen]
            # Strong models of every provider first: the small ones made most of the mistakes in the tests.
            self.lanes.sort(key=lambda x: bool(re.search(x[0].get("weak", "^$"), x[1])))
        return self.lanes

    def best(self):
        """The same, but only ever a strong model: the first choice of a provider marked "strong"."""
        return Best(self)

    def ask(self, system, payload, max_tokens=2200, best_only=False):
        lanes = self._lanes()
        if best_only:  # the first choice of each provider
            lanes = [x for n, x in enumerate(lanes) if x[0]["name"] not in [y[0]["name"] for y in lanes[:n]]]
            lanes = [x for x in lanes if x[0].get("strong")]
        for p, model in lanes:
            lane = f"{p['name']}/{model}"
            if lane in self.down or self.calls.get(lane, 0) >= p["daily_calls_per_model"]:
                continue
            body = {"model": model, "temperature": 0.1, "max_tokens": max_tokens,
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "system", "content": system},
                                 {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]}
            if "gpt-oss" in model or "gemini" in model:
                body["reasoning_effort"] = "low"
            for attempt in range(3):
                wait = 7 - (time.time() - self.last.get(lane, 0))
                size = len(body["messages"][0]["content"] + body["messages"][1]["content"]) // 4 + 900
                if p.get("tokens_per_minute"):  # a refused question costs time and gains nothing, so stay under the limit
                    while (used := [u for u in self.used.get(lane, []) if time.time() - u[0] < 60]) and sum(u[1] for u in used) + size > p["tokens_per_minute"]:
                        time.sleep(max(1, 61 - (time.time() - used[0][0])))
                    self.used[lane] = used + [(time.time(), size)]
                if wait > 0:
                    time.sleep(wait)
                self.last[lane] = time.time()
                self.calls[lane] = self.calls.get(lane, 0) + 1
                try:
                    r = json.loads(net.request(p["base"] + "/chat/completions", data=body, timeout=p.get("timeout", 90), retries=0,
                                               headers={"Authorization": "Bearer " + p["key"]}))
                    return parse_json(r["choices"][0]["message"]["content"])
                except net.HttpError as e:
                    self.errors[p["name"]] = f"HTTP {e.status} from {model}"
                    if e.status == 400 and attempt == 0:
                        body.pop("response_format", None)
                        body.pop("reasoning_effort", None)
                        continue
                    try:
                        pause = float({k.lower(): v for k, v in e.headers.items()}.get("retry-after", 999))
                    except ValueError:
                        pause = 999
                    if e.status == 429 and pause <= 45 and attempt < 2:
                        time.sleep(pause + 1)
                        continue
                    self.down.add(lane)
                    break
                except (ValueError, KeyError, IndexError, TypeError):
                    self.errors[p["name"]] = f"unreadable reply from {model}"
                    if attempt >= 1:
                        break  # try the next model for this one question
        raise OutOfQuota("no free AI is available right now")
