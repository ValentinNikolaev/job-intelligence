"""Recover Git artifacts from analysis results already committed to MongoDB."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import quote

from .matching import (
    AnalysisSummary,
    MatchAnalyzer,
    MatchError,
    publish_analysis_batch,
    render_match_markdown,
    write_match_markdown,
)
from .matching_policy import digest
from .telegram_outbox import (
    build_analysis_notification,
    enqueue_notification,
    restrict_notification,
    same_notification,
)


_LOG = "operational_logs"
_PREFIX = "analysis-publication:"


def save_analysis_publication(
    store,
    pack: Mapping[str, Any],
    results: Mapping[str, Any],
    analyzer: MatchAnalyzer,
    *,
    minimum_score: int,
) -> tuple[AnalysisSummary, dict[str, Any] | None]:
    publication_id = _PREFIX + pack["pack_sha256"]
    request_hash = digest({"model": analyzer.model, "results": results})
    with store.transaction():
        existing = store.get(_LOG, publication_id)
        if existing is not None:
            data = existing["payload"]
            if data["request_sha256"] != request_hash:
                raise MatchError("analysis publication already exists with different results or model")
            count = len(pack["items"])
            pending = existing if "published_revision" not in data else None
            return AnalysisSummary(selected=count, skipped=count), pending

        summary = publish_analysis_batch(pack, results, analyzer, write_markdown=False)
        if not summary.published:
            return summary, None
        published = {entry.directory: {"vacancy_id": entry.vacancy_id} for entry in summary.published}
        for directory, match in _vacancy_matches(store, published).items():
            published[directory]["match_sha256"] = digest(match)
        notification = build_analysis_notification(
            {"items": [item for item in pack["items"] if item["directory"] in published]},
            {directory: results[directory] for directory in published},
            minimum_score=minimum_score,
        )
        publication = store.put(_LOG, publication_id, {"payload": {
            "request_sha256": request_hash,
            "vacancies": published,
            "notification": notification,
        }})
        return summary, publication


def pending_analysis_publications(store) -> list[dict[str, Any]]:
    return store.list(
        _LOG,
        {"_id": {"$regex": "^" + _PREFIX}, "payload.published_revision": {"$exists": False}},
        sort=[("_id", 1)],
    )


def _vacancy_matches(
    store, vacancies: Mapping[str, Mapping[str, str]],
) -> dict[str, Mapping[str, Any]]:
    matches = {}
    for directory, identity in vacancies.items():
        document = store.get("vacancies", identity["vacancy_id"])
        if (document is None or document.get("directory") != directory
                or not isinstance(document.get("match"), dict)):
            raise MatchError(f"saved analysis publication has no canonical match for {directory}")
        if Path(directory).name != directory or directory in {".", ".."} or "\\" in directory:
            raise MatchError(f"invalid directory in saved analysis publication: {directory}")
        matches[directory] = document["match"]
    return matches


def _current_notification(
    data: Mapping[str, Any], matches: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any] | None:
    if data["notification"] is None:
        return None
    current = {
        directory for directory, match in matches.items()
        if digest(match) == data["vacancies"][directory]["match_sha256"]
    }
    return restrict_notification(data["notification"], current)


def materialize_analysis_publication(
    store,
    publication: Mapping[str, Any],
    project_root: Path,
    registry_root: Path,
) -> Path | None:
    data = publication["payload"]
    matches = _vacancy_matches(store, data["vacancies"])
    notification = _current_notification(data, matches)
    _require_current_local_outbox(project_root, data["notification"], notification)
    return _materialize(project_root, registry_root, matches, notification)


def _require_current_local_outbox(
    root: Path, original: Mapping[str, Any] | None, current: Mapping[str, Any] | None,
) -> None:
    if original is None or (current is not None and same_notification(original, current)):
        return
    outbox = root / "notifications" / "telegram" / "outbox" / f"{original['notification_id']}.json"
    if outbox.exists():
        raise MatchError(f"superseded Telegram manifest is still local at {outbox}; recover in a clean worktree")


def _materialize(
    project_root: Path,
    registry_root: Path,
    matches: Mapping[str, Mapping[str, Any]],
    notification: Mapping[str, Any] | None,
) -> Path | None:
    for directory, match in matches.items():
        write_match_markdown(registry_root / "jobs" / directory, match)
    return enqueue_notification(project_root, notification) if notification is not None else None


def _git_blob(root: Path, revision: str, relative: str) -> bytes | None:
    result = subprocess.run(
        ["git", "show", f"{revision}:{relative}"], cwd=root, capture_output=True, check=False
    )
    return result.stdout if result.returncode == 0 else None


def reconcile_analysis_publications(
    store, project_root: Path, registry_root: Path, revision: str
) -> tuple[int, int]:
    restored = confirmed = 0
    for publication in pending_analysis_publications(store):
        data = publication["payload"]
        matches = _vacancy_matches(store, data["vacancies"])
        notification = _current_notification(data, matches)
        matches_published = all(
            _git_blob(
                project_root, revision,
                (registry_root / "jobs" / directory / "match.md").relative_to(project_root).as_posix(),
            ) == render_match_markdown(match).encode("utf-8")
            for directory, match in matches.items()
        )
        original_published = data["notification"] is not None and _notification_published(
            project_root, revision, data["notification"],
        )
        if not original_published:
            _require_current_local_outbox(project_root, data["notification"], notification)
        if matches_published and (original_published or _notification_published(project_root, revision, notification)):
            store.put(
                _LOG, publication["_id"],
                {"payload": {"request_sha256": data["request_sha256"], "published_revision": revision}},
                expected_revision=publication["revision"],
            )
            confirmed += 1
        else:
            _materialize(project_root, registry_root, matches, None if original_published else notification)
            restored += 1
    return restored, confirmed


def _notification_published(root: Path, revision: str, notification: Mapping[str, Any] | None) -> bool:
    if notification is None:
        return True
    name = f"{notification['notification_id']}.json"
    for directory in ("outbox", "sent"):
        raw = _git_blob(root, revision, f"notifications/telegram/{directory}/{name}")
        if raw is not None:
            receipt = json.loads(raw)
            if isinstance(receipt, dict) and same_notification(receipt, notification):
                return True
    return False


def verified_analysis_remote_revision(project_root: Path) -> str:
    from scripts.finalize_repository import FinalizationError, gh as project_gh

    def gh(*args: str) -> bytes:
        try:
            return project_gh(project_root, *args)
        except FinalizationError as exc:
            raise MatchError("GitHub CLI could not verify the published analysis revision") from exc

    info = json.loads(gh("repo", "view", "--json", "nameWithOwner,defaultBranchRef"))
    branch = quote(info["defaultBranchRef"]["name"], safe="")
    revision = gh("api", f"repos/{info['nameWithOwner']}/git/ref/heads/{branch}", "--jq", ".object.sha").decode().strip()
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise MatchError("GitHub did not return a valid published revision")
    available = subprocess.run(
        ["git", "cat-file", "-e", f"{revision}^{{commit}}"],
        cwd=project_root, capture_output=True, check=False,
    )
    if available.returncode:
        raise MatchError(f"published revision {revision} is not available locally; refresh the checkout and retry")
    checkout = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=normal"],
        cwd=project_root, capture_output=True, check=True,
    )
    if checkout.stdout:
        raise MatchError("analysis publication recovery requires a clean worktree")
    return revision
