"""Read-only, commit-pinned component metadata through the existing Knowledge Fabric.

This adapter indexes reviewed intake descriptions, not the underlying source
contents, credentials, screenshots, database rows or executable code. It never
opens paths named in a manifest or makes network requests. The Git object ID
is source provenance; the content hash identifies the curated record itself.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from knowledge_fabric.source_adapter import (
    ACCESS_EXPORT,
    CAP_GET_METADATA,
    CAP_LIST_CONVERSATIONS,
    CAP_READ_MESSAGES,
    CAP_SEARCH,
    KnowledgeSourceAdapter,
    SOURCE_TYPE_DOCUMENT,
    STATE_PARTIAL,
    SourceMetadata,
)

SCHEMA = "aetherius-component-intake/v1"
_MAX_BYTES = 1_000_000
_MAX_COMPONENTS = 500
_MAX_QUERY = 500
_MAX_LIMIT = 100
_DISPOSITIONS = {
    "adapt_existing", "reference_and_adapt", "security_rework",
    "functional_reference_only", "reference_only",
}
_REPO = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}\Z")
_KEY = re.compile(r"[a-z0-9][a-z0-9-]{0,79}\Z")
_PATH = re.compile(r"[A-Za-z0-9_./ -]{1,240}\Z")


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _keys(obj: Any, names: set[str]) -> None:
    if not isinstance(obj, dict) or set(obj) != names:
        raise ValueError("invalid intake fields")


def _str(value: Any, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError("invalid intake text")
    return value


def _path(value: Any) -> str:
    value = _str(value, 240)
    if not _PATH.fullmatch(value) or any(p in ("", ".", "..") for p in value.split("/")):
        raise ValueError("invalid relative intake path")
    return value


def _git_id(value: Any, length: int) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{%d}" % length, value):
        raise ValueError("invalid Git object identity")
    return value


def _count(value: Any) -> int:
    if type(value) is not int or not 0 <= value <= 10**15:
        raise ValueError("invalid inventory count")
    return value


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("duplicate JSON key")
        result[k] = v
    return result


class ComponentIntakeAdapter(KnowledgeSourceAdapter):
    """Explicit opt-in adapter for reviewed, non-executable intake records."""

    adapter_id = "component_intake"
    platform = "local"
    source_type = SOURCE_TYPE_DOCUMENT
    access_method = ACCESS_EXPORT
    state = STATE_PARTIAL
    supported_capabilities = (CAP_LIST_CONVERSATIONS, CAP_GET_METADATA, CAP_READ_MESSAGES, CAP_SEARCH)
    privacy_class = "PROJECT"
    authorisation_required = True

    def __init__(self, manifest_path: str | Path, *, owner_authorised: bool = False):
        if owner_authorised is not True:
            raise PermissionError("component intake requires explicit authorisation")
        with Path(manifest_path).open("rb") as stream:
            raw = stream.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise ValueError("intake exceeds size limit")
        manifest = json.loads(raw, object_pairs_hook=_no_duplicate_keys)
        _keys(manifest, {"schema", "source", "inventory", "destination_revisions", "components"})
        if manifest["schema"] != SCHEMA:
            raise ValueError("unsupported intake schema")
        source = manifest["source"]
        _keys(source, {"repository", "revision", "tree", "git_object_format"})
        repo = _str(source["repository"], 201)
        if not _REPO.fullmatch(repo) or any(p in (".", "..") for p in repo.split("/")):
            raise ValueError("invalid repository")
        git_format = source["git_object_format"]
        if git_format not in ("sha1", "sha256"):
            raise ValueError("invalid Git object format")
        oid_length = 40 if git_format == "sha1" else 64
        revision = _git_id(source["revision"], oid_length)
        _git_id(source["tree"], oid_length)
        inventory = manifest["inventory"]
        _keys(inventory, {"files", "directories", "bytes", "unique_blobs", "repeated_file_entries", "repeated_bytes"})
        for value in inventory.values():
            _count(value)
        if (inventory["unique_blobs"] + inventory["repeated_file_entries"] != inventory["files"]
                or inventory["repeated_bytes"] > inventory["bytes"]):
            raise ValueError("inconsistent inventory")
        dests = manifest["destination_revisions"]
        if not isinstance(dests, dict) or not 1 <= len(dests) <= 50:
            raise ValueError("invalid destination revisions")
        for name, oid in dests.items():
            _str(name, 100)
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or name in (".", "..") or not isinstance(oid, str) or len(oid) not in (40, 64):
                raise ValueError("invalid destination identity")
            _git_id(oid, len(oid))
        components = manifest["components"]
        if not isinstance(components, list) or not 1 <= len(components) <= _MAX_COMPONENTS:
            raise ValueError("invalid component count")
        self._records: dict[str, str] = {}
        for item in components:
            _keys(item, {"key", "project", "title", "summary", "source_files", "destination_paths", "disposition"})
            key = _str(item["key"], 80)
            if not _KEY.fullmatch(key):
                raise ValueError("invalid component key")
            project = _str(item["project"], 100)
            if project not in dests:
                raise ValueError("unregistered destination")
            _str(item["title"], 150)
            _str(item["summary"], 1200)
            if not isinstance(item["disposition"], str) or item["disposition"] not in _DISPOSITIONS:
                raise ValueError("invalid disposition")
            files = item["source_files"]
            paths = item["destination_paths"]
            if not isinstance(files, list) or not 1 <= len(files) <= 50 or not isinstance(paths, list) or not 1 <= len(paths) <= 50:
                raise ValueError("invalid source or destination paths")
            seen = set()
            for f in files:
                _keys(f, {"path", "git_blob", "bytes"})
                path = _path(f["path"])
                if path in seen:
                    raise ValueError("duplicate source path")
                seen.add(path)
                _git_id(f["git_blob"], oid_length)
                _count(f["bytes"])
            if len(set(_path(p) for p in paths)) != len(paths):
                raise ValueError("duplicate destination path")
            sid = "SRC-COMPONENT-" + _hash(repo.lower() + ":" + key)
            if sid in self._records:
                raise ValueError("duplicate component")
            record = {
                "source": source, "destination_revision": dests[project],
                "component": item, "evidence_class": "static_review",
                "runtime_verified": False, "independent_verified": False,
            }
            self._records[sid] = _canonical(record)

    def _metadata(self, sid: str) -> SourceMetadata:
        data = json.loads(self._records[sid])
        item, source = data["component"], data["source"]
        return SourceMetadata(
            source_id=sid, source_type=SOURCE_TYPE_DOCUMENT, platform=self.platform,
            remote_id=f'{source["repository"]}@{source["revision"]}#{item["key"]}',
            remote_url=f'https://github.com/{source["repository"]}/tree/{source["revision"]}',
            title=item["title"], access_method=ACCESS_EXPORT, authorisation="owner-authorised",
            privacy_class=self.privacy_class, projects=[item["project"]],
            content_hash=self.hash_source(sid), state=STATE_PARTIAL,
            evidence="STATIC_SOURCE_REVIEW", adapter_id=self.adapter_id,
            capabilities=list(self.supported_capabilities), metadata=data,
        )

    @staticmethod
    def _limit(limit: int) -> int:
        if type(limit) is not int or not 1 <= limit <= _MAX_LIMIT:
            raise ValueError("invalid search or listing limit")
        return limit

    def _project_ids(self, project: str | None) -> list[str]:
        return sorted(sid for sid, record in self._records.items()
                      if project is None or json.loads(record)["component"]["project"] == project)

    def list_sources(self, project: str | None = None, limit: int = 100) -> list[SourceMetadata]:
        return [self._metadata(sid) for sid in self._project_ids(project)[:self._limit(limit)]]

    def get_metadata(self, source_id: str) -> SourceMetadata | None:
        return self._metadata(source_id) if source_id in self._records else None

    def read_content(self, source_id: str) -> str:
        """Return only the curated canonical JSON record, never source bytes."""
        return self._records[source_id]

    def hash_source(self, source_id: str) -> str:
        return _hash(self.read_content(source_id))

    def search(self, query: str, project: str | None = None, limit: int = 20) -> list[SourceMetadata]:
        limit = self._limit(limit)
        if not isinstance(query, str) or len(query) > _MAX_QUERY:
            raise ValueError("invalid search query")
        ids = self._project_ids(project)
        if not query.strip():
            return [self._metadata(sid) for sid in ids[:limit]]
        terms = list(dict.fromkeys(re.findall(r"[^\W_]+", query.casefold())))[:32]
        if not terms:
            return []
        rows = []
        for sid in ids:
            item = json.loads(self._records[sid])["component"]
            body = " ".join([item["summary"], item["key"], item["disposition"],
                             *[f["path"] for f in item["source_files"]],
                             *item["destination_paths"]])
            rows.append((sid, item["title"], body))
        # Quote literal tokens: no caller-supplied FTS operators or SQL syntax.
        expression = " OR ".join('"' + token + '"' for token in terms)
        with closing(sqlite3.connect(":memory:")) as con:
            try:
                con.execute("CREATE VIRTUAL TABLE intake USING fts5(sid UNINDEXED, title, body)")
            except sqlite3.OperationalError as exc:
                if "no such module" not in str(exc).lower():
                    raise
                return self._fallback(rows, terms, limit)
            con.executemany("INSERT INTO intake VALUES (?, ?, ?)", rows)
            matched = con.execute(
                "SELECT sid FROM intake WHERE intake MATCH ? ORDER BY bm25(intake, 0, 3, 1), sid LIMIT ?",
                (expression, limit),
            ).fetchall()
        return [self._metadata(row[0]) for row in matched]

    def _fallback(self, rows, terms, limit):
        ranked = []
        for sid, title, body in rows:
            title_terms = re.findall(r"[^\W_]+", title.casefold())
            body_terms = re.findall(r"[^\W_]+", body.casefold())
            score = sum(3 * title_terms.count(t) + body_terms.count(t) for t in terms)
            if score:
                ranked.append((-score, sid))
        return [self._metadata(sid) for _, sid in sorted(ranked)[:limit]]
