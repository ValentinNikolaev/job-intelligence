"""Route legacy path-shaped operations to the explicitly selected source of truth.

Paths remain artifact identities, not a MongoDB fallback. Configuration and application
packages stay files; vacancy metadata, descriptions, matches, triage and logs do not.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid
from collections.abc import Mapping, Sequence
from functools import wraps
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

import yaml

from .config import load_env, resolve_environment
from .accounts import AccountConfigurationError, AccountContext, require_account_context

_STORES: dict[tuple[str, str, str], Any] = {}
_LOCAL = threading.local()


@dataclass(frozen=True)
class _OperationResources:
    context: AccountContext
    environment: Mapping[str, str] | None = field(default=None, repr=False)
    env_path: Path | None = None


_RESOURCES: ContextVar[_OperationResources | None] = ContextVar("jobintel_operation_resources", default=None)


@contextmanager
def operation_resources(
    context: AccountContext, *, environment: Mapping[str, str] | None = None,
    env_path: Path | None = None,
):
    """Bind validated project resources for one operation, restoring them on exit."""
    current = require_account_context(context.project_root, context)
    parent = _RESOURCES.get()
    if parent is not None:
        parent.context.require_root(current.project_root)
        if parent.context != current:
            raise AccountConfigurationError("operation resources belong to a stale account context")
    if environment is None and env_path is None and parent is not None:
        environment, env_path = parent.environment, parent.env_path
    resources = _OperationResources(
        current, MappingProxyType(dict(environment)) if environment is not None else None,
        Path(env_path).resolve() if env_path is not None else None,
    )
    token = _RESOURCES.set(resources)
    try:
        yield resources
    finally:
        _RESOURCES.reset(token)


def _configured(root: Path) -> bool:
    return any(os.path.lexists(root / "config" / name) for name in ("accounts.yaml", "data-services.yaml"))


def _validated_context(root: Path, context: AccountContext | None = None) -> AccountContext | None:
    resources = _RESOURCES.get()
    if resources is not None:
        resources.context.require_root(root)
        if context is None:
            context = resources.context
    if context is not None or _configured(root):
        return require_account_context(root, context)
    return None


def resource_environment(context: AccountContext) -> dict[str, str]:
    """Return effective credentials while keeping selector provenance separate."""
    current = require_account_context(context.project_root, context)
    return _environment_for(current)


def _environment_for(current: AccountContext) -> dict[str, str]:
    resources = _RESOURCES.get()
    if resources is not None:
        resources.context.require_root(current.project_root)
        if resources.context != current:
            raise AccountConfigurationError("operation resources belong to a stale account context")
        if resources.environment is not None:
            return dict(resources.environment)
        if resources.env_path is not None:
            return resolve_environment(current.path("environment"), override_path=resources.env_path)
    return load_env(current.path("environment"))


_FIELDS = {"meta.yaml": "meta", "match.yaml": "match", "triage.yaml": "triage",
           "job.md": "job_text", "company.md": "company_text"}
_LOGS = {"manual-status-log.yaml", "codex-usage.yaml", "source-api-usage.yaml", "application-confirmations.yaml"}


def project_root(path: Path) -> Path | None:
    path = path.resolve()
    for parent in (path, *path.parents):
        if parent.name == "registry":
            return parent.parent
        if _configured(parent):
            return parent
    return None


def get_store(path: Path, *, context: AccountContext | None = None, environment: Mapping[str, str] | None = None):
    root = project_root(path)
    if root is None:
        if context is not None or _RESOURCES.get() is not None:
            raise AccountConfigurationError("operational path has no selected project root")
        return None
    context = _validated_context(root, context)
    config_path = context.reference("data_services") if context else root / "config" / "data-services.yaml"
    # Fixture registries without project configuration never acquire production access.
    if not config_path.is_file():
        if context is not None:
            raise FileNotFoundError("selected account storage configuration is missing")
        return None
    config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    if not isinstance(config, dict) or not isinstance(config.get("storage"), dict) or "backend" not in config["storage"]:
        raise ValueError("selected account storage configuration requires an explicit backend")
    env = dict(environment) if environment is not None else _environment_for(context) if context else load_env(root / "sources" / ".env")
    backend = env.get("JOBINTEL_STORAGE_BACKEND", config.get("storage", {}).get("backend", "yaml"))
    scoped = getattr(_LOCAL, "store", None)
    scoped_here = scoped is not None and path.resolve().is_relative_to(scoped[0])
    if backend == "yaml":
        if scoped_here:
            raise AccountConfigurationError("operation destination differs from the active vacancy batch")
        if config.get("storage", {}).get("cutover_verified"):
            raise RuntimeError("YAML rollback is disabled after cutover; export and reconcile MongoDB first")
        return None
    if backend != "mongodb":
        raise ValueError(f"unknown storage backend: {backend}")
    uri = env.get("MONGODB_URI", "")
    if not uri:
        raise RuntimeError("MongoDB backend requires MONGODB_URI; YAML fallback is disabled")
    name = env.get("JOBINTEL_DATABASE_NAME", config.get("storage", {}).get("database_name", "job_intelligence"))
    key = (str(root), hashlib.sha256(uri.encode()).hexdigest(), name)
    if scoped_here:
        if _STORES.get(key) is not scoped[1]:
            raise AccountConfigurationError("operation destination differs from the active vacancy batch")
        return scoped[1]
    if key not in _STORES:
        from .mongodb_storage import MongoStore
        _STORES[key] = MongoStore(uri, name)
    return _STORES[key]


def _address(path: Path):
    root = project_root(path)
    if root is None:
        return None
    try:
        parts = path.resolve().relative_to(root / "registry").parts
    except ValueError:
        return None
    if len(parts) == 3 and parts[0] in {"jobs", "rejected"} and parts[2] in _FIELDS:
        return ("vacancy", parts[0], parts[1], _FIELDS[parts[2]])
    if len(parts) == 1 and parts[0] in _LOGS:
        return ("log", parts[0])
    return None


def _document(path: Path):
    address = _address(path)
    if address is None:
        return None, None, None
    store = get_store(path)
    if store is None:
        return None, None, None
    if address[0] == "log":
        return store, address, store.get("operational_logs", address[1])
    return store, address, store.get_by_directory(address[2], scope=address[1])


def exists(path: Path) -> bool:
    store, address, doc = _document(path)
    if store is None:
        return path.is_file()
    return bool(doc is not None and (address[0] == "log" or doc.get(address[3]) is not None))


def read_text(path: Path, *, encoding: str = "utf-8") -> str:
    store, address, doc = _document(path)
    if store is None:
        return path.read_text(encoding=encoding)
    if doc is None:
        raise FileNotFoundError(f"operational record missing in MongoDB: {path}")
    value = doc.get("payload") if address[0] == "log" else doc.get(address[3])
    if value is None:
        raise FileNotFoundError(f"operational field missing in MongoDB: {path}")
    return value if isinstance(value, str) else yaml.safe_dump(value, allow_unicode=True, sort_keys=False)


def load_mapping(path: Path) -> Any:
    return yaml.safe_load(read_text(path))


def metadata_paths(scope_root: Path, *, include_archived: bool = False) -> list[Path]:
    store = get_store(scope_root)
    if store is None:
        return sorted(scope_root.glob("*/meta.yaml"))
    return [scope_root / doc["directory"] / "meta.yaml"
            for doc in store.list_vacancies(scope=scope_root.name, include_archived=include_archived)]


def resolve_vacancy_directories(registry_root: Path, selector: str) -> list[Path] | None:
    """Resolve a vacancy from the configured canonical store.

    ``None`` deliberately means that the legacy file backend is selected.  An empty
    list means that MongoDB is authoritative but the selector does not exist; callers
    must not search frozen registry files in that case.
    """
    registry_root = registry_root.resolve()
    store = get_store(registry_root)
    if store is None:
        return None
    jobs_dir = registry_root / "jobs"
    if selector.casefold() == "all":
        records = store.list_vacancies(scope="jobs")
        return [jobs_dir / str(record["directory"]) for record in records]
    records = store.find_vacancy_selector(selector, scope="jobs")
    matches = [jobs_dir / str(record["directory"]) for record in records]
    return sorted(matches)


def materialize_vacancy_snapshot(directory: Path) -> Path:
    """Write the smallest read-only vacancy view under ``.codex-work``.

    MongoDB remains the source of every byte.  The snapshot exists only so legacy
    deterministic validators can operate in a worktree with no registry metadata
    files.  It intentionally excludes application artifacts and never writes back.
    """
    directory = directory.resolve()
    store = get_store(directory)
    if store is None:
        return directory
    root = project_root(directory)
    if root is None:
        raise RuntimeError(f"cannot locate project root for vacancy snapshot: {directory}")
    address = _address(directory / "meta.yaml")
    if address is None or address[0] != "vacancy":
        raise ValueError("vacancy snapshot must be directly inside registry/jobs or registry/rejected")
    document = store.get_by_directory(address[2], scope=address[1])
    fields: dict[str, str] = {}
    for filename in ("meta.yaml", "job.md", "match.yaml", "company.md"):
        value = document.get(_FIELDS[filename]) if document is not None else None
        if value is not None:
            fields[filename] = value if isinstance(value, str) else yaml.safe_dump(
                value, allow_unicode=True, sort_keys=False
            )
    digest = hashlib.sha256(
        "".join(f"{name}\0{fields[name]}\0" for name in sorted(fields)).encode("utf-8")
    ).hexdigest()[:20]
    snapshot = root / ".codex-work" / "vacancy-snapshots" / directory.name / digest
    snapshot.mkdir(parents=True, exist_ok=True)
    for filename, content in fields.items():
        target = snapshot / filename
        if not target.is_file() or target.read_text(encoding="utf-8") != content:
            target.write_text(content, encoding="utf-8")
    return snapshot


@contextmanager
def mutation(path: Path, owner: str = "operational-write"):
    store = get_store(path)
    if store is None:
        yield None
        return
    if store.in_vacancy_batch:
        yield store
        return
    with store.lease(owner):
        with store.transaction():
            yield store


@contextmanager
def vacancy_batch(path: Path, *, jobs=None, directories: Sequence[Path] | None = None):
    """Batch MongoDB collection/triage; leave the file backend's behavior intact."""
    store = get_store(path)
    if store is None:
        yield None
        return
    from .normalization import vacancy_fingerprint, vacancy_url_variants
    options = (
        {"directories": [directory.name for directory in directories]}
        if directories is not None else
        {"source_keys": [(job.source, job.source_job_id) for job in jobs or ()],
         "fingerprints": [vacancy_fingerprint(job.company, job.title, job.location) for job in jobs or ()],
         "source_urls": [url for job in jobs or () for url in vacancy_url_variants(job.source_url)]}
    )
    previous = getattr(_LOCAL, "store", None)
    with store.lease("vacancy-batch"):
        _LOCAL.store = (project_root(path), store)
        try:
            with store.vacancy_batch(**options):
                yield store
        finally:
            _LOCAL.store = previous


@contextmanager
def vacancy_batch_item(store):
    if store is None:
        yield
    else:
        with store.vacancy_batch_item():
            yield


def transactional(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        root = getattr(self, "registry_root", None) or getattr(self, "root", None) or getattr(self, "path", None)
        with mutation(root, method.__qualname__) as store:
            # A registry object can outlive another writer's transaction.
            if store is not None:
                for cache_name in ("_entries_cache", "_entry_cache"):
                    if hasattr(self, cache_name):
                        setattr(self, cache_name, None)
            try:
                return method(self, *args, **kwargs)
            finally:
                # A selected batch snapshot must never escape into a full-registry scan.
                if store is not None and store.in_vacancy_batch:
                    for cache_name in ("_entries_cache", "_entry_cache"):
                        if hasattr(self, cache_name):
                            setattr(self, cache_name, None)
    return wrapped


def exclusive(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        root = getattr(self, "registry_root", None) or getattr(self, "root", None)
        store = get_store(root)
        if store is None:
            return method(self, *args, **kwargs)
        with store.lease(method.__qualname__):
            return method(self, *args, **kwargs)
    return wrapped


def write_operational(path: Path, content: str) -> bool | None:
    """None means a file artifact; bool means an operational write was handled."""
    address = _address(path)
    store = get_store(path) if address else None
    if store is None:
        return None
    with mutation(path) as store:
        if address[0] == "log":
            payload = yaml.safe_load(content)
            previous = store.get("operational_logs", address[1])
            if previous and previous.get("payload") == payload:
                return False
            if address[1] == "manual-status-log.yaml":
                old_events = (previous or {}).get("payload", {}).get("events", [])
                events = payload.get("events", [])
                if events[:len(old_events)] != old_events:
                    raise ValueError("manual status history is append-only")
                affected = {event["vacancy_id"] for event in events[len(old_events):]}
                from .migration import project_vacancy_history
                for vacancy_id in sorted(affected):
                    vacancy = store.get("vacancies", vacancy_id)
                    if vacancy is None:
                        raise ValueError("manual status event refers to an unknown vacancy")
                    applications, history, _ = project_vacancy_history(vacancy, events)
                    for collection, records in (("applications", applications), ("status_events", history)):
                        for record in records:
                            prior = store.get(collection, record["_id"])
                            if collection == "applications" and prior and not record.get("package_locator"):
                                record["package_locator"] = prior.get("package_locator")
                            store.put(collection, record["_id"], record,
                                      expected_revision=prior["revision"] if prior else 0)
            store.put("operational_logs", address[1], {"payload": payload},
                      expected_revision=previous["revision"] if previous else 0)
            return True
        doc = store.get_by_directory(address[2], scope=address[1])
        field = address[3]
        value = content if field.endswith("_text") else yaml.safe_load(content)
        if doc is None:
            if field != "meta":
                raise RuntimeError("create vacancy metadata before writing its operational fields")
            meta = value
            return bool(store.save_vacancy(address[2], meta, "", None, scope=address[1], expected_revision=0))
        if doc.get(field) == value:
            return False
        if field == "meta":
            store.save_vacancy(address[2], value, doc.get("job_text", ""), doc.get("company_text"),
                               scope=address[1], expected_revision=doc["revision"])
        else:
            updated = {k: v for k, v in doc.items() if k not in {"_id", "revision"}}
            updated[field] = value
            collection = "prefilter_rejections" if address[1] == "rejected" else "vacancies"
            store.put(collection, doc["_id"], updated, expected_revision=doc["revision"])
        return True


def create_vacancy(directory: Path, meta: dict, job_text: str, company_text: str | None):
    store = get_store(directory)
    if store is None:
        return False
    with mutation(directory, "create-vacancy"):
        store.save_vacancy(directory.name, meta, job_text, company_text,
                           scope=directory.parent.name, expected_revision=0)
    return True


def archive_vacancy(directory: Path, archive_relative: str | None) -> None:
    store = get_store(directory)
    if store is None:
        return
    with mutation(directory, "archive-vacancy"):
        doc = store.get_by_directory(directory.name, scope=directory.parent.name)
        if doc:
            payload = {k: v for k, v in doc.items() if k not in {"_id", "revision"}}
            payload.update(archived=True, archive_path=archive_relative)
            collection = "prefilter_rejections" if directory.parent.name == "rejected" else "vacancies"
            store.put(collection, doc["_id"], payload, expected_revision=doc["revision"])


def archive_vacancies(
    directories: Sequence[Path],
    archive_relative: str | None,
    expected_revisions: Mapping[str, int] | None = None,
    *,
    reason: Mapping[str, Any] | None = None,
) -> int:
    if not directories:
        return 0
    paths = [directory.resolve() for directory in directories]
    root = project_root(paths[0])
    scope = paths[0].parent.name
    if (root is None or scope not in {"jobs", "rejected"}
            or len(set(paths)) != len(paths)
            or any(path.parent != root / "registry" / scope for path in paths)):
        from .storage_contract import StorageConfigurationError
        raise StorageConfigurationError("archive directories must be unique and belong to one registry scope")
    store = get_store(paths[0])
    if store is None:
        return 0
    return store.archive_vacancies([path.name for path in paths], archive_relative,
                                   scope=scope, expected_revisions=expected_revisions,
                                   reason=reason)


def record_package(directory: Path, application: Path) -> None:
    store = get_store(directory)
    if store is None:
        return
    with mutation(directory, "record-package"):
        doc = store.get_by_directory(directory.name, scope="jobs")
        from .migration import stable_id
        root = project_root(directory)
        from .artifact_blobs import save_artifact
        from .backup import _allowed

        files = []
        for package in sorted(directory.glob("application*")):
            if not package.is_dir():
                continue
            for path in sorted(package.rglob("*")):
                relative = path.relative_to(root)
                if (path.is_file() and _allowed(relative.as_posix(), relative.parts)
                        and path.resolve().is_relative_to(directory.resolve())):
                    files.append({"path": relative.as_posix(), **save_artifact(store, path.read_bytes())})
        locator = directory.relative_to(root).as_posix()
        key = stable_id("jobintel:package:v1", doc["_id"], locator)
        previous = store.get("artifact_manifests", key)
        store.put("artifact_manifests", key, {"schema_version": 1, "vacancy_id": doc["_id"], "directory": directory.name,
                  "evidence_locator": locator + "/meta.yaml", "files": files},
                  expected_revision=previous["revision"] if previous else 0)
