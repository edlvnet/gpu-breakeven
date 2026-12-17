"""Assumption loading, with citation enforcement.

Every default the model reads lives in ``assumptions.toml`` and must carry::

    value  unit  source  url  date_checked  status

A default without a citation is a bug, not a shortcut: it is a number wearing
the costume of a fact.  :meth:`Assumptions.load` therefore refuses to return
anything from a file that has an uncited or malformed entry, and names the
offending key so the fix is obvious.

``url`` is either an absolute http(s) URL or ``local:FILE#anchor`` pointing at
a documented rationale elsewhere in this repository (used only for inputs that
have no published rate anywhere -- see METHODOLOGY.md).
"""

from __future__ import annotations

import datetime as dt
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PATH = REPO_ROOT / "assumptions.toml"

REQUIRED_FIELDS = ("value", "unit", "source", "url", "date_checked", "status")

#: ``verified``  -- fetched from the primary source by tools/refresh_sources.py
#: ``published`` -- a number we have already put our name on, in a live post
#: ``cited``     -- from a named third-party source, not independently re-fetched
#: ``assumed``   -- no published rate exists; a documented modelling choice
#: ``derived``   -- arithmetic or convention, not an observation
STATUSES = ("verified", "published", "cited", "assumed", "derived")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LOCAL_PREFIX = "local:"
_SCHEMA = 1


class AssumptionError(RuntimeError):
    """Raised when an assumption is uncited, malformed, or missing."""


@dataclass(frozen=True)
class Drift:
    """One dated reading of an input that has moved."""

    date: str
    value: float
    source: str
    url: str


@dataclass(frozen=True)
class Entry:
    """One cited default."""

    key: str
    value: Any
    unit: str
    source: str
    url: str
    date_checked: str
    status: str
    note: str | None = None
    derivation: str | None = None
    tolerance: float | None = None
    history: tuple[Drift, ...] = field(default_factory=tuple)

    # -- presentation helpers ------------------------------------------------
    @property
    def checked_on(self) -> dt.date:
        return dt.date.fromisoformat(self.date_checked)

    @property
    def is_external(self) -> bool:
        """True when the citation is a URL a reader can open."""
        return self.url.startswith(("http://", "https://"))

    @property
    def has_drift(self) -> bool:
        return len(self.history) > 1

    @property
    def latest(self) -> Drift | None:
        return self.history[-1] if self.history else None

    def moved_since_default(self, epsilon: float = 1e-9) -> bool:
        return bool(self.latest and abs(float(self.latest.value) - float(self.value)) > epsilon)


class Assumptions:
    """A validated set of cited defaults."""

    def __init__(self, entries: dict[str, Entry], meta: dict[str, Any], path: Path | None = None) -> None:
        self._entries = dict(entries)
        self.meta = dict(meta)
        self.path = Path(path) if path is not None else None

    # -- construction --------------------------------------------------------
    @classmethod
    def load(cls, path: str | Path | None = None) -> "Assumptions":
        path = Path(path) if path is not None else DEFAULT_PATH
        if not path.is_file():
            raise AssumptionError(f"no assumptions file at {path}")
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:  # pragma: no cover - covered via CLI test
            raise AssumptionError(f"{path} is not valid TOML: {exc}") from exc
        meta = data.pop("meta", {})
        entries = _collect(data, base=path.parent)
        _check_meta(meta, path, entries)
        return cls(entries, meta, path)

    @classmethod
    def from_dict(cls, entries: dict[str, Entry], meta: dict[str, Any] | None = None) -> "Assumptions":
        """Build in memory (tests use this to inject a broken default)."""
        return cls(entries, meta or {"schema": _SCHEMA}, None)

    # -- access --------------------------------------------------------------
    def __contains__(self, key: str) -> bool:
        return key in self._entries

    def __len__(self) -> int:
        return len(self._entries)

    def __iter__(self) -> Iterator[Entry]:
        return iter(self.entry(key) for key in sorted(self._entries))

    def keys(self) -> list[str]:
        return sorted(self._entries)

    def entry(self, key: str) -> Entry:
        try:
            return self._entries[key]
        except KeyError:
            raise AssumptionError(f"no assumption named {key!r}") from None

    def value(self, key: str) -> Any:
        return self.entry(key).value

    def get(self, key: str) -> Any:
        return self.value(key)

    def number(self, key: str) -> float:
        value = self.value(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise AssumptionError(f"assumption {key!r} is not a number: {value!r}")
        return float(value)

    def numbers(self, key: str) -> list[float]:
        value = self.value(key)
        if not isinstance(value, list) or not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) for v in value
        ):
            raise AssumptionError(f"assumption {key!r} is not a list of numbers: {value!r}")
        return [float(v) for v in value]

    def text(self, key: str) -> str:
        value = self.value(key)
        if not isinstance(value, str):
            raise AssumptionError(f"assumption {key!r} is not text: {value!r}")
        return value

    def with_value(self, key: str, value: Any) -> "Assumptions":
        """A copy with one default replaced (used by regression fault tests)."""
        entry = self.entry(key)
        replaced = Entry(
            key=entry.key,
            value=value,
            unit=entry.unit,
            source=entry.source,
            url=entry.url,
            date_checked=entry.date_checked,
            status=entry.status,
            note=entry.note,
            derivation=entry.derivation,
            tolerance=entry.tolerance,
            history=entry.history,
        )
        entries = dict(self._entries)
        entries[key] = replaced
        return Assumptions(entries, self.meta, self.path)

    # -- reporting -----------------------------------------------------------
    def drifted(self) -> list[Entry]:
        return [e for e in self if e.has_drift]

    def by_status(self) -> dict[str, list[Entry]]:
        out: dict[str, list[Entry]] = {status: [] for status in STATUSES}
        for entry in self:
            out[entry.status].append(entry)
        return out


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------
def _collect(node: dict[str, Any], base: Path, prefix: str = "") -> dict[str, Entry]:
    """Walk the TOML tree, turning every leaf table into a validated Entry.

    A leaf table without a ``value`` key is an uncited default, and that is an
    error rather than a silent skip -- otherwise a number could slip in as a
    bare scalar and never be asked for its source.
    """
    entries: dict[str, Entry] = {}
    for key, value in node.items():
        dotted = f"{prefix}{key}"
        if isinstance(value, dict):
            if "value" in value:
                entries[dotted] = _make_entry(dotted, value, base)
            else:
                if not value:
                    raise AssumptionError(f"{dotted}: empty table -- add a cited entry or remove it")
                entries.update(_collect(value, base, prefix=f"{dotted}."))
        else:
            raise AssumptionError(
                f"{dotted}: bare value {value!r} has no source, url, date_checked or status. "
                "Wrap it in a table with those fields."
            )
    return entries


def _make_entry(key: str, raw: dict[str, Any], base: Path) -> Entry:
    missing = [name for name in REQUIRED_FIELDS if name not in raw]
    if missing:
        raise AssumptionError(
            f"{key}: missing {', '.join(missing)}. Every default needs source, url and "
            "the date it was checked."
        )

    for name in ("unit", "source", "url", "date_checked", "status"):
        if not isinstance(raw[name], str) or not raw[name].strip():
            raise AssumptionError(f"{key}.{name}: must be a non-empty string, got {raw[name]!r}")

    status = raw["status"].strip()
    if status not in STATUSES:
        raise AssumptionError(f"{key}.status: {status!r} is not one of {', '.join(STATUSES)}")

    checked = raw["date_checked"].strip()
    if not _DATE_RE.match(checked):
        raise AssumptionError(f"{key}.date_checked: {checked!r} is not an ISO date (YYYY-MM-DD)")
    try:
        dt.date.fromisoformat(checked)
    except ValueError as exc:
        raise AssumptionError(f"{key}.date_checked: {checked!r} is not a real date ({exc})") from exc

    url = raw["url"].strip()
    _check_url(key, url, base)

    value = raw["value"]
    _check_value(key, value)

    note = raw.get("note")
    if status == "assumed" and not (isinstance(note, str) and note.strip()):
        raise AssumptionError(
            f"{key}: status 'assumed' needs a note explaining why no published rate exists"
        )

    derivation = raw.get("derivation")
    if derivation is not None and not isinstance(derivation, str):
        raise AssumptionError(f"{key}.derivation: must be a string")

    tolerance = raw.get("tolerance")
    if tolerance is not None:
        if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or tolerance <= 0:
            raise AssumptionError(f"{key}.tolerance: must be a positive number, got {tolerance!r}")

    history = raw.get("history", [])
    if not isinstance(history, list):
        raise AssumptionError(f"{key}.history: must be an array of tables")
    drift = tuple(_make_drift(key, i, item, base) for i, item in enumerate(history))

    return Entry(
        key=key,
        value=value,
        unit=raw["unit"].strip(),
        source=raw["source"].strip(),
        url=url,
        date_checked=checked,
        status=status,
        note=note.strip() if isinstance(note, str) else None,
        derivation=derivation,
        tolerance=float(tolerance) if tolerance is not None else None,
        history=drift,
    )


def _make_drift(key: str, index: int, raw: Any, base: Path) -> Drift:
    if not isinstance(raw, dict):
        raise AssumptionError(f"{key}.history[{index}]: must be a table")
    for name in ("date", "value", "source", "url"):
        if name not in raw:
            raise AssumptionError(f"{key}.history[{index}]: missing {name}")
    date = str(raw["date"])
    if not re.match(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?Z?)?$", date):
        raise AssumptionError(f"{key}.history[{index}].date: {date!r} is not ISO-8601")
    value = raw["value"]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AssumptionError(f"{key}.history[{index}].value: must be a number")
    url = str(raw["url"]).strip()
    _check_url(key, url, base)
    source = str(raw["source"]).strip()
    if not source:
        raise AssumptionError(f"{key}.history[{index}].source: must not be empty")
    return Drift(date=date, value=float(value), source=source, url=url)


def _check_url(key: str, url: str, base: Path) -> None:
    if url.startswith(("http://", "https://")):
        return
    if url.startswith(_LOCAL_PREFIX):
        target = url[len(_LOCAL_PREFIX):]
        file_part, _, anchor = target.partition("#")
        path = (base / file_part).resolve()
        if not path.is_file():
            raise AssumptionError(f"{key}.url: {url!r} points at a missing file ({path})")
        if anchor and not _anchor_present(path.read_text(encoding="utf-8"), anchor):
            raise AssumptionError(
                f"{key}.url: {url!r} -- no heading or anchor {anchor!r} in {file_part}"
            )
        return
    raise AssumptionError(f"{key}.url: {url!r} is neither http(s) nor local:FILE#anchor")


def _anchor_present(text: str, anchor: str) -> bool:
    if f"{{#{anchor}}}" in text or f'id="{anchor}"' in text or f"id='{anchor}'" in text:
        return True
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            slug = re.sub(r"[^a-z0-9]+", "-", line.lstrip("# ").strip().lower()).strip("-")
            if slug == anchor:
                return True
    return False


def _check_value(key: str, value: Any) -> None:
    if isinstance(value, bool):
        raise AssumptionError(f"{key}.value: booleans are not quantities; use 1/0 with a unit")
    if isinstance(value, (int, float)):
        return
    if isinstance(value, str):
        if not value.strip():
            raise AssumptionError(f"{key}.value: empty string")
        return
    if isinstance(value, list):
        if not value:
            raise AssumptionError(f"{key}.value: empty list")
        for item in value:
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise AssumptionError(f"{key}.value: lists must hold numbers, got {item!r}")
        return
    raise AssumptionError(f"{key}.value: unsupported type {type(value).__name__}")


def _check_meta(meta: dict[str, Any], path: Path, entries: dict[str, Entry]) -> None:
    schema = meta.get("schema")
    if schema is None:
        raise AssumptionError(f"{path}: [meta] needs a schema number")
    if schema != _SCHEMA:
        raise AssumptionError(f"{path}: unsupported schema {schema!r} (this loader speaks {_SCHEMA})")
    if not entries:
        raise AssumptionError(f"{path}: no cited assumptions found")
