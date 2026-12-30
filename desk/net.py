"""Small HTTP layer. Standard library only, so there is nothing to install."""
import gzip
import json
import time
import urllib.error
import urllib.request

UA = "AIIncidentDesk/1.0 (news verification bot; one visit every 30 minutes)"
MAX_BYTES = 12_000_000


class HttpError(Exception):
    def __init__(self, status, message="", headers=None):
        super().__init__(f"HTTP {status} {message}".strip())
        self.status, self.headers = status, headers or {}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Requests that carry a key never follow a redirect to another host."""

    def redirect_request(self, *a, **k):
        return None


_open = urllib.request.build_opener()
_open_keyed = urllib.request.build_opener(_NoRedirect)


def request(url, data=None, headers=None, timeout=25, retries=1):
    if not url.startswith("https://"):
        raise ValueError("only https addresses are fetched")
    headers = {"User-Agent": UA, "Accept-Encoding": "gzip", **(headers or {})}
    if data is not None:
        data = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    opener = _open_keyed if "Authorization" in headers else _open
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with opener.open(req, timeout=timeout) as r:
                body = r.read(MAX_BYTES + 1)
                if len(body) > MAX_BYTES:
                    raise HttpError(0, "response too large")
                if r.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                return body
        except urllib.error.HTTPError as e:
            if e.code >= 500 and attempt < retries:
                time.sleep(2)
                continue
            detail = e.read(300).decode("utf-8", "replace")
            raise HttpError(e.code, detail, dict(e.headers or {})) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if attempt < retries:
                time.sleep(2)
                continue
            raise HttpError(0, str(getattr(e, "reason", e))) from None


def get_json(url, headers=None, **k):
    return json.loads(request(url, headers=headers, **k))
