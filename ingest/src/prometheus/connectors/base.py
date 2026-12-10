"""Connector framework: interface, resilient HTTP, landing zone, ingest loop.

Follows Chapter 5 of the build guide: `plan` is pure, `fetch` does I/O, `rows`/`parse`
are pure. Two deliberate deviations from the guide's sketch, both small:

* Retries are a ~20-line loop instead of `tenacity`, so the retry logic is testable with
  an injected clock and no extra dependency. Behaviour is the same (exponential backoff,
  jitter, Retry-After, retry on 429/5xx/transport errors only).
* Parsing is split in two: `rows()` returns plain Python dicts (testable with only the
  standard library), `parse()` wraps them in a Polars DataFrame.

Secrets (API keys, app names) never enter `RawBatch.params` and are scrubbed from error
messages, because `params` is what you persist into `raw_ingest.requested_params`.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import random
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterator, Optional

UTC = timezone.utc

DEFAULT_USER_AGENT = "prometheus-ingest (set PROMETHEUS_USER_AGENT=\"(yourdomain, you@example.org)\")"


# ---------------------------------------------------------------- errors
class ConnectorError(Exception):
    """Base class: everything a connector can raise on purpose."""


class ConfigError(ConnectorError):
    """Missing key, app name or contact string."""


class Retryable(ConnectorError):
    """Transient failure (429, 5xx, timeout) that exhausted its retry budget."""


class FatalHTTP(ConnectorError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class ParseError(ConnectorError):
    """Payload does not look like what the connector was written for (schema drift,
    truncated file, error page served with HTTP 200). Always fail loudly."""


# ---------------------------------------------------------------- value objects
@dataclass(frozen=True)
class Window:
    start: datetime  # inclusive, UTC
    end: datetime    # exclusive, UTC

    def __post_init__(self):
        if self.start.tzinfo is None or self.end.tzinfo is None:
            raise ValueError("Window bounds must be timezone-aware (UTC)")
        if not self.start < self.end:
            raise ValueError("Window start must be before end")

    @classmethod
    def from_dates(cls, start: str, end: str) -> "Window":
        f = lambda s: datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=UTC)
        return cls(f(start), f(end))

    def chunks(self, step: timedelta) -> list["Window"]:
        out, cur = [], self.start
        while cur < self.end:
            nxt = min(cur + step, self.end)
            out.append(Window(cur, nxt))
            cur = nxt
        return out

    @property
    def last_day(self) -> datetime:
        """Last calendar day touched by the half-open window."""
        return self.end - timedelta(microseconds=1)


@dataclass(frozen=True)
class RawBatch:
    source: str
    params: dict
    fetched_at: datetime
    status: int
    content: bytes
    content_type: str
    meta: dict = field(default_factory=dict)


# ---------------------------------------------------------------- canonical row shapes
EVENT_COLUMNS = (
    "source", "source_event_id", "hazard", "event_type_raw",
    "ts_event", "ts_end", "ts_known", "ts_updated",
    "lat", "lon", "depth_km", "magnitude", "magnitude_unit",
    "alert_level", "iso3", "place", "attrs",
)
OBS_COLUMNS = (
    "source", "series", "location", "lat_req", "lon_req", "lat_grid", "lon_grid",
    "elevation_m", "ts_utc", "value", "unit",
)


def event_row(**kw: Any) -> dict:
    """Build one event row. Unknown keys raise; `attrs` is stored as a JSON string so the
    DataFrame schema stays flat and stable (the full dict lives in raw files anyway)."""
    bad = set(kw) - set(EVENT_COLUMNS)
    if bad:
        raise TypeError(f"unknown event columns: {sorted(bad)}")
    row = {c: kw.get(c) for c in EVENT_COLUMNS}
    row["attrs"] = json.dumps(kw.get("attrs") or {}, sort_keys=True, default=str)
    return row


def obs_row(**kw: Any) -> dict:
    bad = set(kw) - set(OBS_COLUMNS)
    if bad:
        raise TypeError(f"unknown observation columns: {sorted(bad)}")
    return {c: kw.get(c) for c in OBS_COLUMNS}


# ---------------------------------------------------------------- time helpers
def parse_iso(s: Optional[str]) -> Optional[datetime]:
    """ISO-8601 -> aware UTC datetime. Naive strings are *assumed UTC* (document per source)."""
    if not s:
        return None
    s = s.strip()
    if s.endswith(("z", "Z")):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def from_ms(ms: Optional[float]) -> Optional[datetime]:
    return None if ms is None else datetime.fromtimestamp(ms / 1000, tz=UTC)


def iso_z(dt: datetime, fmt: str = "%Y-%m-%dT%H:%M:%S") -> str:
    return dt.astimezone(UTC).strftime(fmt)


def to_float(x: Any) -> Optional[float]:
    try:
        return None if x in (None, "") else float(x)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- HTTP
class Http:
    """Thin wrapper over an httpx-like client: retries, backoff, jitter, Retry-After,
    per-source minimum interval, secret scrubbing. `client` is injectable for tests."""

    def __init__(self, client: Any = None, *, user_agent: Optional[str] = None,
                 min_interval: float = 0.0, max_attempts: int = 6,
                 base_delay: float = 1.0, max_delay: float = 60.0, timeout: float = 30.0,
                 secrets: tuple[str, ...] = (),
                 sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic,
                 rand: Callable[[], float] = random.random):
        self._client = client
        self._transient: tuple[type[BaseException], ...] = (OSError,)
        self.user_agent = user_agent or os.environ.get("PROMETHEUS_USER_AGENT") or DEFAULT_USER_AGENT
        self.min_interval, self.max_attempts = min_interval, max_attempts
        self.base_delay, self.max_delay, self.timeout = base_delay, max_delay, timeout
        self.secrets = tuple(s for s in secrets if s)
        self._sleep, self._clock, self._rand = sleep, clock, rand
        self._last = 0.0
        self.calls = 0

    def add_secret(self, s: Optional[str]) -> None:
        if s:
            self.secrets += (s,)

    def _ensure_client(self) -> Any:
        if self._client is None:
            import httpx  # lazy: tests and parsing never need it
            self._client = httpx.Client(follow_redirects=True)
            self._transient = (OSError, httpx.TransportError)
        return self._client

    def scrub(self, text: str) -> str:
        for s in self.secrets:
            text = text.replace(s, "***")
        return text

    def _throttle(self) -> None:
        if self.min_interval:
            wait = self.min_interval - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)
        self._last = self._clock()

    def _delay(self, attempt: int, retry_after: Optional[str]) -> float:
        if retry_after:
            try:
                return min(float(retry_after), self.max_delay)
            except ValueError:
                pass
        cap = min(self.max_delay, self.base_delay * 2 ** (attempt - 1))
        return cap * (0.5 + 0.5 * self._rand())          # jitter in [cap/2, cap]

    def request(self, method: str, url: str, *, params: Optional[dict] = None,
                json_body: Optional[dict] = None, headers: Optional[dict] = None,
                allow_status: tuple[int, ...] = ()) -> Any:
        client = self._ensure_client()
        hdrs = {"User-Agent": self.user_agent, **(headers or {})}
        for attempt in range(1, self.max_attempts + 1):
            self._throttle()
            self.calls += 1
            try:
                kwargs = dict(params=params, headers=hdrs, timeout=self.timeout)
                if json_body is not None:
                    kwargs["json"] = json_body
                r = client.request(method, url, **kwargs)
            except self._transient as e:
                err, retry_after = f"{type(e).__name__}: {self.scrub(str(e))}", None
            else:
                code = r.status_code
                if code < 400 or code in allow_status:
                    return r
                body = self.scrub(bytes(r.content[:200]).decode("utf-8", "replace"))
                if code == 429 or code >= 500:
                    err, retry_after = f"HTTP {code}", r.headers.get("Retry-After")
                else:
                    raise FatalHTTP(code, f"HTTP {code} from {self.scrub(url)}: {body}")
            if attempt == self.max_attempts:
                raise Retryable(f"gave up after {attempt} attempts ({err}) for {self.scrub(url)}")
            self._sleep(self._delay(attempt, retry_after))
        raise AssertionError("unreachable")

    def get(self, url: str, **kw: Any) -> Any:
        return self.request("GET", url, **kw)


def clean_params(params: dict) -> dict:
    """Keys starting with '_' are provenance-only (never sent to the API)."""
    return {k: v for k, v in params.items() if not k.startswith("_")}


# ---------------------------------------------------------------- connector interface
class Connector(ABC):
    source: str = ""
    kind: str = "events"                      # events | observations | gdelt
    skip_statuses: tuple[int, ...] = ()       # statuses meaning "skip and log" (e.g. GDELT 404)
    min_interval: float = 0.0

    def __init__(self, http: Optional[Http] = None):
        self.http = http or Http(min_interval=self.min_interval)

    @abstractmethod
    def plan(self, window: Window) -> list[dict]:
        """Pure. Split a window into parameter sets that respect API limits."""

    @abstractmethod
    def fetch(self, params: dict) -> RawBatch:
        """I/O. Perform exactly one request and return the untouched bytes."""

    @abstractmethod
    def rows(self, batch: RawBatch) -> list[dict]:
        """Pure. Bytes in, list of plain dicts out. No network, no database."""

    def next_params(self, params: dict, batch: RawBatch) -> Optional[dict]:
        """Pure. Return the follow-up request for paginated sources, else None."""
        return None

    # -- helpers
    def _batch(self, params: dict, resp: Any, meta: Optional[dict] = None) -> RawBatch:
        return RawBatch(self.source, dict(params), datetime.now(UTC), resp.status_code,
                        bytes(resp.content), resp.headers.get("content-type", ""), meta or {})

    def parse(self, batch: RawBatch):
        """Polars DataFrame view of `rows()` (guide-compatible)."""
        import polars as pl
        rows = self.rows(batch)
        if rows:
            return pl.DataFrame(rows, infer_schema_length=None)
        return pl.DataFrame()

    @staticmethod
    def json_doc(batch: RawBatch) -> Any:
        try:
            return json.loads(batch.content)
        except (ValueError, UnicodeDecodeError) as e:
            head = batch.content[:80].decode("utf-8", "replace")
            raise ParseError(f"{batch.source}: not JSON ({e}); starts with {head!r}") from e


# ---------------------------------------------------------------- landing zone
def land(batch: RawBatch, data_dir: str) -> tuple[str, str]:
    """Content-addressed, atomic write: data/raw/<source>/<YYYY-MM-DD>/<sha256>."""
    sha = hashlib.sha256(batch.content).hexdigest()
    day = batch.fetched_at.strftime("%Y-%m-%d")
    path = pathlib.Path(data_dir) / "raw" / batch.source / day / sha
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        tmp = path.with_name(sha + ".tmp")
        tmp.write_bytes(batch.content)
        tmp.replace(path)                      # atomic on the same filesystem
    return str(path), sha


def ledger_recorder(data_dir: str) -> Callable[[RawBatch, str, str], int]:
    """Default `record_raw`: append-only JSONL ledger with the same columns as the
    `raw_ingest` table. Swap for your Postgres INSERT ... RETURNING id when ready."""
    path = pathlib.Path(data_dir) / "raw" / "_ledger.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)

    def record(batch: RawBatch, uri: str, sha: str) -> int:
        n = sum(1 for _ in path.open("rb")) + 1 if path.exists() else 1
        entry = dict(id=n, source_id=batch.source, requested_params=batch.params,
                     fetched_at=batch.fetched_at.isoformat(), http_status=batch.status,
                     payload_sha256=sha, storage_uri=uri, byte_size=len(batch.content))
        with path.open("a") as fh:
            fh.write(json.dumps(entry, sort_keys=True, default=str) + "\n")
        return n

    return record


# ---------------------------------------------------------------- ingest loop
@dataclass
class IngestResult:
    params: dict
    status: Optional[int] = None
    uri: Optional[str] = None
    sha: Optional[str] = None
    raw_id: Any = None
    rows: Optional[list] = None
    error: Optional[str] = None      # fetch failed, or landed-but-unparseable
    skipped: bool = False            # e.g. GDELT 404 for one 15-minute file


def ingest(connector: Connector, window: Window, data_dir: str,
           record_raw: Optional[Callable[[RawBatch, str, str], Any]] = None,
           *, max_requests: Optional[int] = None, parse: bool = True) -> Iterator[IngestResult]:
    """plan -> fetch -> land -> record -> parse, following pagination.

    Failures are *recorded, not raised*: one bad request never kills the run (Chapter 5.8).
    Bytes are landed before parsing, so a parser bug can be fixed and replayed offline.
    """
    n = 0
    for first in connector.plan(window):
        params: Optional[dict] = first
        while params is not None:
            if max_requests is not None and n >= max_requests:
                return
            n += 1
            try:
                batch = connector.fetch(params)
            except ConnectorError as e:
                yield IngestResult(params, error=f"{type(e).__name__}: {e}")
                break
            if batch.status in connector.skip_statuses:
                yield IngestResult(params, status=batch.status, skipped=True)
                break
            uri, sha = land(batch, data_dir)
            raw_id = record_raw(batch, uri, sha) if record_raw else None
            try:
                rows = connector.rows(batch) if parse else None
                nxt = connector.next_params(params, batch)
            except ConnectorError as e:
                yield IngestResult(params, batch.status, uri, sha, raw_id,
                                   error=f"{type(e).__name__}: {e}")
                break
            yield IngestResult(params, batch.status, uri, sha, raw_id, rows)
            params = nxt
