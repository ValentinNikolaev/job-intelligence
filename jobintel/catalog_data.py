from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from . import storage_bridge as op

from .models import VACANCY_STATUSES
from .publication_files import PublicationFiles


class CatalogDataError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ArtifactLinks:
    job_md: str | None
    company_md: str | None
    match_md: str | None
    cv_md: str | None
    cv_docx: str | None
    cover_letter_md: str | None
    cover_letter_docx: str | None
    analysis_md: str | None
    interview_preparation_md: str | None


@dataclass(frozen=True, slots=True)
class CatalogVacancy:
    vacancy_id: str
    directory: Path
    company: str
    title: str
    location: str | None
    status: str
    discovered_at: str
    updated_at: str | None
    status_changed_at: str
    analysis_priority: int
    score: int | None
    recommendation: str | None
    sources: tuple[dict[str, Any], ...]
    artifacts: ArtifactLinks

    def to_api_dict(self, *, base: Path | None = None) -> dict[str, Any]:
        return {
            "vacancy_id": self.vacancy_id,
            "directory": _path_value(self.directory, base),
            "company": self.company,
            "title": self.title,
            "location": self.location,
            "status": self.status,
            "discovered_at": self.discovered_at,
            "updated_at": self.updated_at,
            "status_changed_at": self.status_changed_at,
            "analysis_priority": self.analysis_priority,
            "score": self.score,
            "recommendation": self.recommendation,
            "sources": list(self.sources),
            "artifacts": {
                "job_md": _optional_path_value(self.artifacts.job_md, base),
                "company_md": _optional_path_value(self.artifacts.company_md, base),
                "match_md": _optional_path_value(self.artifacts.match_md, base),
                "cv_md": _optional_path_value(self.artifacts.cv_md, base),
                "cv_docx": _optional_path_value(self.artifacts.cv_docx, base),
                "cover_letter_md": _optional_path_value(self.artifacts.cover_letter_md, base),
                "cover_letter_docx": _optional_path_value(self.artifacts.cover_letter_docx, base),
                "analysis_md": _optional_path_value(self.artifacts.analysis_md, base),
                "interview_preparation_md": _optional_path_value(
                    self.artifacts.interview_preparation_md, base
                ),
            },
        }


@dataclass(slots=True)
class CatalogSnapshot:
    vacancies: list[CatalogVacancy]
    operational_by_directory: dict[str, dict[str, Any]]


def load_catalog_vacancies(
    registry_root: Path, *, store=None, files: PublicationFiles | None = None,
) -> list[CatalogVacancy]:
    return load_catalog_snapshot(registry_root, store=store, files=files).vacancies


def load_catalog_snapshot(
    registry_root: Path, *, store=None, files: PublicationFiles | None = None,
) -> CatalogSnapshot:
    """Read canonical data, or an explicitly supplied store with local artifact paths.

    Restore verification supplies its validated test store so legacy restored trees
    never discover account credentials or require a new descriptor.
    """
    registry_root = registry_root.resolve()
    jobs_dir = registry_root / "jobs"
    explicit_store = store is not None
    store = store if explicit_store else op.get_store(registry_root)
    operational_by_directory: dict[str, dict[str, Any]] = {}
    if store is None:
        entries = [(path, None) for path in sorted(op.metadata_paths(jobs_dir))]
    else:
        documents = store.list_vacancies(scope="jobs")
        entries = []
        for document in documents:
            directory_name = str(document["directory"])
            operational_by_directory[directory_name] = document
            entries.append((jobs_dir / directory_name / "meta.yaml", document))
        entries.sort(key=lambda entry: entry[0])
    rows: list[CatalogVacancy] = []
    for meta_path, document in entries:
        meta = (
            _read_mapping(meta_path)
            if document is None
            else _document_mapping(document, "meta", meta_path)
        )
        directory = meta_path.parent
        _require_fields(
            meta,
            ("id", "company", "title", "sources", "discovered_at", "status", "status_history"),
            meta_path,
        )
        discovered_at = _timestamp(meta["discovered_at"], "discovered_at", meta_path)
        status = str(meta["status"]).strip()
        if status not in VACANCY_STATUSES:
            raise CatalogDataError(f"invalid vacancy status {status!r}: {meta_path}")
        status_changed_at = _status_changed_at(meta, status, meta_path)
        match_path = directory / "match.yaml"
        match = (
            _read_match(match_path)
            if document is None
            else _validated_match(document.get("match"), match_path)
        )
        rows.append(
            CatalogVacancy(
                vacancy_id=str(meta["id"]),
                directory=directory,
                company=str(meta["company"]),
                title=str(meta["title"]),
                location=_optional_text(meta.get("location")),
                status=status,
                discovered_at=discovered_at,
                updated_at=_optional_timestamp(meta.get("updated_at"), "updated_at", meta_path),
                status_changed_at=status_changed_at,
                analysis_priority=_analysis_priority(meta.get("analysis_priority")),
                score=match["score"] if match else None,
                recommendation=match["recommendation"] if match else None,
                sources=_source_refs(meta["sources"], meta_path),
                artifacts=_artifacts(directory, meta, document, file_only=explicit_store, files=files),
            )
        )
    rows.sort(key=lambda row: (row.discovered_at, row.vacancy_id), reverse=True)
    return CatalogSnapshot(rows, operational_by_directory)


def _document_mapping(document: dict[str, Any], field: str, path: Path) -> dict[str, Any]:
    value = document.get(field)
    if not isinstance(value, dict):
        raise CatalogDataError(f"YAML document must be a mapping: {path}")
    return value


def _source_refs(value: Any, path: Path) -> tuple[dict[str, Any], ...]:
    if not isinstance(value, list):
        raise CatalogDataError(f"sources must be a list: {path}")
    refs = []
    for item in value:
        if not isinstance(item, dict):
            continue
        refs.append(
            {
                "source": str(item.get("source", "")),
                "source_job_id": str(item.get("source_job_id", "")),
                "url": str(item.get("url", "")),
            }
        )
    return tuple(refs)


def _artifacts(
    directory: Path, meta: dict[str, Any], document: dict[str, Any] | None,
    *, file_only: bool, files: PublicationFiles | None,
) -> ArtifactLinks:
    application_name = str(meta.get("application_directory", "application")).strip()
    application = directory / application_name

    def artifact(path: Path, field: str | None = None) -> str | None:
        try:
            if files is not None:
                exists = files.has_file(path)
            elif document is not None and field is not None:
                exists = document.get(field) is not None
            else:
                exists = path.is_file() if file_only else op.exists(path)
            return str(path) if exists else None
        except OSError:
            return None

    return ArtifactLinks(
        job_md=artifact(directory / "job.md", "job_text"),
        company_md=artifact(directory / "company.md", "company_text"),
        match_md=artifact(directory / "match.md"),
        cv_md=artifact(application / "cv.md"),
        cv_docx=artifact(application / "cv.docx"),
        cover_letter_md=artifact(application / "cover-letter.md"),
        cover_letter_docx=artifact(application / "cover-letter.docx"),
        analysis_md=artifact(application / "analysis.md"),
        interview_preparation_md=artifact(application / "interview-preparation.md"),
    )


def _read_match(path: Path) -> dict[str, Any] | None:
    if not op.exists(path):
        return None
    return _validated_match(_read_mapping(path), path)


def _validated_match(match: Any, path: Path) -> dict[str, Any] | None:
    if match is None:
        return None
    if not isinstance(match, dict):
        raise CatalogDataError(f"YAML document must be a mapping: {path}")
    score = match.get("score")
    recommendation = match.get("recommendation")
    if isinstance(score, bool) or not isinstance(score, int) or not 0 <= score <= 100:
        raise CatalogDataError(f"match analysis has invalid score: {path}")
    if recommendation not in {
        "strong_match",
        "match",
        "possible_match",
        "weak_match",
        "not_match",
    }:
        raise CatalogDataError(f"match analysis has invalid recommendation: {path}")
    return {"score": score, "recommendation": str(recommendation)}


def _status_changed_at(meta: dict[str, Any], status: str, path: Path) -> str:
    history = meta["status_history"]
    if not isinstance(history, list) or not history:
        raise CatalogDataError(f"status_history must be a non-empty list: {path}")
    previous_time = ""
    for entry in history:
        if not isinstance(entry, dict) or entry.get("status") not in VACANCY_STATUSES:
            raise CatalogDataError(f"invalid status_history entry: {path}")
        changed_at = _timestamp(entry.get("changed_at"), "status_history.changed_at", path)
        if previous_time and changed_at < previous_time:
            raise CatalogDataError(f"status_history is not chronological: {path}")
        previous_time = changed_at
    if history[-1].get("status") != status:
        raise CatalogDataError(f"current status does not match status_history: {path}")
    return previous_time


def _read_mapping(path: Path) -> dict[str, Any]:
    try:
        loaded = yaml.safe_load(op.read_text(path))
    except (OSError, yaml.YAMLError) as exc:
        raise CatalogDataError(f"cannot read YAML mapping {path}: {exc}") from exc
    if not isinstance(loaded, dict):
        raise CatalogDataError(f"YAML document must be a mapping: {path}")
    return loaded


def _require_fields(meta: dict[str, Any], fields: tuple[str, ...], path: Path) -> None:
    missing = [field for field in fields if field not in meta]
    if missing:
        raise CatalogDataError(f"metadata missing {', '.join(missing)}: {path}")


def _optional_text(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None


def _optional_timestamp(value: Any, field: str, path: Path) -> str | None:
    if value in (None, ""):
        return None
    return _timestamp(value, field, path)


def _analysis_priority(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return value if 0 <= value <= 100 else 0


def _timestamp(value: Any, field: str, path: Path) -> str:
    text = str(value or "").strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CatalogDataError(f"invalid {field} timestamp {text!r}: {path}") from exc
    if parsed.tzinfo is None:
        raise CatalogDataError(f"{field} timestamp must include a timezone: {path}")
    return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def _path_value(path: Path, base: Path | None) -> str:
    if base is None:
        return str(path)
    return os.path.relpath(path.resolve(), base.resolve()).replace("\\", "/")


def _optional_path_value(path: str | None, base: Path | None) -> str | None:
    if path is None:
        return None
    return _path_value(Path(path), base)
