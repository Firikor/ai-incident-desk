"""Whose X account is this? A display name and a blue tick can be had by anyone, so neither is proof. Wikidata lists the
accounts of well-known people. If it does not know an account, the account stays unproven."""
import re
import time
import unicodedata
from urllib.parse import quote

from . import net

DAY = 86400


def words(s):
    s = unicodedata.normalize("NFKD", s or "")
    return re.findall(r"[a-z]{2,}", "".join(c for c in s if not unicodedata.combining(c)).lower())


def same_person(listed, shown):
    """The listed full name must be in the name that the account shows."""
    a = words(listed)
    return len(a) >= 2 and set(a) <= set(words(shown))


def owner(handle, shown, cache, now, budget):
    """The proven name behind an account, or "". budget: [lookups left in this run]."""
    known = cache.get(handle.lower())
    if known and now - known["t"] < 30 * DAY:
        return known["name"] if same_person(known["name"], shown) else ""
    if budget[0] <= 0 or not re.fullmatch(r"\w{2,20}", handle) or len(words(shown)) < 2:
        return ""
    budget[0] -= 1
    api = "https://www.wikidata.org/w/api.php?format=json&action="
    try:
        found = [x["title"] for x in net.get_json(api + "query&list=search&srlimit=3&srsearch=" + quote("haswbstatement:P2002=" + handle))["query"]["search"]]
        time.sleep(3)
        name = ""
        if len(found) == 1:  # two owners for one account means that something is wrong
            e = net.get_json(api + "wbgetentities&props=claims|labels&languages=en&ids=" + found[0])["entities"][found[0]]
            time.sleep(3)
            human = any(c["mainsnak"].get("datavalue", {}).get("value", {}).get("id") == "Q5" for c in e["claims"].get("P31", []))
            current = any(str(c["mainsnak"].get("datavalue", {}).get("value", "")).lower() == handle.lower() and c.get("rank") != "deprecated" and "P582" not in c.get("qualifiers", {})
                          for c in e["claims"].get("P2002", []))
            name = e.get("labels", {}).get("en", {}).get("value", "") if human and current else ""
    except (net.HttpError, ValueError, KeyError, TypeError, AttributeError):
        return ""  # not an answer, so it is asked again next time
    cache[handle.lower()] = {"t": now, "name": name}
    return name if same_person(name, shown) else ""
