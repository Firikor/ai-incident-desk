"""Runs the whole desk against made-up sources and a scripted AI. No internet needed:  python -m unittest"""
import json
from datetime import datetime
import os
import re
import sqlite3
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from email.utils import formatdate
from unittest import mock
from urllib.parse import parse_qs, unquote, urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from desk import accounts, official, roundup, collect, llm, net, pipeline, publish, store, verify  # noqa: E402
from desk.text import clean_url, contains_quote, drop_absences, foreign_names, keep_qualifiers, on_domain  # noqa: E402

NOW = time.time()
with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as _f:
    CFG = json.load(_f)
# Everyone and everything in these tests is invented.
CFG["limits"]["news_searches_per_run"] = 6  # switched off in real use, still tested
for _p in CFG["ai_providers"]:
    _p.pop("tokens_per_minute", None)  # waiting is faked in these tests
CFG["people"]["dana_example"] = "Dana Example"
CFG["companies"].append({"name": "Example Labs", "domains": ["labs.example"], "x": ["examplelabs"], "feed": "https://labs.example/feed"})


def rss(*items):
    return ('<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><title>t</title>' + "".join(
        f"<item><title>{t}</title><link>{u}</link><pubDate>{formatdate(NOW - h * 3600)}</pubDate><description><![CDATA[{d}]]></description>"
        f"<content:encoded><![CDATA[{c}]]></content:encoded></item>" for t, u, h, d, c in items) + "</channel></rss>").encode()


def tweet_id(hours_ago):
    return (int((NOW - hours_ago * 3600) * 1000) - 1288834974657) << 22


T_ALTMAN, T_RUMOUR, T_GONE = tweet_id(5), tweet_id(4), tweet_id(3)
TWEETS = {T_ALTMAN: ("dana_example", "Dana Example", "we are delaying the Orion model because our safety tests found serious problems"),
          T_RUMOUR: ("randomguy", "Random", "BREAKING Nimbus servers hacked, all Nimbus model weights leaked by Volt group")}


class World:
    """Stands in for the internet."""

    def __init__(self):
        self.pages = {
            "feeds.bbci.co.uk": rss(("Acme AI hack exposes 2 million customer chats", "https://www.bbc.co.uk/news/1?at_medium=RSS", 2, "Acme AI confirmed attackers stole chat logs.", ""),
                                    ("Local football results", "https://www.bbc.co.uk/news/2", 2, "", "")),
            "techcrunch.com": rss(("Hackers stole chat logs from Acme AI in breach of customer chats", "https://techcrunch.com/a", 1, "The startup said 2 million users were affected.", "")),
            "www.wired.com": rss(("Helix-9 model solves 40-year-old Marlow conjecture", "https://www.wired.com/h", 6, "Mathematicians have checked the proof.", "")),
            "feeds.arstechnica.com": rss(("Helix-9 proof of Marlow conjecture checked by mathematicians", "https://arstechnica.com/h", 5, "", "")),
            "labs.example": rss(("Introducing Lumen, a model that can now operate lab robots", "https://labs.example/lumen", 3, "Lumen can operate lab robots end to end.", "")),
            "www.techmeme.com": rss(("x", "https://www.techmeme.com/p1", 1, '<P><A HREF="https://www.bloomberg.com/">Bloomberg</A>:<BR><SPAN><B><A HREF="https://www.bloomberg.com/news/lumen">Example Labs unveils Lumen model that operates lab robots</A></B></SPAN>&nbsp;&mdash;&nbsp; Example Labs released Lumen today</P>', "")),
            "www.latent.space": rss(("[AINews] recap", "https://www.latent.space/p/x", 1, "", f'<ul><li><a href="https://x.com/dana_example/status/{T_ALTMAN}">@dana_example</a> says Example Labs is delaying its Orion model after safety tests found problems</li>'
                                     f'<li><a href="https://x.com/randomguy/status/{T_RUMOUR}">@randomguy</a> claims Nimbus was hacked and the Nimbus weights leaked by Volt group</li>'
                                     f'<li><a href="https://x.com/ghost/status/{T_GONE}">@ghost</a> claims Zephyr was jailbroken and a security exploit leaked</li></ul>')),
        }
        self.gdelt, self.keys, self.ai_status, self.asked, self.redirected = [], [], 200, [], []

    def request(self, url, data=None, headers=None, timeout=0, retries=0):
        h, q = urlsplit(url).hostname, parse_qs(urlsplit(url).query)
        if h == "publish.x.com":
            t = TWEETS.get(int(unquote(q["url"][0]).rsplit("/", 1)[1]))
            if not t:
                raise net.HttpError(404)
            return json.dumps({"author_name": t[1], "author_url": f"https://x.com/{t[0]}", "html": f'<blockquote><p lang="en">{t[2]}</p>&mdash;</blockquote>'}).encode()
        if h == "api.gdeltproject.org":
            return json.dumps({"articles": self.gdelt}).encode()
        if url.endswith("/models"):
            return json.dumps({"data": [{"id": "openai/gpt-oss-120b"}, {"id": "openai/gpt-oss-safeguard-20b"}]}).encode()
        if url.endswith("/chat/completions"):
            self.asked.append(data)
            if self.ai_status != 200:
                raise net.HttpError(self.ai_status, "", {"Retry-After": "9999"})
            user = json.loads(data["messages"][1]["content"])
            reply = self.triage(user) if "items" in user else self.judge(user) if "claims" in user else self.proof(user)
            return json.dumps({"choices": [{"message": {"content": "```json\n" + json.dumps(reply) + "\n```"}}]}).encode()
        if h in self.pages:
            return self.pages[h]
        raise net.HttpError(0, "offline")

    TOPICS = {"acme": ("security", "Acme AI was hacked and 2 million customer chats were exposed", "Acme hack chats"),
              "marlow": ("record", "The Helix-9 model solved the Marlow conjecture", "Helix-9 Marlow conjecture"),
              "lumen": ("capability", "Example Labs released Lumen, a model that operates lab robots", "Example Lumen robots"),
              "orion": ("statement", "Dana Example said Example Labs is delaying the Orion model over safety test problems", "Example Orion delay"),
              "nimbus": ("security", "Nimbus was hacked and Nimbus model weights were leaked by Volt group", "Nimbus model weights leaked"),
              "jailbroken": ("security", "Zephyr was jailbroken and an exploit leaked", "Zephyr jailbreak exploit")}

    def triage(self, user):
        out = []
        for i in user["items"]:
            for k, (cat, claim, search) in self.TOPICS.items():
                if k in json.dumps(i).lower():
                    out.append({"n": i["n"], "keep": True, "category": cat, "claim": claim, "search": search, "importance": 80, "same_as": None})
                    break
        return {"items": out}

    wrong = ""

    def proof(self, user):
        return {"reports": [{"id": r["id"], "ok": False, "problem": "misread", "headline": "Corrected headline", "summary": "Corrected summary."}
                            if self.wrong and self.wrong in r["headline"] else {"id": r["id"], "ok": True} for r in user["reports"]]}

    def judge(self, user):
        out = []
        for c in user["claims"]:
            key = next(k for k, v in self.TOPICS.items() if v[1] == c["claim"])
            st = []
            for s in c["sources"]:
                if key in (s["title"] + s["text"]).lower():
                    deny = "denies" in s["title"]
                    st.append({"n": s["n"], "stance": "contradicts" if deny else "supports", "quote": " ".join(s["title"].split()[:5])})
            out.append({"id": c["id"], "stances": st, "headline": "Headline about " + key, "summary": "Summary about " + key + ".", "unknown": ""})
        return {"claims": out}


def quiet(*a):
    pass


class DeskTest(unittest.TestCase):
    def setUp(self):
        self.w = World()
        for target in (mock.patch.object(net, "request", side_effect=lambda *a, **k: self.w.request(*a, **k)), mock.patch.object(time, "sleep")):
            target.start()
            self.addCleanup(target.stop)

    def run_desk(self, state=None, env=None, now=None):
        d = pipeline.Desk(CFG, json.loads(json.dumps(state or {})), {"GROQ_API_KEY": "k"} if env is None else env, now=now or NOW, log=quiet)
        d.run()
        return d

    def read(self, *path):
        with open(os.path.join(*path), encoding="utf-8") as f:
            return f.read()

    def by(self, d, word):
        return next(i for i in d.state["incidents"].values() if word in i["claim"])

    def test_statuses(self):
        d = self.run_desk()
        self.assertEqual(self.by(d, "Acme")["status"], "confirmed")
        self.assertEqual(self.by(d, "Marlow")["status"], "reported", "two titles of one owner are one source")
        self.assertEqual(self.by(d, "Lumen")["status"], "confirmed", "company plus Bloomberg through Techmeme")
        self.assertEqual(self.by(d, "Orion")["status"], "official", "the speaker's own post backs his statement")
        self.assertEqual(self.by(d, "Nimbus")["status"], "unverified", "an unknown account is never evidence")
        self.assertTrue(self.by(d, "jailbroken")["leads"][0]["x_gone"])

    def test_claims_without_a_source_say_so(self):
        d = self.run_desk()
        label = "Automation failed to find a good source"
        with tempfile.TemporaryDirectory() as t:
            publish.write(d, t)
            data = json.loads(self.read(t, "data/incidents.json"))
            found = [i for i in data["incidents"] if i["status"] == "unverified"]
            self.assertEqual([("Nimbus" in i["headline"], i["evidence"]) for i in found], [(True, [])])
            self.assertNotIn("Zephyr", json.dumps(data["incidents"]), "its only post was removed")
            self.assertEqual(data["checking"], 1)
            items = ET.fromstring(self.read(t, "feed.xml")).findall(".//item")
            self.assertEqual(sum(label in i.find("title").text for i in items), 1)
            self.assertEqual(len(items), 5)

    def test_no_failure_label_while_the_search_is_unfinished(self):
        d = pipeline.Desk(CFG, {}, {}, now=NOW, log=quiet)
        d.changed, d.catching_up = [], True
        d.state["incidents"]["a"] = i = {"id": "a", "claim": "Volt hacked", "status": "held", "headline": "", "evidence": [], "leads": [{"id": "x"}], "history": [], "updated": 0}
        d.admit_defeat()
        self.assertEqual(i["status"], "held")
        d.catching_up = False
        d.admit_defeat()
        self.assertEqual((i["status"], i["headline"]), ("unverified", "Volt hacked"))
        d.settle(dict(i, category="security"))
        self.assertEqual(i["status"], "unverified", "stays labelled until a source turns up")

    def test_held_claim_is_published_once_a_trusted_source_appears(self):
        d = self.run_desk()
        self.w.pages["feeds.bbci.co.uk"] = rss(("Nimbus hacked and Nimbus model weights leaked by Volt group", "https://www.bbc.co.uk/news/9", 0, "", ""))
        d = self.run_desk(d.state, now=NOW + 1800)
        self.assertEqual(self.by(d, "Nimbus")["status"], "reported")
        self.assertEqual(sum("Nimbus" in i["claim"] for i in d.state["incidents"].values()), 1, "joined, not duplicated")

    def test_denial_marks_disputed(self):
        d = self.run_desk()
        self.w.pages["techcrunch.com"] = rss(("Bloomberg wrong, Example Labs denies Lumen model operates lab robots", "https://techcrunch.com/deny", 0, "", ""))
        d = self.run_desk(d.state, now=NOW + 1800)
        self.assertEqual(self.by(d, "Lumen")["status"], "disputed")

    def test_news_search_only_counts_trusted_sites(self):
        self.w.gdelt = [{"url": "https://bbc.co.uk.evil.example/x", "title": "Nimbus hacked, Nimbus model weights leaked by Volt group", "seendate": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(NOW))}]
        self.assertEqual(self.by(self.run_desk(), "Nimbus")["status"], "unverified")
        self.w.gdelt[0]["url"] = "https://www.reuters.com/x"
        self.assertEqual(self.by(self.run_desk(), "Nimbus")["status"], "reported")

    def test_second_run_is_quiet(self):
        d = self.run_desk()
        asked = len(self.w.asked)
        d2 = self.run_desk(d.state, now=NOW + 60)
        self.assertEqual(d2.changed, [])
        self.assertEqual(len(self.w.asked), asked, "no AI calls when nothing is new")

    def test_quota_exhausted_keeps_leads(self):
        self.w.ai_status = 429
        d = self.run_desk()
        self.assertTrue(d.catching_up)
        self.assertGreaterEqual(len(d.state["pending"]), 6)
        self.w.ai_status = 200
        self.assertEqual(self.by(self.run_desk(d.state, now=NOW + 1800), "Acme")["status"], "confirmed")

    def test_works_without_ai(self):
        d = self.run_desk(env={})
        self.assertEqual(self.w.asked, [])
        live = [i for i in d.state["incidents"].values() if i["status"] not in ("held", "unverified")]
        self.assertTrue(live)
        self.assertFalse(any("Nimbus" in i["claim"] for i in live))

    def test_twins_merge_and_relayed_reports_do_not_confirm(self):
        d = self.run_desk()
        old = self.by(d, "Acme")
        twin = json.loads(json.dumps(old)) | {"id": "twin", "created": old["created"] + 60, "claim": "Something Acme-like"}
        d.state["incidents"]["twin"] = twin
        for i in (old, twin):
            i["evidence"][0]["title"] = "Acme reportedly hacked"
        with tempfile.TemporaryDirectory() as t:
            path = os.path.join(t, "desk.db")
            store.save(path, d.state["incidents"].values(), [])
            d = self.run_desk(d.state, now=NOW + 1800)
            self.assertNotIn("twin", d.state["incidents"])
            self.assertEqual(self.by(d, "Acme")["status"], "reported", "corrected from confirmed")
            store.save(path, d.state["incidents"].values(), d.changed, 0, d.merged)
            c = sqlite3.connect(path)
            self.assertEqual(c.execute("SELECT count(*) FROM reports WHERE id='twin'").fetchone()[0], 0)
            c.close()

    def test_official_warning_cannot_be_dropped(self):
        title = "FCA urges consumers to stay in control, as 1 in 8 comfortable letting AI agents invest on their behalf"
        self.w.pages["www.fca.org.uk"] = rss((title, "https://www.fca.org.uk/news/press-releases/x", 60, "Never share your bank login with an AI agent.", ""),
                                             ("FCA fines a broker", "https://www.fca.org.uk/news/press-releases/y", 2, "", ""))
        d = self.run_desk(now=NOW)
        self.assertFalse([i for i in d.state["incidents"].values() if "FCA" in i["claim"]], "older than the first look back")
        # The scripted AI knows nothing about the FCA, so it drops the item; it must be kept anyway.
        with mock.patch.dict(self.w.TOPICS, {"no-such-topic": ("statement", title, "")}):
            d = self.run_desk(env={"GROQ_API_KEY": "k", "LOOK_BACK_HOURS": "96"})
            i = self.by(d, "AI agents invest")
        self.assertEqual((i["status"], i["importance"], i["evidence"][0]["publisher"]), ("official", 75, "UK FCA"))
        self.assertFalse([i for i in d.state["incidents"].values() if "broker" in i["claim"]])
        # Once ticked off as seen by mistake, it still gets a second look, but only one.
        lost = pipeline.Desk(CFG, {}, {}, log=quiet).state
        lost["seen"] = {collect.sid("https://www.fca.org.uk/news/press-releases/x"): NOW}
        env = {"GROQ_API_KEY": "k", "LOOK_BACK_HOURS": "96"}
        with mock.patch.dict(self.w.TOPICS, {"no-such-topic": ("statement", title, "")}):
            d = self.run_desk(lost, env)
            self.by(d, "AI agents invest")
            self.assertEqual(self.run_desk(d.state, env, NOW + 60).changed, [])

    def test_techmeme_full_list(self):
        row = '<tr class="ritem"><td>10:4{0} PM &nbsp;&bull;</td><td><div class="rshr" id="s{0}" pml="261228p{0}"></div><cite>A B / <A HREF="https://www.reuters.com/">Reuters</A>:</cite>&nbsp; <a href="https://www.reuters.com/{0}?a=1&amp;b=2">Acme AI story {0}</a></td></tr>'
        self.w.pages["www.techmeme.com"] = "\n".join(row.format(n) for n in range(10)).encode()
        src = {"url": "https://www.techmeme.com/river"}
        with self.assertRaises(ValueError):
            collect.Collector(CFG, {}).read_techmeme_page(src)
        self.w.pages["www.techmeme.com"] *= 2
        leads, docs = collect.Collector(CFG, {}, now=1798700000).read_techmeme_page(src)
        self.assertEqual((leads[0]["title"], docs[0]["publisher"], docs[0]["url"]), ("Acme AI story 0", "Reuters", "https://www.reuters.com/0?a=1&b=2"))
        self.assertEqual(leads[0]["date"], collect.when("2026-12-29T03:40:00Z"))

    def test_company_speaking_through_its_staff(self):
        c = collect.Collector(CFG, {}, now=NOW)
        for title, backed in (("Example Labs says a bug sent user code to its servers", 1), ("Researcher says Example Labs spies on users", 0), ("Example Labs critics say it spies on users", 0)):
            leads, docs = [], []
            c.techmeme_item(("https://x.com/someone/status/2138705110570336332", title, ""), NOW, leads, docs)
            self.assertEqual((len(leads), len(docs)), (1, backed))
        c.techmeme_item(("https://x.com/someone/status/2138705110570336332", "Example Labs says a bug sent user code to its servers", ""), NOW, leads, docs)
        self.assertEqual((docs[0]["publisher"], docs[0]["kind"], docs[0]["id"]), ("Example Labs staff on X", "company", leads[-1]["id"]))

    def test_backup_start_steps_aside(self):
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "docs"))
            with open(os.path.join(t, "config.json"), "w", encoding="utf-8") as f:
                json.dump(CFG, f)
            with mock.patch("builtins.print"), mock.patch.dict(os.environ, {"GROQ_API_KEY": "k", "SKIP_IF_RUN_WITHIN_HOURS": "13"}):
                self.assertTrue(pipeline.main(t), "nothing has run yet")
                self.assertFalse(pipeline.main(t), "just ran")
                os.environ["SKIP_IF_RUN_WITHIN_HOURS"] = "0"
                self.assertTrue(pipeline.main(t), "a real start always runs")

    def test_ai_that_copies_old_reports_is_asked_again(self):
        """Seen with small free models: they repeat an open report and pin it on an unrelated item, whose own news is then lost."""
        good, asked = self.w.triage, []

        def confused(user):
            asked.append(len(user["open"]))
            if user["open"]:
                return {"items": [{"n": i["n"], "keep": True, "category": "security", "claim": user["open"][0]["claim"], "importance": 90} for i in user["items"]]}
            return good(user)

        d = self.run_desk()
        self.w.pages["feeds.bbci.co.uk"] = rss(("AI robots stop working after Example Labs Lumen failure", "https://www.bbc.co.uk/news/9", 1, "", ""))
        before = len(d.state["incidents"])
        self.w.triage = confused
        d = self.run_desk(d.state, now=NOW + 7200)
        self.assertEqual([bool(n) for n in asked], [True, False])
        self.assertEqual(len(d.state["incidents"]), before)
        self.assertTrue(any("robots stop" in e["title"] for e in self.by(d, "Lumen")["evidence"]), "filed under its own story")

    def test_same_articles_mean_one_report(self):
        d = pipeline.Desk(CFG, {}, {}, now=NOW, log=quiet)
        d.changed, d.merged, d.corrected = [], [], []
        ev = lambda n: dict(GuardTest.ev(None, n), url="https://x/" + n)
        inc = lambda i, claim, *e: {"id": i, "claim": claim, "headline": claim, "summary": "", "importance": 70, "created": NOW, "updated": NOW, "status": "reported", "category": "security",
                                    "leads": [], "evidence": [ev(x) for x in e], "judged": [], "history": []}
        d.state["incidents"] = {"a": inc("a", "Officials in Freedonia probe AI agents in Freedonia Bank hacks", "Reuters"), "b": inc("b", "Freedonia Bank says AI agents broke in", "Reuters", "BBC"),
                                "c": inc("c", "Acme releases Orbit 5", "Wired"), "d": inc("d", "Senator Jane Roe urges Freedonia Bank law after AI agents hack", "Reuters", "BBC")}
        d.merge_twins()
        self.assertEqual(sorted(d.state["incidents"]), ["a", "c", "d"], "a reaction stays a story of its own")

    def test_round_up(self):
        def inc(i, head, cat, status="reported", imp=70, **k):
            ev = [dict(GuardTest.ev(None, "BBC", head), url="https://bbc.co.uk/" + i)] if status != "unverified" else []
            return dict({"id": i, "claim": head, "headline": head, "summary": head + " today.", "importance": imp, "created": NOW - 3600, "updated": NOW, "status": status, "category": cat,
                         "leads": [{"source": "Hacker News", "url": "https://x.example/" + i, "date": NOW}], "evidence": ev, "judged": [], "history": []}, **k)
        d = pipeline.Desk(CFG, {}, {}, now=NOW, log=quiet)
        d.state["incidents"] = {x["id"]: x for x in (
            inc("a", "Acme chatbot leaked patient files", "security", "confirmed", 80), inc("a2", "Acme chatbot leaked patient files again", "security", imp=65),
            inc("b", "Orbit 5 AI beats doctors at scans", "record"), inc("c", "Freedonia parliament passes AI law", "statement"), inc("d", "Zed rumoured to build a mind", "capability", "unverified"),
            inc("e", "Old story about Volt", "security", created=NOW - 90 * 3600), inc("f", "Tiny Nimbus update", "capability", imp=55), inc("g", "Hidden claim", "security", "held"),
            inc("h", "Freedonia bans foreign cars", "government", imp=90),
            inc("k", "Volt printers hacked through Microsoft accounts", "incident", imp=90))}
        day, text, page = roundup.build(d)
        self.assertIn(f"/docs/roundups/{day}.md\n", text, "an old message must keep leading to its own day")
        safety, rest = text.split("*CAPABILITIES*")
        capable, rest = rest.split("*GOVERNMENT*")
        government, rumours = rest.split("*NOT VERIFIED*")
        self.assertIn("1. *Acme chatbot leaked patient files*\nAcme chatbot leaked patient files today.\n_Confirmed_ | BBC: https://bbc.co.uk/a\n", safety)
        self.assertIn("### Acme chatbot leaked patient files\n\nAcme chatbot leaked patient files today.\n\n**Confirmed.** Best source: [BBC](https://bbc.co.uk/a)", page)
        self.assertIn("Orbit 5", capable)
        self.assertIn("Freedonia", government)
        self.assertIn("_Automation failed to find a good source_ | Hacker News: https://x.example/d", rumours)
        for no in ("again", "Volt", "Nimbus", "Hidden", "cars", "printers"):
            self.assertNotIn(no, text)
        # The next day: nothing is repeated, but a story that is now denied gets a correction.
        d.state["incidents"]["b"]["status"] = d.state["incidents"]["h"]["status"] = "disputed"  # the cars were never in a round-up
        d.now += 86400
        text = roundup.build(d)[1]
        self.assertEqual(text.count("Nothing notable."), 3)
        self.assertIn("*CORRECTIONS TO EARLIER ROUND-UPS*\n*Orbit 5", text)
        self.assertNotIn("CORRECTIONS", roundup.build(d)[1], "corrected once")

    def test_a_post_is_never_used_as_a_headline(self):
        i = {"claim": "Acme releases Orbit 5"}
        post = {"title": "Orbit 5 is here! Try it https://t.co/abc", "url": "https://x.com/acme/status/1"}
        self.assertEqual(verify.plain_title(i, [post]), "Acme releases Orbit 5")
        self.assertEqual(verify.plain_title(i, [post, {"title": "Acme ships Orbit 5", "url": "https://bbc.co.uk/1"}]), "Acme ships Orbit 5")

    def test_same_headline_as_accepted_ones_is_the_same_story(self):
        ok = ["Acme says hacker stole code of two Orbit AI models in data breach", "Acme says attacker stole code of Orbit AI models in cyber breach"]
        one = lambda t: 1
        self.assertTrue(verify.echoes("Acme says hacker stole code of two Orbit AI models in data breach", ok, one))
        self.assertFalse(verify.echoes("Volt confirms failed cyberattacks amid Acme AI breach", ok, one))
        self.assertFalse(verify.echoes("Claim that hacker stole code of two Orbit AI models from Acme is false", ok, one))
        self.assertFalse(verify.echoes(ok[0], ok[:1], one))

    def test_the_most_convincing_source_comes_first(self):
        ev = lambda n, kind="news", url="", **k: dict(GuardTest.ev(None, n, "t"), kind=kind, url=url or "https://e.example/" + n.replace(" ", ""), **k)
        i = {"status": "confirmed", "headline": "Acme hacked", "summary": "", "leads": [], "evidence": [ev("Small Site"), ev("Reuters"), ev("Acme", "company", "https://x.com/acme/status/1"), ev("Acme", "company", "https://acme.example/statement"), ev("BBC"), ev("Blog"), ev("Other"), ev("Finder (own site)", "company")]}
        i["evidence"][1]["derivative"] = True  # "Source: ..." from a big newsroom is its own reporting
        self.assertEqual([x[:2] for x in roundup.sources(i, CFG["roundup"])], [("Acme", "direct source"), ("Finder (own site)", ""), ("Reuters", ""), ("BBC", ""), ("Small Site", ""), ("Blog", ""), ("Other", "")])
        i["official"] = {"name": "NSA", "url": "https://www.nsa.gov/acme", "by": ["A", "B", "C"], "opened": False}
        self.assertEqual(roundup.sources(i, CFG["roundup"])[0][:2], ("NSA", "official page, linked by 3 of the outlets below; it blocks automated readers, so not opened"))

    def test_official_page_is_chosen_by_what_it_is_about(self):
        story = {"headline": "FCC approves Zed's 800 orbital data centers", "claim": "The FCC approved Zed orbital data centers", "summary": "", "evidence": []}
        right, wrong = "https://www.fcc.gov/document/fcc-authorizes-zed-data-centers-space", "https://www.fcc.gov/document/fcc-authorizes-volt-data-centers"
        weigh = lambda t: 5 if t in ("zed", "volt") else 1
        self.assertEqual(official.choose(story, {wrong: {"A": "authorisation"}, right: {"B": "announcement"}}, weigh), right)
        self.assertIsNone(official.choose(story, {"https://www.fcc.gov/about/privacy-policy": {"A": "privacy", "B": "privacy"}}, weigh))
        self.assertIsNone(official.choose(story, {"https://governor.freedonia.gov/orbital-data": {"A": "x"}}, weigh), "one link to somebody else's page")
        finder = "https://finder.example/research/zed-orbital-data"
        self.assertEqual(official.choose(story, {finder: {"A": "details", "B": "report"}}, weigh), finder)
        other = "https://blog.acme.example/zed-orbital-data"
        self.assertIsNone(official.choose(story, {other: {"A": "details", "B": "report"}}, weigh, companies=["acme.example"]), "another company mentioned in passing")
        self.assertEqual(official.name_of("https://governor.virginia.gov/x/y", collect.Collector(CFG, {})), "Governor of Virginia")
        self.assertIsNone(official.choose(story, {"https://web.zed.example/orbital-data/support-chat": {"A": "orbital data", "B": "orbital data"}}, weigh), "a service page")
        self.assertIsNone(official.choose(story, {"https://x.com/fcc/zed-orbital-data": {"A": "post", "B": "post"}}, weigh))

    def test_an_old_choice_of_official_page_is_dropped(self):
        d = pipeline.Desk(CFG, {}, {}, now=NOW, log=quiet)
        i = {"headline": "Acme hacked", "claim": "", "summary": "", "status": "confirmed", "evidence": [], "official": {"name": "Old"}}
        official.find(d, i)
        self.assertNotIn("official", i)

    def test_an_account_is_only_trusted_if_proven(self):
        entity = lambda name, **k: {"entities": {"Q1": {"labels": {"en": {"value": name}}, "claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": k.get("is_a", "Q5")}}}}], "P2002": [dict({"mainsnak": {"datavalue": {"value": "JaneRoe"}}, "rank": "normal"}, **k.get("x", {}))]}}}}
        def ask(shown, found, *e):
            with mock.patch.object(net, "get_json", side_effect=[{"query": {"search": [{"title": t} for t in found]}}, *e]), mock.patch("time.sleep"):
                return accounts.owner("JaneRoe", shown, {}, NOW, [5])
        self.assertEqual(ask("Jane Roe 🚀", ["Q1"], entity("Jane Roe")), "Jane Roe")
        self.assertEqual(ask("Jane Roe", []), "", "not listed")
        self.assertEqual(ask("John Doe", ["Q1"], entity("Jane Roe")), "", "shows another name")
        self.assertEqual(ask("Jane Roe", ["Q1"], entity("Jane Roe", x={"qualifiers": {"P582": []}})), "", "no longer hers")
        self.assertEqual(ask("Jane Roe", ["Q1"], entity("Jane Roe", is_a="Q43229")), "", "not a person")
        self.assertEqual(ask("Jane Roe", ["Q1", "Q2"]), "", "two owners")
        self.assertEqual(accounts.owner("JaneRoe", "Jane Roe", {}, NOW, [0]), "")

    def test_a_post_only_proves_what_its_author_said(self):
        self.assertTrue(verify.is_speaker("Former adviser Jane Roe warned that AI speeds up code breaking", "Jane Roe on X"))
        self.assertFalse(verify.is_speaker("Acme was raided by the FBI", "Jane Roe on X"))
        self.assertFalse(verify.is_speaker("Freedonia says that Jane Roe resigned", "Jane Roe on X"))
        i = {"status": "unverified", "claim": "Jane Roe warned that AI is dangerous", "leads": [{"x_name": "Jane Roe"}]}
        self.assertEqual(roundup.level(i), roundup.UNPROVEN)
        self.assertEqual(roundup.level(dict(i, claim="Acme released Orbit 5")), roundup.LEVEL["unverified"])

    def test_links_to_official_pages_are_read_from_articles(self):
        page = '<p><a href="/other-story-here">More</a> the <a class="x" href="https://www.nsa.gov/a/joint-statement?utm_source=z#top">joint <b>statement</b></a> <a href="https://www.nsa.gov/">NSA</a></p>'
        self.assertEqual(official.links_in(page, "https://news.example/story"), {"https://www.nsa.gov/a/joint-statement": "joint statement"})

    def test_a_rumour_is_not_listed_beside_its_own_story(self):
        rumour = {"claim": "Freedonia released a draft AI law mandating safety teams and human control"}
        one = lambda t: 1
        self.assertTrue(roundup.alike(rumour, {"claim": "Freedonia publishes draft AI law with fines", "headline": "Freedonia drafts AI law"}, one))
        self.assertFalse(roundup.alike(rumour, {"claim": "Freedonia sued Acme over a chatbot", "headline": "Freedonia sues Acme"}, one))

    def test_currency_must_match(self):
        n = pipeline.numbers
        self.assertTrue(n("a $5,000 fine") <= n("fined $5,000 per day") and n("5,000 a day") <= n("fined $5,000"))
        self.assertFalse(n("a £5,000 fine") <= n("fined $5,000 per day"))

    def test_only_the_strongest_model_rewords(self):
        d = pipeline.Desk(CFG, {}, {"GROQ_API_KEY": "k"}, now=NOW, log=quiet)
        d.llm.lanes = [(d.llm.providers[0], "strong"), (d.llm.providers[0], "weak")]
        d.llm.down.add(d.llm.providers[0]["name"] + "/strong")
        i = {"id": "a", "headline": "Acme hacked", "summary": "Volt hacked Acme.", "claim": "", "evidence": [GuardTest.ev(None, "BBC", "Acme hacked")], "status": "confirmed"}
        with mock.patch.object(net, "request", side_effect=AssertionError("the weak model was asked")):
            roundup.put_plainly(d, [i])
        self.assertEqual((i["title"], i["plain"]), ("Acme hacked", "Volt hacked Acme."))

    def test_strong_models_of_all_providers_come_first(self):
        d = pipeline.Desk(CFG, {}, {"GEMINI_API_KEY": "k", "GROQ_API_KEY": "k"}, now=NOW, log=quiet)
        lists = [{"data": [{"id": i} for i in ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b")]}, {"data": [{"id": i} for i in ("gemini-4-hydrogen", "gemini-3.5-flash-lite")]}]
        with mock.patch.object(net, "get_json", side_effect=lists):
            self.assertEqual([m for _, m in d.llm._lanes()], ["openai/gpt-oss-120b", "gemini-4-hydrogen", "qwen/qwen3.8-27b", "openai/gpt-oss-20b", "gemini-3.5-flash-lite"])

    def test_gemini_models_are_chosen_from_the_free_ones(self):
        d = pipeline.Desk(CFG, {}, {"GEMINI_API_KEY": "k"}, now=NOW, log=quiet)
        offered = ["gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen", "gemini-helium", "gemini-3.6-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.1-pro-preview"]
        with mock.patch.object(net, "get_json", return_value={"data": [{"id": "models/" + m} for m in offered]}):
            self.assertEqual([m for _, m in d.llm._lanes()], ["gemini-4-hydrogen", "gemini-helium", "gemini-3.8-flash", "gemini-3.5-flash-lite"])

    def test_plain_words_may_not_add_anything(self):
        d = pipeline.Desk(CFG, {}, {"GROQ_API_KEY": "k"}, now=NOW, log=quiet)
        r = [{"id": x, "headline": "Acme robots exploit flaw CVE-7", "summary": "Volt says Acme robots exploit a flaw.", "claim": "", "evidence": [GuardTest.ev(None, "BBC", "Volt says Acme robots exploit flaw CVE-7")], "status": "confirmed"} for x in "abcd"]
        words = {"a": ("Robots misuse a weakness", "Volt says Acme robots used a weakness."), "b": ("Robots misuse 900 machines", "Bad."), "c": ("John Doe blamed", "John Doe did it."), "d": ("Robots take over", "Acme robots took over.")}
        replies = [{"reports": [{"id": k, "title": t, "plain": p} for k, (t, p) in words.items()]}, {"reports": [{"id": "a", "ok": True}, {"id": "d", "ok": False, "headline": "x", "summary": "y", "problem": "says more"}]}]
        with mock.patch.object(d.llm, "ask", side_effect=replies):
            roundup.put_plainly(d, r)
        self.assertEqual([i["title"] for i in r], ["Robots misuse a weakness"] + ["Acme robots exploit flaw CVE-7"] * 3)

    def test_user_posts_on_a_companys_page_are_not_the_company(self):
        c = collect.Collector(CFG, {})
        self.assertEqual(c.publisher("https://github.com/openai/codex/issues/71902"), (None, None))
        self.assertEqual(c.publisher("https://github.com/openai/codex/releases/tag/1")[0]["name"], "OpenAI")

    def test_past_round_ups_are_kept(self):
        with tempfile.TemporaryDirectory() as t:
            publish.write_roundup(("2026-07-01", "one", "# one"), t)
            publish.write_roundup(("2026-07-02", "two", "# two"), t)
            publish.write_roundup(("2026-07-03", "preview", "# preview"), t, keep=False)
            self.assertEqual(sorted(os.listdir(os.path.join(t, "roundups"))), ["2026-07-01.md", "2026-07-01.txt", "2026-07-02.md", "2026-07-02.txt"])
            self.assertEqual((self.read(t, "roundups/2026-07-01.txt"), self.read(t, "roundup.txt"), self.read(t, "roundup.md")), ("one\n", "preview\n", "# preview\n"))

    def test_what_does_not_fit_waits_for_tomorrow(self):
        d = pipeline.Desk(CFG, {}, {}, now=NOW, log=quiet)
        words = "Alpha Bravo Charlie Delta Echo Foxtrot Golf".split()
        d.state["incidents"] = {w: {"id": w, "claim": w, "headline": f"{w} chatbot hacked by {w.lower()}ware", "summary": "An AI attack.", "importance": 80 - n, "created": NOW - 3600, "updated": NOW, "status": "reported",
                                    "category": "security", "leads": [], "evidence": [dict(GuardTest.ev(None, "BBC", w), url="https://bbc.co.uk/" + w)], "history": []} for n, w in enumerate(words)}
        first, page = roundup.build(d)[1:]
        self.assertEqual([w in first for w in words], [w in page for w in words], "the short version has every story")
        d.now += 86400
        second = roundup.build(d)[1]
        self.assertEqual([w for w in words if w in first], words[:5])
        self.assertEqual([w for w in words if w in second], words[5:])

    def test_proofreader_leaves_a_sources_own_headline_alone(self):
        title = "Freedonia bans cars and car tech like AI from abroad"
        i = dict(self.inc() if hasattr(self, "inc") else GuardTest.inc(None), headline=title, summary="", evidence=[GuardTest.ev(None, "BBC", title)])
        fake = mock.Mock(enabled=True)
        fake.ask.return_value = {"reports": [{"id": i["id"], "ok": False, "headline": "Freedonia bans cars", "summary": "", "problem": "AI not in sources"}]}
        verify.proofread(fake, [i], NOW)
        self.assertEqual(i["headline"], title)

    def test_round_up_is_made_once_a_day_from_its_hour(self):
        at = lambda h, day: datetime(2026, 7, day, h, 30, tzinfo=roundup.ZoneInfo("Europe/London")).timestamp()
        s = {"roundup": {"day": "2026-07-01"}}
        self.assertEqual([roundup.due(s, at(*x), CFG) for x in ((9, 1), (2, 2), (6, 2), (23, 2))], [False, False, True, True])

    def test_ai_sorts_the_round_up(self):
        d = pipeline.Desk(CFG, {}, {"GROQ_API_KEY": "k"}, now=NOW, log=quiet)
        r = [{"id": x, "headline": h, "claim": h, "summary": "", "category": "security", "importance": 70} for x, h in (("a", "Acme robots hit by Volt"), ("b", "Volt attack on Acme robots"), ("c", "Zed share sale"), ("d", "Senator Jane Roe urges law after Volt attack on Acme robots"))]
        with mock.patch.object(d.llm, "ask", return_value={"reports": [{"id": "a", "part": "government"}, {"id": "b", "part": "nonsense", "same_as": "a"}, {"id": "c", "part": "none", "same_as": "a"}, {"id": "d", "part": "government", "same_as": "a"}, {"id": "zz"}, 5]}):
            self.assertEqual(roundup.sort_reports(d, r), ({"a": "government", "b": "safety", "c": "none", "d": "government"}, {"b": "a"}))

    def test_most_concerning_story_leads_each_part(self):
        d = pipeline.Desk(CFG, {}, {"GROQ_API_KEY": "k"}, now=NOW, log=quiet)
        words = {"a": "security", "b": "security", "c": "security", "x": "record", "y": "record"}
        d.state["incidents"] = {w: {"id": w, "claim": w, "headline": f"{w * 5} chatbot news {w * 6}", "summary": "An AI story.", "importance": 80 - n, "created": NOW - 3600, "updated": NOW, "status": "reported",
                                    "category": c, "leads": [], "evidence": [dict(GuardTest.ev(None, "BBC", w), url="https://bbc.co.uk/" + w)], "history": []} for n, (w, c) in enumerate(words.items())}

        def order(answer):
            def ask(system, *_, **__):
                if system != roundup.WORRY:
                    return {}
                if isinstance(answer, Exception):
                    raise answer
                return answer
            with mock.patch.object(d.llm, "ask", side_effect=ask):
                _, text, page = roundup.build(d, keep=False)
            found = [sorted((w for w in words if f"{w * 5} chatbot" in t), key=lambda w: t.index(f"{w * 5} chatbot")) for t in (text, page)]
            self.assertEqual(found[0], found[1], "both versions have the same order")
            self.assertEqual(re.findall(r"(?m)^(\d)\. \*", text), list("12345"), "numbered from top to bottom")
            return "".join(found[0])
        scored = lambda **k: {"reports": [{"id": i, "concern": n} for i, n in k.items()]}
        self.assertEqual(order(scored(a=40, b=40, c=90, x=10, y=75)), "cabyx", "equal scores keep their order")
        self.assertEqual(order(scored(a=1, b=2, x=1, y=2)), "abcyx", "a part without every score is left alone")
        self.assertEqual(order(scored(a="1", b=True, c=None, x=1, y=2.5)), "abcyx")
        for bad in ({}, {"reports": 5}, {"reports": [5, {}]}, llm.OutOfQuota("none left")):
            self.assertEqual(order(bad), "abcxy")

    def test_correction_is_sent_once(self):
        with tempfile.TemporaryDirectory() as t:
            path, state = os.path.join(t, "desk.db"), {}
            for n in range(4):
                self.w.wrong = "acme" if n == 2 else ""
                if n == 2:
                    for i in state["incidents"].values():
                        i["proofed"] = ""  # as if it had been written before proofreading existed
                d = self.run_desk(state, now=NOW + n * 60)
                store.save(path, d.state["incidents"].values(), d.changed, 0, d.merged, d.corrected)
                state = d.state
            c = sqlite3.connect(path)
            got = [m for m, in c.execute("SELECT message FROM updates") if "Correct" in m]
            c.close()
        self.assertEqual(len(got), 1)
        self.assertIn("Correction. Confirmed", got[0])

    def test_denial_in_a_title_is_never_support(self):
        d = collect.doc("https://www.bbc.co.uk/1", "Acme disputes report on stolen files", "", {"name": "BBC"}, "news", NOW)
        i = {"id": "a", "claim": "Acme had files stolen", "category": "security", "evidence": [], "judged": [], "headline": "", "summary": "", "unknown": ""}
        fake = mock.Mock(enabled=True)
        fake.ask.return_value = {"claims": [{"id": "a", "stances": [{"n": 1, "stance": "supports", "quote": "report on stolen files"}]}]}
        verify.judge(fake, [(i, [d])], ["BBC"])
        self.assertEqual(i["evidence"][0]["stance"], "contradicts")

    def test_database(self):
        with tempfile.TemporaryDirectory() as t:
            path = os.path.join(t, "desk.db")
            read = lambda q: (lambda c: (c.execute(q).fetchall(), c.close())[0])(sqlite3.connect(path))
            d = self.run_desk()
            for _ in range(2):  # saving twice must not send twice
                store.save(path, d.state["incidents"].values(), d.changed, 70)
            self.assertEqual(len(read("SELECT * FROM reports")), 5)
            sent = read("SELECT id, message FROM updates ORDER BY id")
            self.assertEqual(len(sent), 5)
            rumour = next(m for _, m in sent if "Nimbus" in m)
            self.assertIn("Automation failed to find a good source\nSeen on X (@randomguy): https://x.com/", rumour)
            self.assertEqual(read("SELECT publisher, stance FROM sources WHERE kind='lead'"), [("X (@randomguy)", "unverified")])
            self.assertTrue(all(m.startswith("*") and "https://" in m and len(m) < 1500 for _, m in sent))
            self.w.pages["techcrunch.com"] = rss(("Bloomberg wrong, Example Labs denies Lumen model operates lab robots", "https://techcrunch.com/deny", 0, "", ""))
            d = self.run_desk(d.state, now=NOW + 1800)
            store.save(path, d.state["incidents"].values(), d.changed, 70)
            last = read("SELECT id, message FROM updates ORDER BY id DESC LIMIT 1")[0]
            self.assertEqual(last[0], 6)
            self.assertIn("Update: now disputed", last[1])
            store.save(path, d.state["incidents"].values(), d.changed, 101)
            self.assertEqual(len(read("SELECT * FROM updates")), 6)
            self.w.pages["feeds.bbci.co.uk"] = rss(("Nimbus hacked and Nimbus model weights leaked by Volt group", "https://www.bbc.co.uk/news/9", 0, "", ""))
            d = self.run_desk(d.state, now=NOW + 3600)
            store.save(path, d.state["incidents"].values(), d.changed, 70)
            self.assertIn("Update: now one source so far", read("SELECT message FROM updates ORDER BY id DESC LIMIT 1")[0][0])
            self.assertEqual(read("SELECT * FROM sources WHERE kind='lead'"), [])

    def test_all_sources_down(self):
        self.w.pages = {}
        d = self.run_desk()
        self.assertEqual(d.state["incidents"], {})
        self.assertTrue(all(h["error"] for h in d.state["health"].values()))

    def test_pasted_post(self):
        self.w.pages = {}
        d = self.run_desk(env={"GROQ_API_KEY": "k", "CHECK_X_POST": f"https://twitter.com/dana_example/status/{T_ALTMAN}?s=20"})
        self.assertEqual(self.by(d, "Orion")["status"], "official")

    def test_x_budget(self):
        seen = []
        with mock.patch.object(net, "get_json", side_effect=lambda u, **k: seen.append(u) or {"data": []}):
            state = {k: type(v)() for k, v in pipeline.EMPTY.items()}
            start = 1798761600  # 1 January 2027
            for half_hour in range(31 * 48):
                collect.Collector(CFG, state, start + half_hour * 1800).read_x_api("key")
        self.assertLessEqual(len(seen) * 10 * 0.005, 5.0)
        self.assertGreater(len(seen), 90)


class GuardTest(unittest.TestCase):
    def inc(self):
        return {"id": "a", "claim": "Acme lost 5 files", "category": "security", "evidence": [], "judged": [], "headline": "", "summary": "", "unknown": ""}

    def judged(self, **answer):
        d = collect.doc("https://www.bbc.co.uk/1", "Acme AI lost five customer files", "", {"name": "BBC"}, "news", NOW)
        fake = mock.Mock(enabled=True)
        fake.ask.return_value = {"claims": [{"id": "a", **answer}]}
        i = self.inc()
        verify.judge(fake, [(i, [d])], ["BBC"])
        return i

    def test_invented_quote_is_rejected(self):
        self.assertEqual(self.judged(stances=[{"n": 1, "stance": "supports", "quote": "Acme admits total failure"}])["evidence"], [])

    def test_invented_number_is_rejected(self):
        i = self.judged(stances=[{"n": 1, "stance": "supports", "quote": "lost five customer files"}], headline="Acme lost 9,000 files", summary="Acme lost customer files.")
        self.assertEqual(i["headline"], "Acme AI lost five customer files")
        self.assertEqual(i["summary"], "Acme lost customer files.")

    def ev(self, pub, title="t", kind="news", stance="supports", **k):
        return {"publisher": pub, "group": pub, "kind": kind, "stance": stance, "title": title, **k}

    def test_verdicts(self):
        v = verify.verdict
        self.assertEqual(v([self.ev("A", "same agency words here now"), self.ev("B", "same agency words here now")], "security"), "reported")
        self.assertEqual(v([self.ev("A", "one thing"), self.ev("B", "other words", derivative=True)], "security"), "reported")
        self.assertEqual(v([self.ev("Someone", kind="person")], "security"), "held", "a person's post only backs what they said")
        self.assertEqual(v([self.ev("A", "x"), self.ev("B", "y", stance="contradicts")], "security"), "disputed")
        self.assertEqual(v([], "record"), "held")
        self.assertEqual(v([self.ev("FCA", kind="authority")], "statement"), "official")
        self.assertEqual(v([self.ev("FCA", "a b c", kind="authority"), self.ev("BBC", "x y z")], "statement"), "confirmed")

    def test_derivative(self):
        d = {"publisher": "The Verge", "title": "Acme was hacked, according to the Wall Street Journal", "snippet": ""}
        self.assertTrue(verify.is_derivative(d, ["Wall Street Journal", "The Verge"]))
        for title, want in (("Hackers also tried to break into Acme and failed, Reuters reports", True), ("Acme reportedly fends off intrusion", True),
                            ("Acme was hacked, company says in filing", False), ("Reuters sued by Acme", False)):
            self.assertEqual(verify.is_derivative({"publisher": "TNW", "title": title, "snippet": ""}, ["Reuters"]), want, title)

    def test_hacker_news(self):
        def fake(url, **k):
            hit = lambda t, u, n: {"title": t, "url": u, "points": n, "created_at": "2026-12-25T10:00:00Z"}
            if "query=twitter.com" in url:
                return {"hits": [hit("A model silently removed our data", "https://twitter.com/someone/status/2136311263143874671", 500)]}
            return {"hits": []} if "query=x.com" in url else {"hits": [
                hit("Court orders maker to halt sales", "https://www.reuters.com/a", 900), hit("Low vote", "https://www.reuters.com/b", 61),
                hit("OpenAI's proof of a conjecture", "https://github.com/openai/math", 87), hit("Not theirs", "https://github.com/openai-fan/math", 87)]}
        c = collect.Collector(CFG, {})
        with mock.patch.object(net, "get_json", side_effect=fake):
            x, _ = c.read_hn({"in_url": True})
            top, docs = c.read_hn({"min_points": 60})
        self.assertEqual(x[0]["x_url"], "https://x.com/someone/status/2136311263143874671")
        self.assertEqual([(d["publisher"], d["kind"]) for d in docs], [("Reuters", "news"), ("OpenAI", "company")])
        self.assertEqual(len(top), 4)

    def check_one(self, title, claim, stance, own=False, quote=""):
        d = collect.doc("https://www.bbc.co.uk/1", title, "", {"name": "BBC"}, "news", NOW)
        i = dict(self.inc(), claim=claim, leads=[{"id": d["id"]}] if own else [])
        fake = mock.Mock(enabled=True)
        fake.ask.return_value = {"claims": [{"id": "a", "stances": [{"n": 1, "stance": stance, "quote": quote}]}]}
        verify.judge(fake, [(i, [d])], ["BBC"])
        return [e["stance"] for e in i["evidence"]]

    def test_claims_return_to_their_own_item(self):
        d = pipeline.Desk(CFG, {}, {}, log=quiet)
        lead = lambda t: {"title": t, "text": "", "source": "BBC"}
        batch = [lead("Acme sued over chatbot advice in Freedonia"), lead("Orbit 5 beats doctors at reading scans"), lead("Minister Jane Roe calls for AI pause")]
        out, bad = d.align(batch, [{"n": 1, "claim": "The Orbit 5 model beats doctors at reading scans"}, {"n": 3, "claim": "Minister John Doe calls for an AI pause"},
                                   {"n": 2, "claim": "Volt group leaked Nimbus weights"}])
        self.assertEqual([(i["n"], i["claim"]) for i in out], [(2, "The Orbit 5 model beats doctors at reading scans"), (3, "Minister Jane Roe calls for AI pause")])
        self.assertEqual(bad, 1)

    def test_names_must_come_from_a_source(self):
        title = "UK PM Jane Roe says attack on the Department for Work was AI-enabled"
        self.assertEqual(foreign_names("UK PM John Doe says attack was AI-enabled", title), ["John Doe"])
        for fine in ("Prime Minister Jane Roe says attack was AI-enabled", "The United Kingdom was attacked on New Year", "Jane Roe's office confirms attack"):
            self.assertEqual(foreign_names(fine, title), [])
        i = dict(self.inc(), headline="UK PM John Doe says attack was AI-enabled", summary="An attack was AI-enabled. John Doe said so.", leads=[], evidence=[self.ev("BBC", title)])
        self.assertTrue(verify.fix_names(i))
        self.assertEqual((i["headline"], i["summary"]), (title, "An attack was AI-enabled."))

    def test_a_source_must_mention_the_speaker(self):
        claim = "Incoming Senate Majority Leader Jane Roe called on Congress to pass AI laws after the Acme breach."
        ok = verify.names_speaker
        self.assertFalse(ok(claim, "Acme confirms hackers stole its code in breach"))
        self.assertTrue(ok(claim, "Roe wants AI guardrails after Acme breach"))
        self.assertTrue(ok("The Freedonia Cyber Agency warned banks about AI agents", "FCA alert: AI agents threaten banks"))
        self.assertTrue(ok("Researchers said that Orbit 5 can be jailbroken", "Orbit 5 jailbreak found"))
        self.assertTrue(ok("Acme released Orbit 5", "Orbit 5 is out"), "not about speech")
        self.assertEqual(self.check_one("Acme confirms hackers stole its code in breach", claim, "supports"), [])

    def test_qualifiers_are_kept(self):
        src = "Incoming Senate Majority Leader Jane Roe called on Congress to act. Former Acme chief John Doe agreed."
        self.assertEqual(keep_qualifiers("Senate Majority Leader Jane Roe called for laws. Jane Roe spoke.", src), "Incoming Senate Majority Leader Jane Roe called for laws. Jane Roe spoke.")
        for fine in ("The incoming Senate Majority Leader called for laws.", "Jane Roe called for laws."):
            self.assertEqual(keep_qualifiers(fine, src), fine)

    def test_abbreviations_vouch_only_for_their_full_name(self):
        src = "UK PM Jane Roe warns AI may outpace control, citing an AISI finding that RSI has accelerated, as NIST and DOD agree"
        self.assertEqual(foreign_names("UK PM Rex Stone warns AI could outpace human control", src), ["Rex Stone"])
        for fine in ("The National Institute of Standards and Technology agrees", "The Department of Defense agrees"):
            self.assertEqual(foreign_names(fine, src), [])

    def test_quotes_find_their_source(self):
        self.assertTrue(contains_quote("Meet Orbit 5, aka Big Cheese. It has 1T parameters.", "Meet Orbit 5, aka Big Cheese"))
        self.assertFalse(contains_quote("Orbit 5.5 is here today", "Orbit 5 is here"))
        docs = [{"title": "Acme opens an office"}, {"title": "Acme hacked by Volt group, chats exposed"}]
        s = {"n": 1, "stance": "supports", "quote": "hacked by Volt group"}
        self.assertEqual(verify.by_quote(docs, [s]), {2: s})

    def test_a_story_is_backed_by_its_own_article(self):
        title, claim = "At a hearing, Acme's strategy chief pledged faster safety reports", "Acme's strategy chief pledged faster safety reports at a hearing"
        self.assertEqual(self.check_one(title, claim, "unrelated", own=True), ["supports"])
        self.assertEqual(self.check_one(title, claim, "unrelated"), [])

    def test_no_dispute_without_a_denial(self):
        self.assertEqual(self.check_one("Customers can now run our models", "Acme lets customers run models", "contradicts", quote="can now run our models"), [])
        self.assertEqual(self.check_one("Acme denies customers can run its models", "Acme lets customers run models", "contradicts"), ["contradicts"])
        self.assertEqual(self.check_one("The Acme claim was false, court finds", "Acme lets customers run models", "contradicts", quote="Acme claim was false"), ["contradicts"])

    def test_absences_are_dropped(self):
        self.assertEqual(drop_absences("Acme ranks first but does not detail its safety tests. No further details are provided."), "Acme ranks first.")
        i = {"headline": "Acme puts security first", "summary": "Acme said security comes first. She did not mention any law.", "evidence": []}
        verify.fix_counts(i)
        self.assertEqual(i["summary"], "Acme said security comes first.")

    def test_real_official_warnings_are_recognised(self):
        official = lambda t: pipeline.Desk.official({"kind": "authority", "title": t})
        for t in ("FCA urges consumers to stay in control, as 1 in 8 comfortable letting AI agents invest on their behalf",
                  "Check the firm before you invest, FCA warns, as AI scams rise",
                  "Cyber Actors Use Super Intelligence to Automate Attacks Against US Government and Private Sector",
                  "Defending Against Malicious Use of Agentic Offensive Frameworks",
                  "CMA launches investigation into Meta's restrictions on AI agents"):
            self.assertTrue(official(t), t)
        for t in ("FCA fines Equifax over failures to protect consumer credit data", "FCA makes investment costs clearer and simpler",
                  "Government announces new AI skills programme", "Making mortgages fit real lives, for all of life"):
            self.assertFalse(official(t), t)

    def test_warning_stays_in_the_headline(self):
        ev = [{"kind": "authority", "stance": "supports", "title": "FCA urges consumers to stay in control of AI agents"}]
        i = {"headline": "FCA says 1 in 8 adults comfortable with AI agents", "evidence": ev}
        self.assertTrue(verify.keep_warning(i))
        self.assertEqual(i["headline"], ev[0]["title"])
        self.assertFalse(verify.keep_warning(i))
        self.assertFalse(verify.keep_warning({"headline": "AISI tests a model", "evidence": [{"kind": "authority", "stance": "supports", "title": "AISI tests a model"}]}))

    def test_same_headline(self):
        self.assertTrue(verify.same_headline("Alibaba launches Qwen-Image-3.5 model preserving details across 100+ edits", "Alibaba releases Qwen-Image-3.5 model preserving details across edits"))
        self.assertFalse(verify.same_headline("Google releases Gemini 4 Neon model for faster coding", "Google releases Gemini 4 Hydrogen model for faster coding"))
        self.assertFalse(verify.same_headline("OpenAI releases GPT-6.2 Astra model today", "OpenAI releases GPT-6.3 Astra model today"))

    def test_nth_time_needs_a_source(self):
        i = {"headline": "Wyoming declares emergency for fourth time", "summary": "Fine.", "evidence": [
            {"stance": "supports", "title": "Wyoming becomes fourth state to declare emergency"}]}
        self.assertTrue(verify.fix_counts(i))
        self.assertEqual((i["headline"], i["summary"]), ("Wyoming becomes fourth state to declare emergency", "Fine."))
        self.assertFalse(verify.fix_counts({"headline": "Hacked for third time", "summary": "", "evidence": [{"stance": "supports", "title": "Acme hacked for a third time"}]}))

    def test_own_site(self):
        c = collect.Collector(CFG, {})
        self.assertEqual(c.own_site("https://www.notion.com/help/x", "Notion says customers were affected")[1], "company")
        self.assertIsNone(c.own_site("https://notion.evil.example/x", "Notion says customers were affected")[1])
        self.assertIsNone(c.own_site("https://acme.substack.com/p/x", "Substack post on Acme")[1])

    def test_same_story_without_ai(self):
        one = lambda t: 1
        self.assertTrue(verify.same_story("OpenAI releases GPT-6.3 Astra model", "GPT-6.3 Astra released by OpenAI as new model", one))
        self.assertFalse(verify.same_story("OpenAI releases GPT-6.3 Astra model", "OpenAI releases GPT-6.2 Astra model", one))

    def test_text(self):
        self.assertFalse(on_domain("https://notbbc.co.uk/x", ["bbc.co.uk"]))
        self.assertFalse(on_domain("https://bbc.co.uk@evil.example/x", ["bbc.co.uk"]))
        self.assertEqual(clean_url("javascript:alert(1)"), "")
        self.assertEqual(clean_url("https://www.ft.com/a?accessToken=z&sharetype=gift&token=q&id=7"), "https://www.ft.com/a?id=7")
        self.assertEqual(clean_url("https://www.theverge.com/a?view_token=eyJ.x"), "https://www.theverge.com/a")
        self.assertTrue(contains_quote("OpenAI’s model, Lumen, was hacked", "openai's model Lumen was"))

    def test_dates_as_sites_really_write_them(self):
        want = collect.when("2026-12-29T10:00:00Z")
        for t in ("Tuesday, December 29, 2026 - 10:00", "Tue, 29 Dec 2026 10:00:00 GMT", "29 December 2026 10:00", "Dec. 29th, 2026, 10:00 a.m.", "29/12/2026 10:00", "12/29/2026 10:00"):
            self.assertEqual(collect.when(t), want, t)
        self.assertEqual(collect.when("December 29, 2026 1:30 p.m."), want + 3.5 * 3600)
        for t in ("", None, "yesterday", "Foo 31, 2026", "31/02/2026"):
            self.assertIsNone(collect.when(t), t)

    def test_damaged_feed_is_salvaged(self):
        self.assertEqual(len(collect.parse_feed(rss(("Good", "https://a.example/1", 1, "", ""), ("Bad & broken", "https://a.example/2", 1, "", "")))), 1)
        with self.assertRaises(ValueError):
            collect.parse_feed(b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>')

    def test_openrouter_never_uses_a_paid_model(self):
        with mock.patch.object(net, "get_json", return_value={"data": [{"id": "openai/gpt-oss-120b"}, {"id": "qwen/qwen3:free"}]}):
            lanes = llm.LLM(CFG, {"ai": {}}, {"OPENROUTER_API_KEY": "k"})._lanes()
        self.assertEqual([m for _, m in lanes], ["qwen/qwen3:free"])

    def test_page_reader(self):
        page = b'<li><time>Dec 21, 2026</time><a href="/launch"><img></a><a href="/launch"><span><h3>Big thing</h3></span></a><p>Why it matters.</p></li><li><a href="/careers">Jobs</a></li>'
        with mock.patch.object(net, "request", return_value=page):
            got = collect.Collector(CFG, {}).read_page(next(c for c in CFG["companies"] if c["name"] == "Anthropic"))
        self.assertEqual([(g["title"], g["link"], bool(g["date"])) for g in got], [("Big thing", "https://www.anthropic.com/launch", True)])


if __name__ == "__main__":
    unittest.main()
