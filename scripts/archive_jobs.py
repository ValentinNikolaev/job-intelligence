from __future__ import annotations

import argparse
import datetime as dt
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from jobintel.workflow_lock import workflow_lock
from jobintel import storage_bridge as op
from jobintel.matching import _compact_vacancy, _content_version
from jobintel.matching_policy import canonical
from jobintel.selection_policy import SelectionPolicy, load_selection_policy
from jobintel.triage import should_skip_model, snapshot_should_skip


ARCHIVABLE_JOB_STATUSES = frozenset({"found", "rejected", "withdrawn", "closed"})


def read_yaml(path: Path) -> dict:
    loaded = op.load_mapping(path)
    return loaded if isinstance(loaded, dict) else {}


def eligible(directory: Path, category: str, low_score: int, max_age_days: int, *, selection_policy: SelectionPolicy | None = None) -> bool:
    meta_path = directory / "meta.yaml"
    if not op.exists(meta_path):
        return False
    meta = read_yaml(meta_path)
    if category == "rejected":
        return True
    status = str(meta.get("status") or "").strip().casefold()
    if status not in ARCHIVABLE_JOB_STATUSES:
        return False
    if category == "low-score":
        match_path = directory / "match.yaml"
        job_path = directory / "job.md"
        if not op.exists(match_path) or not op.exists(job_path):
            return False
        return _has_current_low_score(meta, op.read_text(job_path), read_yaml(match_path), low_score)
    if category == "skipped":
        return should_skip_model(directory, policy=selection_policy)
    discovered = parse_datetime(meta.get("discovered_at"))
    if discovered is None:
        return False
    return discovered.date() < dt.date.today() - dt.timedelta(days=max_age_days)


def parse_datetime(value: object) -> dt.datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def rejected_sort_key(directory: Path) -> tuple[dt.datetime, str]:
    meta = read_yaml(directory / "meta.yaml")
    return _rejected_sort_key(directory, meta)


def _rejected_sort_key(directory: Path, meta: dict) -> tuple[dt.datetime, str]:
    timestamp = parse_datetime(meta.get("rejected_at")) or parse_datetime(meta.get("discovered_at"))
    if timestamp is None:
        timestamp = dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    return timestamp, directory.name


def archive_destination(archive_root: Path, today: str) -> Path:
    destination = archive_root / f"{today}.zip"
    if not destination.exists():
        return destination

    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%H%M%S")
    candidate = archive_root / f"{today}-{timestamp}.zip"
    if not candidate.exists():
        return candidate

    counter = 2
    while True:
        candidate = archive_root / f"{today}-{timestamp}-{counter}.zip"
        if not candidate.exists():
            return candidate
        counter += 1


def candidates_for(
    project_root: Path,
    category: str,
    low_score: int,
    max_age_days: int,
    keep_items: int,
    *,
    expected_revisions: dict[str, int] | None = None,
    selection_policy: SelectionPolicy | None = None,
) -> tuple[Path, list[Path]]:
    if category == "skipped" and selection_policy is None:
        selection_policy = load_selection_policy(project_root / "config/selection-policy.yaml")
    scope = "rejected" if category == "rejected" else "jobs"
    source_root = project_root / "registry" / scope
    store = op.get_store(project_root)
    if store is not None:
        documents = store.list_vacancies(scope=scope)
        rows = []
        for document in documents:
            directory = source_root / str(document["directory"])
            meta = document.get("meta")
            if not isinstance(meta, dict):
                meta = {}
            if _eligible_document(meta, document, category, low_score, max_age_days, selection_policy=selection_policy):
                rows.append((directory, meta, document))
        if category == "rejected":
            rows.sort(key=lambda row: _rejected_sort_key(row[0], row[1]))
            rows = rows[:max(0, len(rows) - keep_items)]
        else:
            rows.sort(key=lambda row: row[0])
        if expected_revisions is not None:
            expected_revisions.update({directory.name: int(document["revision"]) for directory, _, document in rows})
        return source_root, [directory for directory, _, _ in rows]

    if category == "rejected":
        rejected_root = project_root / "registry" / "rejected"
        if not rejected_root.is_dir():
            return rejected_root, []
        directories = [
            (meta.parent, read_yaml(meta)) for meta in op.metadata_paths(rejected_root)
        ]
        directories.sort(key=lambda row: _rejected_sort_key(row[0], row[1]))
        directories = [directory for directory, _ in directories]
        overflow = max(0, len(directories) - keep_items)
        return rejected_root, directories[:overflow]

    jobs_root = project_root / "registry" / "jobs"
    return jobs_root, sorted(
        meta.parent
        for meta in op.metadata_paths(jobs_root)
        if eligible(meta.parent, category, low_score, max_age_days, selection_policy=selection_policy)
    )


def _eligible_document(
    meta: dict, document: dict, category: str, low_score: int, max_age_days: int,
    *, selection_policy: SelectionPolicy | None = None,
) -> bool:
    if category == "rejected":
        return True
    status = str(meta.get("status") or "").strip().casefold()
    if status not in ARCHIVABLE_JOB_STATUSES:
        return False
    if category == "low-score":
        return _has_current_low_score(meta, document.get("job_text"), document.get("match"), low_score)
    if category == "skipped":
        return snapshot_should_skip({**document, "meta": meta}, policy=selection_policy)
    discovered = parse_datetime(meta.get("discovered_at"))
    return discovered is not None and discovered.date() < dt.date.today() - dt.timedelta(days=max_age_days)


def _has_current_low_score(meta: dict, job_text: object, match: object, threshold: int) -> bool:
    if not isinstance(match, dict) or not isinstance(job_text, str):
        return False
    score = match.get("score")
    if type(score) is not int or score >= threshold:
        return False
    job_version = _content_version(canonical(_compact_vacancy(meta, job_text)))
    return match.get("job_version") == job_version


def archive(
    project_root: Path,
    category: str,
    low_score: int,
    max_age_days: int = 7,
    min_items: int = 1,
    keep_items: int = 50,
    *,
    selection_policy: SelectionPolicy | None = None,
) -> int:
    if category == "skipped" and selection_policy is None:
        selection_policy = load_selection_policy(project_root / "config/selection-policy.yaml")
    store = op.get_store(project_root)
    if store is not None:
        with store.lease("logical-archive"):
            expected_revisions: dict[str, int] = {}
            _, candidates = candidates_for(
                project_root, category, low_score, max_age_days, keep_items,
                expected_revisions=expected_revisions,
                selection_policy=selection_policy,
            )
            print(f"{category}: eligible={len(candidates)} minimum={min_items}")
            if len(candidates) < min_items:
                return 0
            reason = {"category": category}
            if category == "low-score":
                reason["score_below"] = low_score
            elif category == "stale":
                reason["older_than_days"] = max_age_days
            elif category == "rejected":
                reason["keep_items"] = keep_items
            archived = op.archive_vacancies(
                candidates, None, expected_revisions=expected_revisions, reason=reason,
            )
            if archived != len(candidates):
                raise RuntimeError("bulk archive did not update every selected vacancy")
            print(f"Archived {len(candidates)} records in MongoDB; original artifacts retained.")
            return len(candidates)
    archive_root = project_root / "archives" / category
    archive_root.mkdir(parents=True, exist_ok=True)
    today = dt.date.today().isoformat()
    destination = archive_destination(archive_root, today)
    source_root, candidates = candidates_for(project_root, category, low_score, max_age_days, keep_items, selection_policy=selection_policy)
    print(f"{category}: eligible={len(candidates)} minimum={min_items}")
    if len(candidates) < min_items:
        print("No archive created; threshold not exceeded.")
        return 0

    with tempfile.NamedTemporaryFile(prefix=f"{category}-{today}-", suffix=".zip", dir=archive_root, delete=False) as handle:
        temporary = Path(handle.name)
    archive_published = False
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive_file:
            for directory in candidates:
                for path in sorted(directory.rglob("*")):
                    if path.is_file():
                        if op.get_store(directory) is not None and path.parent == directory and path.name in op._FIELDS:
                            continue
                        archive_file.write(path, path.relative_to(source_root).as_posix())
                if op.get_store(directory) is not None:
                    for name in op._FIELDS:
                        path = directory / name
                        if op.exists(path):
                            archive_file.writestr(path.relative_to(source_root).as_posix(), op.read_text(path))
        with zipfile.ZipFile(temporary) as archive_file:
            names = set(archive_file.namelist())
        expected = {
            path.relative_to(source_root).as_posix()
            for directory in candidates
            for path in directory.rglob("*")
            if path.is_file()
        }
        if op.get_store(project_root) is not None:
            for directory in candidates:
                for name in op._FIELDS:
                    path = directory / name
                    relative = path.relative_to(source_root).as_posix()
                    if op.exists(path):
                        expected.add(relative)
                    else:
                        expected.discard(relative)
        if names != expected:
            raise RuntimeError("archive validation failed: ZIP contents differ from source files")
        temporary.replace(destination)
        archive_published = True
        for directory in candidates:
            if directory.exists():
                resolved = directory.resolve()
                resolved.relative_to(source_root.resolve())
                shutil.rmtree(resolved)
    except Exception:
        temporary.unlink(missing_ok=True)
        # Once source cleanup starts, the validated archive is the only complete
        # recovery copy and must survive a partial deletion failure.
        if not archive_published:
            destination.unlink(missing_ok=True)
        raise
    print(f"Created {destination} and removed {len(candidates)} vacancy directories.")
    return len(candidates)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--account", help="account identifier (default: current)")
    parser.add_argument("category", choices=("low-score", "skipped", "stale", "rejected"))
    parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--low-score", type=int, default=65)
    parser.add_argument("--max-age-days", type=int, default=7)
    parser.add_argument("--min-items", type=int, default=1)
    parser.add_argument("--keep-items", type=int, default=50)
    from jobintel.accounts import AccountConfigurationError, resolve_account_arguments

    try:
        context, remaining = resolve_account_arguments(
            sys.argv[1:] if argv is None else argv, default_root=Path(__file__).resolve().parents[1],
        )
        args = parser.parse_args(remaining)
    except AccountConfigurationError as exc:
        parser.error(str(exc))
    if args.min_items < 1:
        parser.error("--min-items must be at least 1")
    if args.keep_items < 0:
        parser.error("--keep-items must be at least 0")
    project_root = context.project_root
    selection_policy = load_selection_policy(context.reference("selection_policy")) if args.category == "skipped" else None
    with op.operation_resources(context), workflow_lock(project_root, f"archive:{args.category}"):
        archived = archive(
            project_root,
            args.category,
            args.low_score,
            args.max_age_days,
            args.min_items,
            args.keep_items,
            selection_policy=selection_policy,
        )
    return 0 if archived >= 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
