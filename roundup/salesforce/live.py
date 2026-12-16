"""LiveReader: read-only Salesforce REST, for a host NAC approves. Claude never runs this.

How it reads:
- Signs in once with the OAuth client-credentials flow (an integration user NAC's Salesforce admin
  creates), or with a signed-in scheduler's own token (SF_AUTH = "as_user", not built yet).
- Sends GET /services/data/<version>/query with SOQL built only from the mapping's allowlist, and
  follows nextRecordsUrl until done.
- After the first full read, asks only for records changed since the last one (SystemModstamp), and
  re-reads everything once a day so deletions drop out.
- Reads the Sforce-Limit-Info header on every answer. NAC's daily API allowance is shared, so it slows
  down near SF_LIMIT_SLOW_AT and stops near SF_LIMIT_STOP_AT.
- Keeps an "as of" time per object. An object whose read fails keeps its last good copy, marked ⚠.

SalesforceHttp is the only code that talks to Salesforce. It has two methods: token(), which sends the
one POST that asks for a sign-in token, and get(). tests/test_salesforce_live.py fails if any other
kind of request appears anywhere in this package.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Protocol

from .. import config as C
from .gateway import BaseReader
from .mapping import Mapping, MappingError, MappingNotReady, Source, build_count_query, build_query

_LIMIT_RE = re.compile(r"api-usage=(\d+)/(\d+)")


class SalesforceError(RuntimeError):
    """Salesforce answered with an error (the message never includes a secret)."""


class ApiLimitNear(SalesforceError):
    """NAC's shared daily API allowance is nearly used up; Roundup stops asking until tomorrow."""


class Response(Protocol):
    status_code: int
    headers: dict

    def json(self): ...


class Transport(Protocol):
    def request(self, method: str, url: str, *, headers=None, data=None, params=None) -> Response: ...


class RequestsTransport:
    """The real network, through the requests library (tests use a fake transport instead)."""

    def __init__(self, timeout: float = 30.0):
        import requests
        self._session = requests.Session()
        self._timeout = timeout

    def request(self, method, url, *, headers=None, data=None, params=None):
        return self._session.request(method, url, headers=headers, data=data, params=params, timeout=self._timeout)


@dataclass(frozen=True)
class Connection:
    """Where and how to sign in. Secrets come from the host's environment, never from the repository."""
    name: str
    domain: str             # https://<my-domain>.my.salesforce.com
    client_id: str = ""
    client_secret: str = ""

    def __repr__(self) -> str:  # never print a secret, even by accident
        return f"Connection({self.name!r}, {self.domain!r}, client_id=***, client_secret=***)"


class SalesforceHttp:
    """The only door to Salesforce: token() and get(), nothing else."""

    def __init__(self, conn: Connection, transport: Transport | None = None,
                 user_token: Callable[[], str] | None = None, api_version: str = C.SF_API_VERSION,
                 sleep: Callable[[float], None] = time.sleep, slow_at: float = C.SF_LIMIT_SLOW_AT,
                 stop_at: float = C.SF_LIMIT_STOP_AT, slow_seconds: float = 2.0):
        self.conn = conn
        self.api_version = api_version
        self._transport = transport or RequestsTransport()
        self._user_token = user_token
        self._sleep = sleep
        self._slow_at, self._stop_at, self._slow_seconds = slow_at, stop_at, slow_seconds
        self._token: str | None = None
        self._instance = conn.domain.rstrip("/")
        self.usage: tuple[int, int] | None = None
        self.calls = 0

    # -- the one POST -----------------------------------------------------------
    def token(self, force: bool = False) -> str:
        if self._token and not force:
            return self._token
        if self._user_token is not None:  # SF_AUTH = "as_user": the scheduler's own sign-in
            self._token = self._user_token()
            return self._token
        resp = self._transport.request(
            "POST", f"{self.conn.domain.rstrip('/')}/services/oauth2/token",
            data={"grant_type": "client_credentials", "client_id": self.conn.client_id,
                  "client_secret": self.conn.client_secret})
        if resp.status_code != 200:
            raise SalesforceError(f"Salesforce refused Roundup's sign-in (HTTP {resp.status_code}). "
                                  "Ask the Salesforce admin to check the integration user and its app.")
        body = resp.json()
        self._token = body["access_token"]
        self._instance = (body.get("instance_url") or self.conn.domain).rstrip("/")
        return self._token

    # -- every other request ------------------------------------------------------
    def get(self, path: str, params: dict | None = None) -> dict:
        if not path.startswith("/services/data/"):
            raise SalesforceError("Roundup only reads Salesforce's data API.")
        self._before_call()
        for attempt in (1, 2):
            resp = self._transport.request("GET", f"{self._instance}{path}", params=params, headers={
                "Authorization": f"Bearer {self.token(force=attempt == 2)}", "Accept": "application/json"})
            self.calls += 1
            self._read_limits(resp.headers or {})
            if resp.status_code == 401 and attempt == 1:
                continue  # the token expired: get a new one and ask once more
            if resp.status_code == 403 and "REQUEST_LIMIT_EXCEEDED" in json.dumps(_safe_json(resp)):
                raise ApiLimitNear("NAC's daily Salesforce API allowance is used up.")
            if resp.status_code >= 400:
                raise SalesforceError(f"Salesforce answered HTTP {resp.status_code}: {_error_code(resp)}")
            return resp.json()
        raise SalesforceError("Salesforce kept refusing Roundup's sign-in.")

    def _before_call(self) -> None:
        if self.usage:
            used, limit = self.usage
            share = used / limit if limit else 0
            if share >= self._stop_at:
                raise ApiLimitNear(f"NAC has used {share:.0%} of its daily Salesforce API allowance; "
                                   "Roundup waits until tomorrow.")
            if share >= self._slow_at:
                self._sleep(self._slow_seconds)

    def _read_limits(self, headers) -> None:
        info = next((v for k, v in headers.items() if k.lower() == "sforce-limit-info"), "")
        m = _LIMIT_RE.search(str(info))
        if m:
            self.usage = (int(m.group(1)), int(m.group(2)))


def _safe_json(resp) -> object:
    try:
        return resp.json()
    except Exception:  # noqa: BLE001 - an error page that isn't JSON
        return {}


def _error_code(resp) -> str:
    body = _safe_json(resp)
    if isinstance(body, list) and body and isinstance(body[0], dict):
        return str(body[0].get("errorCode", "error"))
    return "error"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class LiveReader(BaseReader):
    mode = "live"

    def __init__(self, mapping: Mapping, connections: dict[str, SalesforceHttp],
                 cache_dir: Path = C.SF_CACHE_DIR, now: Callable[[], datetime] | None = None):
        super().__init__(mapping)
        self.connections = connections
        self.cache_dir = Path(cache_dir)
        self._now = now or (lambda: datetime.now(timezone.utc))

    def _http(self, src: Source) -> SalesforceHttp:
        return self.connections.get(src.connection) or self.connections["main"]

    def query_all(self, http: SalesforceHttp, soql: str) -> list[dict]:
        body = http.get(f"/services/data/{http.api_version}/query", params={"q": soql})
        records = list(body.get("records", []))
        while not body.get("done", True) and body.get("nextRecordsUrl"):
            body = http.get(body["nextRecordsUrl"])
            records += body.get("records", [])
        return records

    # -- the last good copy -----------------------------------------------------
    def _cache_path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def _load_cache(self, key: str) -> dict:
        path = self._cache_path(key)
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_cache(self, key: str, cache: dict) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._cache_path(key).write_text(json.dumps(cache), encoding="utf-8")

    def _sync(self, name: str, start: date | None, end: date | None, resource_types=None) -> list[dict]:
        src = self.mapping.source(name)
        key = name + ("-" + "-".join(sorted(resource_types)) if resource_types else "")
        cache = self._load_cache(key)
        window = [start.isoformat() if start else "", end.isoformat() if end else ""]
        now = self._now()
        full_at = cache.get("full_at", "")
        fresh_full = bool(full_at) and (now - datetime.fromisoformat(full_at)) < timedelta(hours=C.SF_FULL_SYNC_HOURS)
        incremental = bool(cache.get("records")) and cache.get("window") == window and fresh_full
        try:
            soql = build_query(src, start, end, since=cache.get("modstamp") if incremental else None,
                               resource_types=resource_types)
            got = self.query_all(self._http(src), soql)
        except (SalesforceError, MappingNotReady, MappingError, OSError, ValueError, KeyError) as exc:
            kept = list(cache.get("records", {}).values())
            self._note(name, len(kept), cache.get("as_of", ""), ok=False,
                       message=f"Couldn't read {src.label}: {exc}. Showing the last good copy.")
            return kept
        records = dict(cache.get("records", {})) if incremental else {}
        for rec in got:
            records[str(rec.get("Id"))] = rec
        stamps = [str(r.get("SystemModstamp")) for r in records.values() if r.get("SystemModstamp")]
        cache = {"as_of": now.isoformat(timespec="seconds"), "window": window, "records": records,
                 "modstamp": max(stamps) if stamps else cache.get("modstamp", ""),
                 "full_at": full_at if incremental else now.isoformat(timespec="seconds")}
        self._save_cache(key, cache)
        self._note(name, len(records), cache["as_of"])
        return list(records.values())

    # -- the protocol -------------------------------------------------------------
    def offerings(self, start=None, end=None) -> list[dict]:
        return self._sync("offerings", start, end)

    def gomeddo_reservations(self, start=None, end=None, resource_types=None) -> list[dict]:
        return self._sync("gomeddo_reservations", start, end, tuple(resource_types) if resource_types else None)

    def gomeddo_resources(self, types=None) -> list[dict]:
        return self._sync("gomeddo_resources", None, None, tuple(types) if types else None)

    def group_estimates(self, start=None, end=None) -> list[dict]:
        return self._sync("group_estimates", start, end)

    def volunteer_occurrences(self, start=None, end=None) -> list[dict]:
        return self._sync("volunteer_occurrences", start, end)

    def volunteer_signup_counts(self, occurrence_ids) -> dict[str, int]:
        src = self.mapping.source("volunteer_signups")
        ids = [str(i) for i in occurrence_ids]
        counts: dict[str, int] = {}
        try:
            for i in range(0, len(ids), 200):
                for row in self.query_all(self._http(src), build_count_query(src, ids[i:i + 200])):
                    counts[str(row.get(src.count_by))] = int(row.get("n") or 0)
        except (SalesforceError, MappingNotReady, MappingError, ValueError) as exc:
            self._note("volunteer_signups", 0, "", ok=False, message=f"Couldn't read sign-up counts: {exc}")
            return {}
        self._note("volunteer_signups", len(counts), _now_iso())
        return counts

    def describe(self, object_name: str) -> dict:
        if object_name not in self.mapping.objects():
            raise MappingError(f"'{object_name}' isn't in Roundup's mapping, so Roundup doesn't read it.")
        src = next(s for s in self.mapping.sources.values() if s.object == object_name)
        http = self._http(src)
        return http.get(f"/services/data/{http.api_version}/sobjects/{object_name}/describe")
