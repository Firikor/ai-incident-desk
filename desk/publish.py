"""Writes the public files: the data behind the page, an RSS feed, and optional Discord messages."""
import json
import os
from datetime import datetime, timezone
from email.utils import format_datetime
from xml.sax.saxutils import escape

from . import net, verify

LABEL = {"confirmed": "Confirmed", "official": "Straight from the source", "reported": "One source", "disputed": "Disputed",
         "unverified": "Automation failed to find a good source"}


def label(i):
    return LABEL[i["status"]]


def public(i):
    leads = [{"source": x["source"], "url": x.get("x_url") or x["url"], "date": x["date"],
              **({"x": x["x_handle"]} if x.get("x_url") and x.get("x_handle") not in (None, "i") else {}),
              **({"gone": True} if x.get("x_gone") else {})} for x in i["leads"]]
    ev = [{k: e[k] for k in ("publisher", "kind", "url", "title", "date", "stance", "derivative")} for e in i["evidence"]]
    return {k: i[k] for k in ("id", "category", "status", "headline", "summary", "unknown", "importance", "created", "updated", "history", "search")} | {
        "leads": leads[:12], "evidence": ev[:16]}


def write(desk, folder):
    incs = [i for i in desk.state["incidents"].values() if i["status"] != verify.HELD and i["headline"]]
    incs.sort(key=lambda i: -i["updated"])
    health = desk.state["health"]
    data = {"title": desk.cfg["site"]["title"], "generated": desk.now, "ai": desk.llm.enabled, "catching_up": desk.catching_up,
            "checking": sum(1 for i in desk.state["incidents"].values() if i["status"] == verify.HELD),
            "sources": [{"name": n, "ok": not h.get("error"), "last_ok": h.get("last_ok")} for n, h in sorted(health.items())],
            "incidents": [public(i) for i in incs[:300]]}
    os.makedirs(os.path.join(folder, "data"), exist_ok=True)
    with open(os.path.join(folder, "data", "incidents.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    site = (desk.env.get("SITE_URL") or desk.cfg["site"]["url"]).rstrip("/")
    items = []
    for i in incs[:60]:
        yes = [e for e in i["evidence"] if e["stance"] == "supports"]
        first = (yes or i["evidence"] or i["leads"])[0]
        body = " ".join(filter(None, [i["summary"], "Sources: " + ", ".join(dict.fromkeys(e["publisher"] for e in yes)) + "." if yes else "Seen on: " + verify.seen_on(first) + "." if not i["evidence"] else ""]))
        items.append("<item><title>%s</title><link>%s</link><guid isPermaLink=\"false\">%s</guid><pubDate>%s</pubDate><category>%s</category><description>%s</description></item>" % (
            escape(f"[{label(i)}] {i['headline']}"), escape(f"{site}/#{i['id']}" if site else first.get("x_url") or first["url"]),
            f"{i['id']}-{i['status']}", format_datetime(datetime.fromtimestamp(i["updated"], timezone.utc)), i["category"], escape(body)))
    with open(os.path.join(folder, "feed.xml"), "w", encoding="utf-8") as f:
        f.write(f'<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel><title>{escape(data["title"])}</title><link>{escape(site or "https://github.com")}</link>'
                f"<description>AI incidents, checked against named sources</description>{''.join(items)}</channel></rss>\n")


def write_roundup(daily, folder, keep=True):
    """The latest round-up at addresses that never change, and a copy per day. .txt is the short version, .md the full one."""
    day, *texts = daily
    os.makedirs(os.path.join(folder, "roundups"), exist_ok=True)
    for name in ["roundup"] + [os.path.join("roundups", day)] * keep:
        for text, kind in zip(texts, (".txt", ".md")):
            with open(os.path.join(folder, name + kind), "w", encoding="utf-8") as f:
                f.write(text + "\n")


def notify(desk):
    hook = desk.env.get("DISCORD_WEBHOOK", "").strip()
    if not hook.startswith("https://discord.com/api/webhooks/"):
        return
    for i in [i for i in desk.changed if i["status"] != verify.HELD and i["headline"]][:8]:
        src = "\n".join(f"{e['publisher']}: <{e['url']}>" for e in i["evidence"] if e["stance"] == "supports") \
            or "\n".join(f"Seen on {verify.seen_on(x)}: <{x.get('x_url') or x['url']}>" for x in i["leads"][:3] if not i["evidence"])
        try:
            net.request(hook, data={"content": f"**{label(i)}: {i['headline']}**\n{i['summary']}\n{src}"[:1900], "allowed_mentions": {"parse": []}})
        except net.HttpError as e:
            print(f"  Discord message not sent: HTTP {e.status}")
