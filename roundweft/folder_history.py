"""Evidence from the current, filtered Basic inventory. Never infer a revision.

Only parse bytes already selected for baseline storage. A path in a manifest
is a lookup key, never a request to open another file.
"""
from collections import Counter, defaultdict
import csv
from datetime import date, datetime, timezone
from io import StringIO
import json
import re


_DATE = re.compile(r"(?<!\d)((?:19|20)\d{2})([-_.]?)(\d{2})\2(\d{2})(?!\d)")
_HASH = re.compile(r"[0-9a-fA-F]{64}")
_MANIFEST = re.compile(r"(?:^|[-_.])(?:manifest|snapshots?|checksums?|freezes?)(?:[-_.]|$)")
_LOG = re.compile(r"(?:^|[-_. ])(?:log|ledger|audit|review|checks|verification|activity|experiments?|runs?)(?:[-_. ]|$)|台账|日志|核对|记录")
_HEADERS = {"核对日期", "审核日期", "记录日期", "检查日期", "实验日期", "checked_at",
            "verified_at", "reviewed_at", "recorded_at", "review_date", "check_date",
            "run_date", "verification_date", "experiment_date"}
_MAX_SOURCE = 2 * 1024 * 1024
_MAX_TOTAL = 8 * 1024 * 1024


def _dated_path(path):
    """First unambiguous named date owns the path. Never double-count children."""
    parts = path.split("/")
    for i, part in enumerate(parts):
        days = set()
        for year, _, month, day in _DATE.findall(part):
            try:
                days.add(date(int(year), int(month), int(day)).isoformat())
            except ValueError:
                continue
        if len(days) > 1:
            break
        if days:
            return days.pop(), "/".join(parts[:i+1]), "file" if i == len(parts)-1 else "folder"
    return "", "", "undated"


def _relative(source, key):
    if not key or key.startswith(("/", "\\")) or ":" in key or "\x00" in key:
        return None
    parts = source.split("/")[:-1]
    for part in key.replace("\\", "/").split("/"):
        if part == "..":
            if not parts:
                return None
            parts.pop()
        elif part not in ("", "."):
            parts.append(part)
    return "/".join(parts)


def _strict_dict(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _manifest(source, text, index):
    records = json.loads(text, object_pairs_hook=_strict_dict)
    if isinstance(records, dict):
        records = records.get("snapshots", [records])
    if not isinstance(records, list) or len(records) > 2000:
        return None
    series = []
    skipped = 0
    for item in records:
        if not isinstance(item, dict) or not isinstance(item.get("sha256"), dict):
            skipped += 1
            continue
        try:
            instant = datetime.fromisoformat(item.get("utc") or item.get("timestamp"))
            if instant.tzinfo is None and not item.get("utc"):
                raise ValueError
            instant = instant.replace(tzinfo=instant.tzinfo or timezone.utc).astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError):
            skipped += 1
            continue
        row = {}
        for key, value in item["sha256"].items():
            path = _relative(source, key)
            if path not in index or not isinstance(value, str) or not _HASH.fullmatch(value):
                skipped += 1
                continue
            if path in row:
                raise ValueError("ambiguous manifest path")
            row[path] = value.lower()
        if row:
            series.append((instant, row))
    if not series:
        return None
    series.sort(key=lambda x: x[0])
    versions = defaultdict(set)
    for _, row in series:
        for path, digest in row.items():
            versions[path].add(digest)
    last_time, last = series[-1]
    ambiguous = any(t == last_time and row != last for t, row in series[:-1])
    matches = Counter("unknown" if not index[k] else "match" if index[k] == v else "different"
                      for k, v in last.items())
    # Compare the intersection only. A different manifest scope is not a deletion.
    transitions = []
    for (start, before), (end, after) in zip(series, series[1:]):
        shared = before.keys() & after.keys()
        transitions.append({
            "from": start.isoformat(), "to": end.isoformat(),
            "shared": len(shared),
            "different": sorted(p for p in shared if before[p] != after[p]),
        })
    return {
        "source": source, "records": len(series), "skipped": skipped,
        "first": series[0][0].isoformat(), "last": last_time.isoformat(),
        "states": len({tuple(sorted(row.items())) for _, row in series}),
        "versions": {k: len(v) for k, v in sorted(versions.items())},
        "latest": None if ambiguous else dict(matches),
        "transitions": transitions,
    }


def _ledger(source, text):
    reader = csv.reader(StringIO(text), delimiter="," if source.lower().endswith(".csv") else "\t",
                        strict=True)
    headers = [h.strip().lower().replace(" ", "_") for h in next(reader, [])]
    positions = [i for i, key in enumerate(headers) if key in _HEADERS]
    if len(positions) != 1:
        return None
    days = Counter()
    skipped = 0
    for row in reader:
        if len(row) != len(headers):
            skipped += 1
            continue
        try:
            day = datetime.fromisoformat(row[positions[0]].strip()).date().isoformat()
        except ValueError:
            skipped += 1
            continue
        days[day] += 1
    if days:
        return {"source": source, "days": dict(sorted(days.items())), "skipped": skipped}


def build_folder_history(prepared):
    snapshot = prepared["snapshot"]
    index = {f["path"]: f["sha256"] for f in snapshot["files"]}
    groups = defaultdict(list)
    modified = defaultdict(list)
    manifests, ledgers = [], []
    omitted = 0
    budget = _MAX_TOTAL
    for entry in snapshot["files"]:
        path = entry["path"]
        groups[_dated_path(path)].append(path)
        timestamp = prepared.get("modification_times", {}).get(path)
        if timestamp is not None:
            try:
                modified[datetime.fromtimestamp(timestamp, timezone.utc).date().isoformat()].append(path)
            except (ValueError, OSError, OverflowError):
                pass
        name = path.rsplit("/", 1)[-1].lower()
        if name.endswith(".json") and _MANIFEST.search(name):
            target = manifests
        elif name.endswith((".csv", ".tsv", ".tab")) and _LOG.search(name):
            target = ledgers
        else:
            continue
        raw = prepared["objects"].get(entry.get("content_object"))
        if not raw or len(raw) > min(budget, _MAX_SOURCE):
            omitted += 1
            continue
        budget -= len(raw)
        try:
            text = raw.decode("utf-8-sig")
            record = _manifest(path, text, index) if target is manifests else _ledger(path, text)
        except (ValueError, csv.Error, RecursionError, OverflowError):
            record = None
        if record:
            target.append(record)
        else:
            omitted += 1
    counts = snapshot["counts"]
    return {
        "version": 1,
        "files": len(index), "hashed": counts["hashed_files"],
        "outside_cap": counts["visible_files_considered"] - len(index),
        "dated_files": sum(len(v) for (day, _, _), v in groups.items() if day),
        "groups": [{"day": day, "source": source, "kind": kind, "files": paths}
                   for (day, source, kind), paths in sorted(groups.items(), reverse=True)],
        "manifests": manifests, "ledgers": ledgers, "unread_sources": omitted,
        "modified_utc": dict(sorted(modified.items())),
    }
