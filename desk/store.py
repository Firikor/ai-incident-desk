"""The database other tools read, such as a WhatsApp sender. One SQLite file with four tables.

roundups one message a day in three parts, ready to send:  SELECT day, message FROM roundups WHERE day > ? ORDER BY day
reports  the current version of every published report
sources  what backs or contradicts each report; stance 'unverified' marks where a claim without a good source was seen
updates  messages ready to send, oldest first, for reports of at least send_min_importance (config.json). Rows are only ever added, so a sender just has to
         remember the last id it sent:  SELECT id, message FROM updates WHERE id > ? ORDER BY id
"""
import os
import sqlite3
from datetime import datetime, timezone

from . import verify
from .text import clip

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
  id TEXT PRIMARY KEY, category TEXT NOT NULL, status TEXT NOT NULL, headline TEXT NOT NULL, summary TEXT NOT NULL,
  still_open TEXT NOT NULL, importance INTEGER NOT NULL, first_seen TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sources (
  report_id TEXT NOT NULL REFERENCES reports(id), publisher TEXT NOT NULL, kind TEXT NOT NULL, stance TEXT NOT NULL,
  title TEXT NOT NULL, url TEXT NOT NULL, published TEXT, PRIMARY KEY (report_id, url));
CREATE TABLE IF NOT EXISTS updates (
  id INTEGER PRIMARY KEY AUTOINCREMENT, report_id TEXT NOT NULL, status TEXT NOT NULL,
  message TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS roundups (day TEXT PRIMARY KEY, message TEXT NOT NULL, created TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS updates_by_report ON updates(report_id, id);
"""
LEVEL = {"confirmed": "Confirmed", "official": "Straight from the source", "reported": "One source so far", "disputed": "Disputed",
         "unverified": "Automation failed to find a good source"}


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if t else None


def message(i, again, correction=False):
    """Plain text with WhatsApp's *bold*, short enough to read in a chat."""
    want = "contradicts" if i["status"] == verify.DISPUTED else "supports"
    seen, links = set(), []
    for e in sorted(i["evidence"], key=lambda e: e["stance"] != want):
        if e["publisher"] not in seen:
            seen.add(e["publisher"])
            links.append(f"{e['publisher']}: {e['url']}")
    if not i["evidence"]:
        for x in i["leads"]:
            where = "Seen on " + verify.seen_on(x)
            if where not in seen and not x.get("x_gone"):
                seen.add(where)
                links.append(f"{where}: {x.get('x_url') or x['url']}")
    head = i["headline"].replace("*", "")
    parts = [f"*{head}*", ("Update: now " + LEVEL[i["status"]][0].lower() + LEVEL[i["status"]][1:]) if again else LEVEL[i["status"]]]
    if correction:
        parts[1] = "Correction. " + LEVEL[i["status"]]
    if i["summary"]:
        parts.append(clip(i["summary"], 400))
    return "\n".join(parts + links[:3])


def save(path, incidents, changed, send_from=0, merged=(), corrected=(), daily=None):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    db = sqlite3.connect(path)
    try:
        with db:  # all or nothing
            db.executescript(SCHEMA)
            live = [i for i in incidents if i["status"] != verify.HELD and i["headline"]]
            for i in live:
                db.execute("INSERT INTO reports VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET status=excluded.status, headline=excluded.headline, "
                           "summary=excluded.summary, still_open=excluded.still_open, importance=excluded.importance, updated=excluded.updated",
                           (i["id"], i["category"], i["status"], i["headline"], i["summary"], i["unknown"], i["importance"], iso(i["created"]), iso(i["updated"])))
                if i["status"] == verify.UNVERIFIED:
                    for x in i["leads"]:
                        db.execute("INSERT OR IGNORE INTO sources VALUES (?,?,?,?,?,?,?)",
                                   (i["id"], verify.seen_on(x), "lead", "unverified", i["claim"], x.get("x_url") or x["url"], iso(x["date"])))
                else:
                    db.execute("DELETE FROM sources WHERE report_id=? AND stance='unverified'", (i["id"],))
                for e in i["evidence"]:
                    db.execute("INSERT INTO sources VALUES (?,?,?,?,?,?,?) ON CONFLICT(report_id, url) DO UPDATE SET stance=excluded.stance",
                               (i["id"], e["publisher"], e["kind"], e["stance"], e["title"], e["url"], iso(e["date"])))
            ids = {i["id"] for i in live}
            for gone in merged:
                db.execute("DELETE FROM sources WHERE report_id=?", (gone,))
                db.execute("DELETE FROM reports WHERE id=?", (gone,))
            for i in changed:
                if i["id"] not in ids or i["importance"] < send_from:
                    continue
                last = db.execute("SELECT status FROM updates WHERE report_id=? ORDER BY id DESC LIMIT 1", (i["id"],)).fetchone()
                if not last or last[0] != i["status"]:
                    db.execute("INSERT INTO updates (report_id, status, message, created) VALUES (?,?,?,?)",
                               (i["id"], i["status"], message(i, bool(last)), iso(i["updated"])))
            if daily:
                db.execute("INSERT OR REPLACE INTO roundups VALUES (?,?,strftime('%Y-%m-%dT%H:%M:%SZ','now'))", daily)
            # A report that was already sent with wrong wording gets a correction, once.
            for i in live:
                last = db.execute("SELECT id, message FROM updates WHERE report_id=? ORDER BY id DESC LIMIT 1", (i["id"],)).fetchone()
                if i["id"] in corrected and last and f"*{i['headline'].replace('*', '')}*" not in last[1]:
                    db.execute("INSERT INTO updates (report_id, status, message, created) VALUES (?,?,?,?)",
                               (i["id"], i["status"], message(i, True, True), iso(i["updated"])))
    finally:
        db.close()
