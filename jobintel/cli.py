from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

import yaml

from . import storage_bridge as op

from .api_usage import ApiUsageLog
from .catalog import generate_catalog
from .manual_status_log import ManualStatusEvent, append_manual_status_event
from .applications import (
    ApplicationGenerator,
    CodexApplicationDraftClient,
    HostMarkdownDocxConverter,
    PreparationSummary,
    application_vacancy_binding,
    resolve_job_directories,
    validate_application_draft,
)
from .application_lint import lint_application_draft
from .collector import Collector, discover_collectors
from .config import load_env, load_env_file
from .accounts import AccountConfigurationError, AccountContext, require_account_context, resolve_account_arguments
from .document_quality import DocumentQualityError, preview_capabilities
from .matching import (
    AnalysisSummary,
    CodexMatchDraftClient,
    MatchAnalyzer,
    analysis_should_skip_status,
    build_analysis_pack,
    dump_analysis_pack,
    load_analysis_pack,
    publish_analysis_batch,
    current_matching_context,
)
from .matching_policy import MatchingContext
from .models import CollectorSummary, NormalizedJob
from .prefilter import RejectedRegistry, prefilter_job
from .rejection_cooldown import load_retry_rules, retry_reason, require_retry_eligible
from .preparation_context import PreparationContext, load_preparation_context
from .selection_policy import DEFAULT_SELECTION_POLICY_PATH, SelectionPolicy, load_selection_policy
from .registry import Registry
from .storage_contract import StorageError
from .workflows import WorkflowPolicy, load_workflow_policy
from .triage import should_skip_model, write_triage
from .telegram_outbox import build_analysis_notification, enqueue_notification
from .usage import CodexUsageLog
from .workflow_lock import (
    LOCK_ENV_TOKEN,
    WorkflowLockError,
    acquire_workflow_lock,
    release_workflow_lock,
    workflow_lock,
    workflow_lock_status,
)


# This status is intentionally reserved for partial collector/API fetch failures.
# A complete outage returns a fatal status; automation must not soften it.
COLLECTION_SOURCE_FAILURE_EXIT = 75
SLOW_STORE_JOB_MS = 1_000
STORE_BATCH_SIZE = 50


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="backslashreplace")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Collect vacancies into a local filesystem registry.", allow_abbrev=False)
    parser.add_argument(
        "target", help="collector name, 'all', 'list', 'add-manual', 'reindex', 'catalog', 'top', 'doctor', 'api', 'triage', 'usage', 'status', 'pending', 'analyze', 'analyze-batch', 'lint-application', 'validate-application', 'workflow-lock', 'prepare-preflight', 'prepare', 'timing', 'evidence', 'documents', 'applications', or 'editorial'"
    )
    parser.add_argument("arguments", nargs="*", help="target-specific arguments")
    parser.add_argument("--sources", type=Path, help="sources directory (default: <project>/sources)")
    parser.add_argument("--registry", type=Path, help="registry directory (default: <project>/registry)")
    parser.add_argument("--env", type=Path, help=".env path (default: <sources>/.env)")
    parser.add_argument(
        "--profile",
        type=Path,
        action="append",
        help="Candidate Profile file; repeat to combine authoritative files",
    )
    parser.add_argument(
        "--input",
        type=Path,
        help="Codex draft file/directory to validate and publish",
    )
    parser.add_argument(
        "--workflow",
        help="configured Codex workflow: analyze or prepare",
    )
    parser.add_argument(
        "--document",
        choices=("cv", "cover-letter", "analysis", "interview-preparation"),
        help="prepare or validate exactly one application document; default: CV, analysis and interview preparation; required letters use --document cover-letter",
    )
    parser.add_argument(
        "--model-profile",
        help="model profile from config/codex-workflows.yaml; defaults to the workflow profile",
    )
    parser.add_argument(
        "--collection-limit",
        type=int,
        help="maximum fetched vacancies to process per collector; default: 100; use 0 for unlimited",
    )
    parser.add_argument("--limit", type=int, help="maximum rows for API queue commands")
    parser.add_argument("--pack", type=Path, help="analysis pack path for pending analyze")
    parser.add_argument("--run-id", help="external Codex run identifier for usage recording")
    parser.add_argument("--model", help="model label for usage recording")
    parser.add_argument("--input-tokens", type=int, help="reported input token count")
    parser.add_argument("--output-tokens", type=int, help="reported output token count")
    parser.add_argument("--total-tokens", type=int, help="reported total token count")
    parser.add_argument("--credits", type=float, help="reported credit cost")
    parser.add_argument("--measurement", choices=("reported", "estimated"), default="reported")
    parser.add_argument("--note", help="optional usage note")
    parser.add_argument("--reason", help="status only: user/LLM reason for a manual status change")
    parser.add_argument("--actor", default="codex", help="status only: actor recording the manual decision")
    parser.add_argument("--interaction-id", help="status only: optional user/LLM interaction identifier")
    parser.add_argument("--status-note", help="status only: optional note for the manual status audit log")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON where supported")
    parser.add_argument("--force", action="store_true", help="force analysis even when cached versions match")
    parser.add_argument("--collection-summary", type=Path, help="write the committed collection counts as JSON")
    parser.add_argument(
        "--allow-low-score-cv-refresh",
        action="store_true",
        help="explicit named-vacancy CV-only refresh of an existing package when the fresh match is possible_match below the normal preparation threshold",
    )
    parser.add_argument(
        "--bypass-hard-rejection-cv-refresh",
        action="store_true",
        help="explicit user-approved CV-only refresh of an existing package despite a recorded hard rejection; never applies to a new package or other documents",
    )
    parser.add_argument(
        "--lock-timeout-seconds",
        type=float,
        default=0,
        help="seconds to wait for the collection/analysis workflow lock; default: fail fast",
    )
    parser.add_argument(
        "--lock-token-file",
        type=Path,
        help="workflow-lock only: file used to persist or read a lock token",
    )
    parser.add_argument(
        "--ci",
        action="store_true",
        help="doctor only: skip host-local Codex runtime checks unavailable on CI runners",
    )
    return parser


def _path_option(arguments: list[str], name: str) -> Path | None:
    selected = None
    for index, argument in enumerate(arguments):
        if argument == "--":
            break
        if argument == name:
            if index + 1 == len(arguments) or arguments[index + 1].startswith("-"):
                raise AccountConfigurationError(f"{name} requires a path")
            value = arguments[index + 1]
        elif argument.startswith(name + "="):
            value = argument.split("=", 1)[1]
            if not value:
                raise AccountConfigurationError(f"{name} requires a path")
        else:
            continue
        path = Path(value).resolve()
        if selected is not None and selected != path:
            raise AccountConfigurationError(f"conflicting {name} paths")
        selected = path
    return selected


def main(argv: list[str] | None = None, *, root: Path | None = None, context: AccountContext | None = None) -> int:
    command_args = list(sys.argv[1:] if argv is None else argv)
    try:
        context, command_args = resolve_account_arguments(
            command_args, root=root, context=context,
            default_root=Path(__file__).resolve().parents[1],
        )
        for option, name in (("--registry", "registry"), ("--sources", "sources")):
            selected = _path_option(command_args, option)
            if selected is not None and selected != context.path(name):
                raise AccountConfigurationError(f"{option} must match the selected account path")
        env_path = _path_option(command_args, "--env")
    except AccountConfigurationError as exc:
        print(f"Account configuration error: {exc}", file=sys.stderr)
        return 2
    if env_path is not None:
        try:
            load_env_file(env_path)
        except ValueError:
            # Offline commands historically tolerate an unusable explicit dotenv.
            # Commands that require it still validate args.env before execution.
            env_path = None
    try:
        with op.operation_resources(context, env_path=env_path):
            return _timed_main(command_args, context)
    except AccountConfigurationError as exc:
        print(f"Account configuration error: {exc}", file=sys.stderr)
        return 2


def _timed_main(command_args: list[str], context: AccountContext) -> int:
    stage = {
        "prepare-preflight": "preflight", "lint-application": "lint",
        "validate-application": "validation", "prepare": "publication_batch",
    }.get(command_args[0] if command_args else "")
    if command_args[:2] == ["documents", "preview-cv"]:
        stage = "preview"
    if stage is None:
        return _main(command_args, root=context.project_root, context=context)
    from .preparation_timing import timed_call

    selector_start = 2 if command_args[:2] == ["documents", "preview-cv"] else 1
    selector = next((argument for argument in command_args[selector_start:]
                     if not argument.startswith("-")), None)
    if stage in {"preflight", "publication_batch"}:
        selector = None
    elif stage == "preview" and selector:
        selector = Path(selector).parent.name
    return timed_call(context.project_root, stage, selector,
                      lambda: _main(command_args, root=context.project_root, context=context))


def _main(argv: list[str] | None = None, *, root: Path | None = None, context: AccountContext | None = None) -> int:
    _configure_stdio()
    project_root = Path(root or Path(__file__).resolve().parents[1]).resolve()
    context = require_account_context(project_root, context)
    command_args = list(sys.argv[1:] if argv is None else argv)
    if command_args and command_args[0] in {"applications", "documents", "evidence", "timing", "editorial"}:
        from importlib import import_module
        module = {"applications": "lifecycle_cli", "documents": "document_quality_cli", "evidence": "evidence_cli", "timing": "preparation_timing", "editorial": "editorial_eval"}[command_args[0]]
        return import_module(f".{module}", __package__).main(
            command_args[1:], root=project_root, context=context
        )
    if command_args and command_args[0] == "sheets":
        from .sheets_sync import cli_main
        return cli_main(command_args[1:], root=project_root, context=context)
    if command_args and command_args[0] == "storage":
        from .storage_cli import cli_main
        return cli_main(command_args[1:], root=project_root, context=context)
    args = _parser().parse_args(argv)
    sources_dir = context.path("sources")
    registry_dir = context.path("registry")
    lock_root = op.project_root(registry_dir) or registry_dir.parent
    env_path = (args.env or sources_dir / ".env").resolve()
    target = args.target.casefold()
    if args.document and target not in {"prepare", "prepare-preflight", "pending", "lint-application", "validate-application"}:
        print(
            "--document is valid only with prepare-preflight, prepare, pending prepare, lint-application, or validate-application",
            file=sys.stderr,
        )
        return 2
    if target == "workflow-lock":
        return _run_workflow_lock(args, lock_root)
    if args.ci and target != "doctor":
        print("--ci is only valid with doctor", file=sys.stderr)
        return 2
    if target == "catalog":
        if args.arguments or args.force or args.profile or args.input or args.workflow or args.model_profile:
            print("Usage: python run.py catalog", file=sys.stderr)
            return 2
        try:
            result = generate_catalog(registry_dir, project_root / "catalog")
        except Exception as exc:
            print(f"Catalog error: {exc}", file=sys.stderr)
            return 1
        mode = "monthly" if result.monthly else "single-file"
        changed = ", ".join(result.changed_files) or "none"
        print(f"Catalog: {result.vacancies} vacancies, {mode}, changed: {changed}")
        return 0
    if target in {"add-manual", "manual"}:
        if args.arguments or args.force or args.profile or args.workflow or args.model_profile or not args.input:
            print("Usage: python run.py add-manual --input <manual-job.yaml>", file=sys.stderr)
            return 2
        try:
            payload = _read_yaml_file(args.input, "manual job draft")
            job = _manual_job_from_payload(payload)
            with workflow_lock(op.project_root(registry_dir) or registry_dir.parent, "manual:add", timeout_seconds=args.lock_timeout_seconds):
                registry = Registry(registry_dir, cache_entries=True)
                result = registry.upsert(job)
                registry.regenerate_index()
        except Exception as exc:
            print(f"Manual job error: {exc}", file=sys.stderr)
            return 1
        print(f"Manual job {result.status}: {result.directory} ({result.vacancy_id})")
        return 0
    if target == "status":
        if (
            len(args.arguments) != 2
            or args.force
            or args.profile
            or args.input
            or args.workflow
            or args.model_profile
        ):
            print(
                "Usage: python run.py status <job-directory|vacancy-id> <status> "
                "[--reason <reason>] [--actor <actor>] [--interaction-id <id>] [--status-note <note>]",
                file=sys.stderr,
            )
            return 2
        try:
            with workflow_lock(op.project_root(registry_dir) or registry_dir.parent, "status", timeout_seconds=args.lock_timeout_seconds):
                directories = resolve_job_directories(registry_dir, args.arguments[0])
                if len(directories) != 1:
                    raise ValueError("status updates exactly one vacancy")

                def audit_status_change(
                    before: dict[str, Any], after: dict[str, Any], directory: Path
                ) -> None:
                    append_manual_status_event(
                        registry_dir / "manual-status-log.yaml",
                        ManualStatusEvent(
                            changed_at=str(after["updated_at"]),
                            vacancy_id=str(after["id"]),
                            directory=directory.name,
                            company=str(after.get("company") or ""),
                            title=str(after.get("title") or ""),
                            from_status=str(before.get("status") or ""),
                            to_status=str(after.get("status") or ""),
                            reason=(args.reason or "unspecified").strip() or "unspecified",
                            actor=(args.actor or "codex").strip() or "codex",
                            interaction_id=(args.interaction_id or "").strip() or None,
                            note=(args.status_note or "").strip() or None,
                        ),
                    )

                changed = Registry(registry_dir).update_status(
                    args.arguments[0], args.arguments[1], on_updated=audit_status_change
                )
        except Exception as exc:
            print(f"Status error: {exc}", file=sys.stderr)
            return 1
        print("Status updated." if changed else "Status already current.")
        print("Regenerate the catalog through the separate $generate-vacancy-catalog process.")
        return 0

    if target == "triage":
        if len(args.arguments) > 1 or args.input or args.workflow or args.model_profile or args.force or args.json or args.pack:
            print("Usage: python run.py triage [all|job-directory|vacancy-id]", file=sys.stderr)
            return 2
        try:
            selection_policy = load_selection_policy(project_root / "config/selection-policy.yaml")
            with workflow_lock(op.project_root(registry_dir) or registry_dir.parent, "triage", timeout_seconds=args.lock_timeout_seconds):
                selector = args.arguments[0] if args.arguments else "all"
                directories = resolve_job_directories(registry_dir, selector)
                counts = {"high": 0, "medium": 0, "low": 0, "skip_model": 0}
                for offset in range(0, len(directories), STORE_BATCH_SIZE):
                    batch = directories[offset:offset + STORE_BATCH_SIZE]
                    with op.vacancy_batch(registry_dir, directories=batch):
                        for directory in batch:
                            result = write_triage(directory, policy=selection_policy)
                            counts[str(result["confidence"])] += 1
                            counts["skip_model"] += int(bool(result["skip_model"]))
            print(json.dumps({"triaged": len(directories), **counts}, indent=2, sort_keys=True))
            return 0
        except (Exception, WorkflowLockError) as exc:
            print(f"Triage error: {exc}", file=sys.stderr)
            return 1

    if target == "lint-application":
        return _run_application_lint(args, registry_dir, project_root)

    if target == "validate-application":
        if (
            len(args.arguments) != 1
            or not args.input
            or args.profile
            or args.workflow
            or args.model_profile
            or args.force
            or args.json
            or args.pack
        ):
            print(
                "Usage: python run.py validate-application "
                "<job-directory|vacancy-id> --input <draft-directory> "
                "[--document cv|cover-letter|analysis|interview-preparation]",
                file=sys.stderr,
            )
            return 2
        try:
            context = load_preparation_context(project_root)
            directories = resolve_job_directories(registry_dir, args.arguments[0])
            if len(directories) != 1:
                raise ValueError("validate-application requires exactly one vacancy")
            directory = directories[0]
            draft_directory = _preparation_draft_directory(
                args.input,
                directory,
                selection_size=1,
                document=args.document,
            )
            lint = lint_application_draft(
                directory, draft_directory, document=args.document,
                vacancy_text=op.read_text(directory / "job.md"),
                context=context,
            )
            failures = []
            if not lint["ok"]:
                failures.append("draft lint failed: " + "; ".join(
                    item["code"] for item in lint["diagnostics"]
                ))
            try:
                validate_application_draft(
                    directory,
                    draft_directory,
                    document=args.document,
                    context=context,
                )
            except Exception as exc:
                failures.append(str(exc))
            if failures:
                raise ValueError("; ".join(failures))
        except Exception as exc:
            print(f"Application draft validation failed: {exc}", file=sys.stderr)
            return 1
        print(f"Application draft valid: {directory.name}")
        return 0

    if target == "usage":
        return _run_usage(args, project_root, registry_dir)

    if target == "reindex":
        if args.arguments or args.force or args.profile or args.input or args.workflow or args.model_profile:
            print("Usage: python run.py reindex", file=sys.stderr)
            return 2
        try:
            with workflow_lock(op.project_root(registry_dir) or registry_dir.parent, "registry:reindex", timeout_seconds=args.lock_timeout_seconds):
                changed = Registry(registry_dir).regenerate_index()
        except Exception as exc:
            print(f"Index error: {exc}", file=sys.stderr)
            return 1
        print("Index regenerated." if changed else "Index already current.")
        return 0

    if target == "top":
        if args.force or args.profile or args.input or args.workflow or args.model_profile:
            print("Usage: python run.py top [limit]", file=sys.stderr)
            return 2
        try:
            limit = _top_limit(args.arguments)
            rows = _top_vacancies(registry_dir, limit=limit)
        except Exception as exc:
            print(f"Top vacancies error: {exc}", file=sys.stderr)
            return 1
        if not rows:
            print("Top vacancies: no analyzed active vacancies.")
            return 0
        print(f"Top vacancies: {len(rows)}")
        for index, row in enumerate(rows, start=1):
            print(
                f"{index}. {row['score']}/100 "
                f"{row['company']} — {row['title']} "
                f"({row['recommendation']}, {row['directory']})"
            )
            if row["url"]:
                print(f"   {row['url']}")
        return 0

    if target == "api":
        return _run_api(args, project_root, sources_dir, registry_dir, env_path)

    if target == "doctor":
        return _run_doctor(args, project_root, sources_dir, registry_dir, env_path)

    try:
        config = load_env(env_path)
    except Exception as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    if target == "analyze":
        return _run_analysis(args, config, project_root, registry_dir)
    if target == "analyze-batch":
        return _run_analysis_batch(args, config, project_root, registry_dir)
    if target == "prepare-preflight":
        return _run_preparation_preflight(args, config, project_root, registry_dir)
    if target == "prepare":
        return _run_preparation(args, config, project_root, registry_dir)
    if target == "pending":
        return _run_pending(args, config, project_root, registry_dir)

    if args.force or args.profile or args.input or args.workflow or args.model_profile or args.limit or args.json:
        print(
            "--force, --profile, --input, --workflow, --model-profile, --limit, and --json are only valid "
            "with supported targets.",
            file=sys.stderr,
        )
        return 2
    try:
        collection_limit = _collection_limit(args.collection_limit, config)
        selection_policy = load_selection_policy(project_root / "config/selection-policy.yaml")
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    if target == "ashby" and args.arguments[:1] == ["discover"]:
        if len(args.arguments) == 1:
            print("Ashby discovery needs at least one board name or jobs.ashbyhq.com URL.", file=sys.stderr)
            return 2
        try:
            from discovery.ashby.discovery import discover_boards

            return discover_boards(
                args.arguments[1:],
                config,
                sources_dir / "ashby" / "config.yaml",
            )
        except Exception as exc:
            print(f"Ashby discovery error: {exc}", file=sys.stderr)
            return 1

    try:
        collectors = discover_collectors(sources_dir, config)
    except Exception as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    if args.arguments:
        print(f"Unexpected arguments for '{args.target}': {' '.join(args.arguments)}", file=sys.stderr)
        return 2

    if target == "list":
        if collectors:
            print("Available collectors:")
            for name in sorted(collectors):
                print(f"  {name}")
        else:
            print("No collectors found.")
        return 0

    registry = Registry(registry_dir, cache_entries=True)
    rejected_registry = RejectedRegistry(registry_dir, cache_entries=True)
    try:
        company_retry_rules = load_retry_rules(registry_dir)
    except ValueError as exc:
        print(f"Profile policy error: {exc}", file=sys.stderr)
        return 2
    api_usage = ApiUsageLog(registry_dir / "source-api-usage.yaml")
    run_started_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    if target == "all":
        selected: Iterable[tuple[str, Collector]] = sorted(collectors.items())
    elif target in collectors:
        selected = [(target, collectors[target])]
    else:
        available = ", ".join(sorted(collectors)) or "none"
        print(f"Unknown collector '{args.target}'. Available: {available}", file=sys.stderr)
        return 2

    # Fetching is deliberately outside the writer/workflow lease. Source APIs can be
    # slow or unavailable without blocking deterministic mutation work by another run.
    collected = _collect_selected_jobs(
        selected,
        limit=collection_limit,
        error_log_dir=registry_dir,
    )
    source_failed = any(summary.errors > 0 for _, summary, _ in collected)
    sources_total = sum(summary.sources_total for _, summary, _ in collected)
    sources_failed = sum(summary.sources_failed for _, summary, _ in collected)
    all_sources_failed = sources_total > 0 and sources_failed == sources_total
    persistence_failed = False
    persistence_started_at = time.monotonic()
    persistence_status = "failed"
    print(
        json.dumps(
            {
                "event": "collection.store.started",
                "jobs": sum(len(jobs) for _, _, jobs in collected),
                "sources": len(collected),
            },
            sort_keys=True,
        ),
        file=sys.stderr,
        flush=True,
    )
    try:
        with workflow_lock(op.project_root(registry_dir) or registry_dir.parent, f"collection:{target}", timeout_seconds=args.lock_timeout_seconds):
            print(
                json.dumps(
                    {
                        "event": "collection.store.lock_acquired",
                        "wait_ms": round((time.monotonic() - persistence_started_at) * 1000),
                    },
                    sort_keys=True,
                ),
                file=sys.stderr,
                flush=True,
            )
            stored_summaries: list[CollectorSummary] = []
            for name, summary, jobs in collected:
                source_error_count = summary.errors
                summary = _store_collected_jobs(
                    name,
                    summary,
                    jobs,
                    registry,
                    rejected_registry,
                    company_retry_rules=company_retry_rules,
                    selection_policy=selection_policy,
                )
                _print_summary(summary)
                stored_summaries.append(summary)
                persistence_failed = persistence_failed or summary.errors > source_error_count
            usage_started_at = time.monotonic()
            print(
                json.dumps(
                    {
                        "event": "collection.api_usage.started",
                        "sources": len(stored_summaries),
                    },
                    sort_keys=True,
                ),
                file=sys.stderr,
                flush=True,
            )
            try:
                api_usage.record_many(stored_summaries, run_started_at=run_started_at)
            except StorageError:
                raise
            except Exception as exc:
                print(f"API usage log error: {exc}", file=sys.stderr)
                raise
            finally:
                print(
                    json.dumps(
                        {
                            "elapsed_ms": round((time.monotonic() - usage_started_at) * 1000),
                            "event": "collection.api_usage.finished",
                        },
                        sort_keys=True,
                    ),
                    file=sys.stderr,
                    flush=True,
                )
            registry.regenerate_index()
            persistence_status = "partial" if persistence_failed else "completed"
    except (Exception, WorkflowLockError) as exc:
        print(f"Collection error: {exc}", file=sys.stderr)
        return 1
    finally:
        print(
            json.dumps(
                {
                    "elapsed_ms": round((time.monotonic() - persistence_started_at) * 1000),
                    "event": "collection.store.finished",
                    "status": persistence_status,
                },
                sort_keys=True,
            ),
            file=sys.stderr,
            flush=True,
        )
    if persistence_failed:
        return 1
    if all_sources_failed:
        print(
            f"Collection failed: all {sources_total} selected sources failed",
            file=sys.stderr,
        )
        return 1
    if args.collection_summary is not None:
        counts = {
            "created": sum(summary.created for summary in stored_summaries),
            "rejected": sum(summary.rejected for summary in stored_summaries),
        }
        try:
            args.collection_summary.write_text(json.dumps(counts) + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"Collection summary error: {exc}", file=sys.stderr)
            return 1
    return COLLECTION_SOURCE_FAILURE_EXIT if source_failed else 0


def _run_collector(
    name: str,
    collector: Collector,
    registry: Registry,
    rejected_registry: RejectedRegistry,
    *,
    limit: int | None,
    company_retry_rules=(),
    selection_policy: SelectionPolicy | None = None,
) -> CollectorSummary:
    selection_policy = selection_policy if selection_policy is not None else load_selection_policy(DEFAULT_SELECTION_POLICY_PATH)
    summary, jobs = _fetch_collector_jobs(name, collector, limit=limit)
    return _store_collected_jobs(
        name,
        summary,
        jobs,
        registry,
        rejected_registry,
        company_retry_rules=company_retry_rules,
        selection_policy=selection_policy,
    )


def _collect_selected_jobs(
    selected: Iterable[tuple[str, Collector]],
    *,
    limit: int | None,
    error_log_dir: Path | None = None,
) -> list[tuple[str, CollectorSummary, list[NormalizedJob]]]:
    collector_items = list(selected)
    if len(collector_items) <= 1:
        return [
            (name, *(_fetch_collector_jobs(name, collector, limit=limit, error_log_dir=error_log_dir)))
            for name, collector in collector_items
        ]

    results: dict[str, tuple[CollectorSummary, list[NormalizedJob]]] = {}
    with ThreadPoolExecutor(max_workers=len(collector_items)) as executor:
        futures = {
            executor.submit(_fetch_collector_jobs, name, collector, limit=limit, error_log_dir=error_log_dir): name
            for name, collector in collector_items
        }
        for future in as_completed(futures):
            name = futures[future]
            results[name] = future.result()
    return [(name, *results[name]) for name, _ in collector_items]


def _fetch_collector_jobs(
    name: str,
    collector: Collector,
    *,
    limit: int | None,
    error_log_dir: Path | None = None,
) -> tuple[CollectorSummary, list[NormalizedJob]]:
    summary = CollectorSummary(source=name)
    jobs: list[NormalizedJob] = []
    started_at = time.monotonic()
    print(
        json.dumps({"event": "collector.fetch.started", "source": name}, sort_keys=True),
        file=sys.stderr,
        flush=True,
    )
    try:
        try:
            for job in collector.fetch():
                if limit is not None and summary.fetched >= limit:
                    summary.limit_reached = True
                    break
                summary.fetched += 1
                jobs.append(job)
        except Exception as exc:
            summary.errors += 1
            print(f"{name}: collection failed: {exc}", file=sys.stderr)
            if name == "cleanjobdata" and error_log_dir is not None:
                error_log_dir.mkdir(parents=True, exist_ok=True)
                (error_log_dir / "cleanjobdata-latest-error.txt").write_text(
                    f"{type(exc).__name__}: {exc}\n", encoding="utf-8"
                )
        collector_errors = getattr(collector, "errors", 0)
        if isinstance(collector_errors, int) and collector_errors > 0:
            summary.errors += collector_errors
        sources_total = getattr(collector, "sources_total", 1)
        if isinstance(sources_total, int) and not isinstance(sources_total, bool) and sources_total >= 0:
            summary.sources_total = sources_total
        sources_failed = getattr(collector, "sources_failed", None)
        if isinstance(sources_failed, int) and not isinstance(sources_failed, bool):
            summary.sources_failed = max(0, min(sources_failed, summary.sources_total))
        elif summary.errors > 0 and summary.fetched == 0:
            summary.sources_failed = summary.sources_total
        requests = getattr(collector, "api_requests", 0)
        if isinstance(requests, int) and requests > 0:
            summary.api_requests = requests
        return summary, jobs
    finally:
        print(
            json.dumps(
                {
                    "api_requests": summary.api_requests,
                    "elapsed_ms": round((time.monotonic() - started_at) * 1000),
                    "errors": summary.errors,
                    "event": "collector.fetch.finished",
                    "fetched": summary.fetched,
                    "source": name,
                    "sources_failed": summary.sources_failed,
                    "sources_total": summary.sources_total,
                },
                sort_keys=True,
            ),
            file=sys.stderr,
            flush=True,
        )


def _store_collected_jobs(
    name: str,
    summary: CollectorSummary,
    jobs: Sequence[NormalizedJob],
    registry: Registry,
    rejected_registry: RejectedRegistry,
    *,
    company_retry_rules=(),
    selection_policy: SelectionPolicy | None = None,
) -> CollectorSummary:
    selection_policy = selection_policy if selection_policy is not None else load_selection_policy(DEFAULT_SELECTION_POLICY_PATH)
    started_at = time.monotonic()
    errors_before = summary.errors
    completed = False
    print(
        json.dumps(
            {
                "event": "collector.store.started",
                "jobs": len(jobs),
                "source": name,
            },
            sort_keys=True,
        ),
        file=sys.stderr,
        flush=True,
    )
    try:
        for offset in range(0, len(jobs), STORE_BATCH_SIZE):
            batch = []
            for job in jobs[offset:offset + STORE_BATCH_SIZE]:
                try:
                    job.validate()
                    batch.append(job)
                except Exception as exc:
                    summary.errors += 1
                    print(f"{name}: invalid source row: {exc}", file=sys.stderr)
            outcomes = []
            with op.vacancy_batch(registry.root, jobs=batch) as store:
                for job in batch:
                    job_started_at = time.monotonic()
                    outcome = "failed"
                    try:
                        with op.vacancy_batch_item(store):
                            rejection = prefilter_job(job, company_retry_rules=company_retry_rules, policy=selection_policy)
                            if rejection is not None:
                                rejected_registry.upsert(job, rejection)
                                outcome = "rejected"
                            else:
                                outcome = registry.upsert(job).status
                        outcomes.append(outcome)
                    except StorageError:
                        # Storage failures abort the entire transaction and remain fatal.
                        raise
                    except Exception as exc:
                        summary.errors += 1
                        outcome = "error"
                        print(f"{name}: failed to store {job.source_job_id}: {exc}", file=sys.stderr)
                    finally:
                        job_elapsed_ms = round((time.monotonic() - job_started_at) * 1000)
                        if job_elapsed_ms >= SLOW_STORE_JOB_MS:
                            print(json.dumps({"elapsed_ms": job_elapsed_ms,
                                              "event": "collector.store.slow_job", "outcome": outcome,
                                              "source": name, "source_job_id": job.source_job_id}, sort_keys=True),
                                  file=sys.stderr, flush=True)
            # Report only committed outcomes; a failed bulk write records no successes.
            for outcome in outcomes:
                summary.record(outcome)
            print(json.dumps({"elapsed_ms": round((time.monotonic() - started_at) * 1000),
                              "event": "collector.store.progress", "processed": min(offset + STORE_BATCH_SIZE, len(jobs)),
                              "source": name, "total": len(jobs)}, sort_keys=True),
                  file=sys.stderr, flush=True)
        completed = True
        return summary
    finally:
        status = (
            "failed"
            if not completed
            else "partial"
            if summary.errors > errors_before
            else "completed"
        )
        print(
            json.dumps(
                {
                    "created": summary.created,
                    "elapsed_ms": round((time.monotonic() - started_at) * 1000),
                    "errors": summary.errors - errors_before,
                    "event": "collector.store.finished",
                    "merged": summary.merged,
                    "rejected": summary.rejected,
                    "source": name,
                    "status": status,
                    "unchanged": summary.unchanged,
                    "updated": summary.updated,
                },
                sort_keys=True,
            ),
            file=sys.stderr,
            flush=True,
        )


def _collection_limit(cli_limit: int | None, config: dict[str, str]) -> int | None:
    raw = cli_limit if cli_limit is not None else config.get("JOBINTEL_COLLECTION_LIMIT", "100")
    if raw in (None, ""):
        return 100
    try:
        limit = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("JOBINTEL_COLLECTION_LIMIT must be a positive integer or 0 for unlimited") from exc
    if limit < 0:
        raise ValueError("JOBINTEL_COLLECTION_LIMIT must be a positive integer or 0 for unlimited")
    return None if limit == 0 else limit


def _print_summary(summary: CollectorSummary) -> None:
    print(f"Source: {summary.source}")
    print(f"Fetched: {summary.fetched}")
    print(f"Created: {summary.created}")
    print(f"Updated: {summary.updated}")
    print(f"Duplicates merged: {summary.merged}")
    print(f"Unchanged: {summary.unchanged}")
    print(f"Rejected: {summary.rejected}")
    print(f"Errors: {summary.errors}")
    print(f"API requests: {summary.api_requests}")
    if summary.limit_reached:
        print(f"Limit reached: {summary.limit_reached}")


def _top_limit(arguments: list[str]) -> int:
    if len(arguments) > 1:
        raise ValueError("usage: python run.py top [limit]")
    if not arguments:
        return 20
    try:
        limit = int(arguments[0])
    except ValueError as exc:
        raise ValueError("top limit must be a positive integer") from exc
    if limit <= 0:
        raise ValueError("top limit must be a positive integer")
    return limit


def _top_vacancies(registry_dir: Path, *, limit: int = 5) -> list[dict[str, Any]]:
    from .workflow_api import top_vacancies

    return top_vacancies(registry_dir, limit=limit)


def _read_yaml_file(path: Path, label: str) -> dict[str, Any]:
    try:
        loaded = yaml.safe_load(op.read_text(path))
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"cannot read {label} {path}: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ValueError(f"{label} must be a YAML mapping: {path}")
    return loaded


def _manual_job_from_payload(payload: dict[str, Any]) -> NormalizedJob:
    source_url = _required_manual_text(payload, "source_url")
    title = _required_manual_text(payload, "title")
    company = _required_manual_text(payload, "company")
    description = _required_manual_text(payload, "description")
    source_job_id = _optional_manual_text(payload.get("source_job_id")) or _manual_source_job_id(source_url)
    source_metadata: dict[str, Any] = {}
    for key in ("source_name", "source_notes", "apply_url", "contact", "extraction_notes"):
        value = _optional_manual_text(payload.get(key))
        if value is not None:
            source_metadata[key] = value
    job = NormalizedJob(
        source="manual",
        source_job_id=source_job_id,
        source_url=source_url,
        title=title,
        company=company,
        description=description,
        company_url=_optional_manual_text(payload.get("company_url")),
        location=_optional_manual_text(payload.get("location")),
        remote=_optional_manual_bool(payload.get("remote")),
        employment_type=_optional_manual_text(payload.get("employment_type")),
        published_at=_optional_manual_text(payload.get("published_at")),
        company_description=_optional_manual_text(payload.get("company_description")),
        source_metadata=source_metadata,
        analysis_priority=_manual_priority(payload.get("analysis_priority")),
    )
    job.validate()
    return job


def _required_manual_text(payload: dict[str, Any], field: str) -> str:
    value = _optional_manual_text(payload.get(field))
    if value is None:
        raise ValueError(f"manual job draft missing required field: {field}")
    return value


def _optional_manual_text(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("manual job text fields must be strings")
    cleaned = value.strip()
    return cleaned or None


def _optional_manual_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    raise ValueError("manual job remote must be true, false, or omitted")


def _manual_priority(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("manual job analysis_priority must be an integer from 0 to 100")
    if not 0 <= value <= 100:
        raise ValueError("manual job analysis_priority must be an integer from 0 to 100")
    return value


def _manual_source_job_id(source_url: str) -> str:
    digest = hashlib.sha256(source_url.encode("utf-8")).hexdigest()[:16]
    return f"manual-{digest}"


def _run_api(
    args: argparse.Namespace,
    project_root: Path,
    sources_dir: Path,
    registry_dir: Path,
    env_path: Path,
) -> int:
    if args.force or args.input or args.model_profile:
        print("--force, --input, and --model-profile are not valid with api", file=sys.stderr)
        return 2
    if not args.json:
        print("api commands require --json", file=sys.stderr)
        return 2
    if not args.arguments:
        print(
            "Usage: python run.py api <workflow-report|workflow-summary|workflow-limits|source-usage|"
            "codex-usage|catalog-vacancies|queues> --json",
            file=sys.stderr,
        )
        return 2

    try:
        config = load_env(env_path)
    except Exception:
        config = {}
    try:
        profile_paths = _profile_paths(args.profile, config, project_root, registry_dir)
        try:
            collection_limit = _collection_limit(args.collection_limit, config)
        except ValueError:
            collection_limit = 100
        from .workflow_api import (
            catalog_vacancies,
            codex_usage,
            queue_response,
            source_usage,
            workflow_limits,
            workflow_report,
            workflow_summary,
        )

        command = args.arguments[0].replace("_", "-").casefold()
        if command == "workflow-report":
            payload = workflow_report(
                project_root,
                registry_dir,
                config,
                profile_paths,
                collection_limit,
                top_limit=20,
                queue_limit=args.limit,
            )
        elif command == "workflow-summary":
            payload = workflow_summary(project_root, registry_dir, config, profile_paths)
        elif command == "workflow-limits":
            payload = workflow_limits(project_root, collection_limit)
        elif command == "source-usage":
            payload = source_usage(registry_dir)
        elif command == "codex-usage":
            payload = codex_usage(registry_dir)
        elif command == "catalog-vacancies":
            payload = catalog_vacancies(registry_dir)
        elif command == "queues":
            if len(args.arguments) != 2:
                raise ValueError("api queues requires one workflow: analyze or prepare")
            workflow = args.arguments[1].replace("_", "-")
            payload = queue_response(
                workflow,
                project_root,
                registry_dir,
                profile_paths,
                limit=args.limit,
            )
        else:
            raise ValueError(f"unknown api command: {args.arguments[0]}")
    except Exception as exc:
        print(f"API command failed: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


def _run_analysis(
    args: argparse.Namespace,
    config: dict[str, str],
    project_root: Path,
    registry_dir: Path,
) -> int:
    try:
        context = current_matching_context(project_root)
        with workflow_lock(op.project_root(registry_dir) or registry_dir.parent, "analysis:single", timeout_seconds=args.lock_timeout_seconds):
            return _run_analysis_locked(args, config, project_root, registry_dir, context)
    except (ValueError, OSError, WorkflowLockError) as exc:
        print(f"Analysis failed: {exc}", file=sys.stderr)
        return 1


def _run_analysis_locked(
    args: argparse.Namespace,
    config: dict[str, str],
    project_root: Path,
    registry_dir: Path,
    context: MatchingContext,
) -> int:
    if len(args.arguments) != 1 or args.arguments[0].casefold() == "all":
        print(
            "Usage: python run.py analyze <job-directory|vacancy-id> --input <draft.yaml> "
            "--workflow analyze [--force]",
            file=sys.stderr,
        )
        return 2
    if bool(args.input) == bool(args.pack) or not args.workflow:
        print("analyze requires exactly one of --input or --pack and --workflow analyze", file=sys.stderr)
        return 2

    try:
        policy, model_label = _selected_workflow(
            args.workflow, project_root, {"analyze"}, args.model_profile
        )
        profile_paths = _profile_paths(args.profile, config, project_root, registry_dir)
        client = CodexMatchDraftClient(args.input or Path("unused-match.yaml"), model=model_label, context=context)
        analyzer = MatchAnalyzer(registry_dir, profile_paths, client, allowed_models=policy.approved_analysis_model_labels(), context=context)
        directories = analyzer.resolve(args.arguments[0])
        if len(directories) != 1:
            raise ValueError("analyze publishes exactly one Codex draft at a time")
        if args.pack:
            pack = build_analysis_pack(registry_dir, profile_paths, directories=directories, limit=1,
                                       model=model_label, allowed_models=policy.approved_analysis_model_labels(),
                                       context=context, force=args.force)
            dump_analysis_pack(pack, args.pack.resolve())
            print(f"Analysis pack: {args.pack.resolve()} ({len(pack.items)} vacancies)")
            return 0
        pack = load_analysis_pack(args.input, context=context)
        if len(pack["items"]) != 1 or pack["items"][0]["directory"] != directories[0].name:
            raise ValueError("single analysis draft must be sealed to exactly the selected vacancy")
        results = pack.get("results")
        if not isinstance(results, dict):
            raise ValueError("single analysis draft requires a results mapping in its sealed pack")
    except Exception as exc:
        print(f"Analysis configuration error: {exc}", file=sys.stderr)
        return 2

    try:
        summary = publish_analysis_batch(pack, results, analyzer, force=args.force)
    except Exception as exc:
        print(f"{directories[0].name}: analysis failed: {exc}", file=sys.stderr)
        return 1

    try:
        Registry(registry_dir).regenerate_index()
    except Exception as exc:
        print(f"Index error: {exc}", file=sys.stderr)
        return 1

    print(f"Selected: {summary.selected}")
    print(f"Analyzed: {summary.analyzed}")
    print(f"Skipped unchanged: {summary.skipped}")
    print(f"Errors: {summary.errors}")
    return 1 if summary.errors else 0


def _run_analysis_batch(
    args: argparse.Namespace,
    config: dict[str, str],
    project_root: Path,
    registry_dir: Path,
) -> int:
    if args.arguments == ["recover"] and not args.input:
        return _recover_analysis_batch(args, project_root, registry_dir)
    if args.arguments or not args.input or not args.workflow or args.workflow.replace("-", "_") != "analyze":
        print(
            "Usage: python run.py analyze-batch --input <batch.yaml> --workflow analyze "
            "or python run.py analyze-batch recover",
            file=sys.stderr,
        )
        return 2
    try:
        context = current_matching_context(project_root)
        with workflow_lock(op.project_root(registry_dir) or registry_dir.parent, "analysis:batch-publish", timeout_seconds=args.lock_timeout_seconds):
            policy, model_label = _selected_workflow(
                args.workflow, project_root, {"analyze"}, args.model_profile
            )
            pack = load_analysis_pack(args.input, context=context)
            results = pack.get("results")
            if not isinstance(results, dict):
                raise ValueError("batch input must contain a results mapping keyed by directory")
            profile_paths = _profile_paths(args.profile, config, project_root, registry_dir)
            analyzer = MatchAnalyzer(
                registry_dir,
                profile_paths,
                CodexMatchDraftClient(project_root / ".codex-work" / "unused-match.yaml", model=model_label),
                allowed_models=policy.approved_analysis_model_labels(),
                context=context,
            )
            store = op.get_store(registry_dir)
            if store is None:
                notification = build_analysis_notification(pack, results, minimum_score=policy.prepare_min_score)
                summary = publish_analysis_batch(pack, results, analyzer)
                outbox_path = enqueue_notification(project_root, notification) if notification is not None else None
            else:
                from .analysis_publication import materialize_analysis_publication, save_analysis_publication

                summary, publication = save_analysis_publication(
                    store, pack, results, analyzer, minimum_score=policy.prepare_min_score,
                )
                if publication is not None and not summary.analyzed:
                    raise ValueError("batch is already saved; run analyze-batch recover in a clean worktree")
                outbox_path = materialize_analysis_publication(
                    store, publication, project_root, registry_dir,
                ) if publication is not None else None
            Registry(registry_dir).regenerate_index()
    except Exception as exc:
        print(f"Batch analysis failed: {exc}", file=sys.stderr)
        return 1
    print(f"Selected: {summary.selected}")
    print(f"Analyzed: {summary.analyzed}")
    print(f"Skipped unchanged: {summary.skipped}")
    print(f"Telegram outbox: {outbox_path if outbox_path is not None else 'no eligible vacancies'}")
    print("Errors: 0")
    return 0


def _recover_analysis_batch(args: argparse.Namespace, project_root: Path, registry_dir: Path) -> int:
    from .analysis_publication import (
        pending_analysis_publications,
        reconcile_analysis_publications,
        verified_analysis_remote_revision,
    )

    try:
        store = op.get_store(registry_dir)
        if store is None or not pending_analysis_publications(store):
            print(json.dumps({"restored": 0, "confirmed": 0}))
            return 0
        revision = verified_analysis_remote_revision(project_root)
        with workflow_lock(project_root, "analysis:recover", timeout_seconds=args.lock_timeout_seconds):
            restored, confirmed = reconcile_analysis_publications(store, project_root, registry_dir, revision)
            if restored:
                Registry(registry_dir).regenerate_index()
    except Exception as exc:
        print(f"Analysis publication recovery failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"restored": restored, "confirmed": confirmed, "published_revision": revision}))
    return 0


def _run_usage(args: argparse.Namespace, project_root: Path, registry_dir: Path) -> int:
    if len(args.arguments) != 1 or args.arguments[0] not in {"record", "summary"}:
        print("Usage: python run.py usage record --workflow <name> --model <label> [usage fields]", file=sys.stderr)
        return 2
    if args.arguments[0] == "summary":
        from .workflow_api import codex_usage

        print(json.dumps(codex_usage(registry_dir), ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if args.model_profile:
        print("usage record accepts --model directly; --model-profile is not valid here", file=sys.stderr)
        return 2
    if not args.workflow or not args.model:
        print("usage record requires --workflow and --model", file=sys.stderr)
        return 2
    try:
        with workflow_lock(op.project_root(registry_dir) or registry_dir.parent, "usage:record", timeout_seconds=args.lock_timeout_seconds):
            run = CodexUsageLog(registry_dir / "codex-usage.yaml").record(
                workflow=args.workflow,
                model=args.model,
                run_id=args.run_id,
                input_tokens=args.input_tokens,
                output_tokens=args.output_tokens,
                total_tokens=args.total_tokens,
                credits=args.credits,
                measurement=args.measurement,
                note=args.note,
            )
    except Exception as exc:
        print(f"Usage record error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(run, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


def _run_workflow_lock(args: argparse.Namespace, project_root: Path) -> int:
    if not args.arguments or args.arguments[0] not in {"acquire", "release", "status"}:
        print(
            "Usage: python run.py workflow-lock <acquire owner|release|status> "
            "[--lock-token-file <path>] [--lock-timeout-seconds <seconds>]",
            file=sys.stderr,
        )
        return 2
    command = args.arguments[0]
    if command == "status":
        if len(args.arguments) != 1:
            print("Usage: python run.py workflow-lock status", file=sys.stderr)
            return 2
        print(json.dumps(workflow_lock_status(project_root), indent=2, sort_keys=True))
        return 0
    if command == "acquire":
        if len(args.arguments) != 2:
            print("Usage: python run.py workflow-lock acquire <owner>", file=sys.stderr)
            return 2
        try:
            lease = acquire_workflow_lock(
                project_root,
                args.arguments[1],
                timeout_seconds=args.lock_timeout_seconds,
            )
        except WorkflowLockError as exc:
            print(f"Workflow lock error: {exc}", file=sys.stderr)
            return 1
        if args.lock_token_file:
            args.lock_token_file.parent.mkdir(parents=True, exist_ok=True)
            args.lock_token_file.write_text(lease.token + "\n", encoding="utf-8")
        print(
            json.dumps(
                {
                    "locked": True,
                    "owner": lease.owner,
                    "path": str(lease.path),
                    "token_env": LOCK_ENV_TOKEN,
                    "token_file": str(args.lock_token_file) if args.lock_token_file else None,
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if len(args.arguments) != 1:
        print("Usage: python run.py workflow-lock release", file=sys.stderr)
        return 2
    token = os.environ.get(LOCK_ENV_TOKEN, "").strip()
    if args.lock_token_file and op.exists(args.lock_token_file):
        token = op.read_text(args.lock_token_file).strip()
    if not token:
        print(
            f"Workflow lock error: missing lock token; set {LOCK_ENV_TOKEN} or pass --lock-token-file",
            file=sys.stderr,
        )
        return 2
    try:
        release_workflow_lock(project_root, token)
    except WorkflowLockError as exc:
        print(f"Workflow lock error: {exc}", file=sys.stderr)
        return 1
    if args.lock_token_file and args.lock_token_file.exists():
        args.lock_token_file.unlink()
    print(json.dumps({"locked": False}, indent=2, sort_keys=True))
    return 0


def _profile_paths(
    cli_paths: list[Path] | None,
    config: dict[str, str],
    project_root: Path,
    registry_dir: Path,
) -> list[Path]:
    if cli_paths:
        return [path.resolve() for path in cli_paths]
    configured = config.get("CANDIDATE_PROFILE_PATHS", "").strip()
    if configured:
        paths = [Path(value.strip()) for value in configured.split(os.pathsep) if value.strip()]
        return [(path if path.is_absolute() else project_root / path).resolve() for path in paths]
    candidate_dir = registry_dir / "candidate"
    compact = candidate_dir / "match-profile.md"
    if op.exists(compact):
        paths = [compact.resolve()]
    else:
        paths = [
            (candidate_dir / "linkedin-profile.md").resolve(),
            (candidate_dir / "backend-engineer-cv.md").resolve(),
        ]
    paths.extend(path.resolve() for path in sorted(candidate_dir.glob("user-confirmed-*.md")))
    return paths


def _preparation_profile_paths(
    cli_paths: list[Path] | None,
    config: dict[str, str],
    project_root: Path,
    registry_dir: Path,
    context: PreparationContext,
) -> list[Path]:
    if cli_paths or config.get("CANDIDATE_PROFILE_PATHS", "").strip():
        paths = _profile_paths(cli_paths, config, project_root, registry_dir)
    else:
        paths = list(context.profile_paths)
    for path in paths:
        context.source_path(context.relative(path))
    return paths


def _run_preparation(
    args: argparse.Namespace,
    config: dict[str, str],
    project_root: Path,
    registry_dir: Path,
) -> int:
    try:
        context = current_matching_context(project_root)
        with workflow_lock(op.project_root(registry_dir) or registry_dir.parent, "preparation:batch", timeout_seconds=args.lock_timeout_seconds):
            return _run_preparation_locked(args, config, project_root, registry_dir, matching_context=context)
    except (ValueError, OSError, WorkflowLockError) as exc:
        print(f"Preparation failed: {exc}", file=sys.stderr)
        return 1


def _run_application_lint(args: argparse.Namespace, registry_dir: Path, project_root: Path) -> int:
    """Report cheap, deterministic draft defects before the combined validator."""
    if (
        len(args.arguments) != 1
        or not args.input
        or args.profile
        or args.workflow
        or args.model_profile
        or args.force
        or args.pack
    ):
        print(
            "Usage: python run.py lint-application <job-directory|vacancy-id> "
            "--input <draft-directory> [--document cv|cover-letter|analysis|interview-preparation]",
            file=sys.stderr,
        )
        return 2
    try:
        context = load_preparation_context(project_root)
        directories = resolve_job_directories(registry_dir, args.arguments[0])
        if len(directories) != 1:
            raise ValueError("lint-application requires exactly one vacancy")
        directory = directories[0]
        draft_directory = _preparation_draft_directory(
            args.input, directory, selection_size=1, document=args.document
        )
        report = lint_application_draft(
            directory,
            draft_directory,
            document=args.document,
            vacancy_text=op.read_text(directory / "job.md"),
            context=context,
        )
    except Exception as exc:
        print(json.dumps({"ok": False, "diagnostics": [{"code": "LINT_ERROR", "message": str(exc)}]}, ensure_ascii=False))
        return 1
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report["ok"] else 1


def _run_preparation_preflight(
    args: argparse.Namespace,
    config: dict[str, str],
    project_root: Path,
    registry_dir: Path,
) -> int:
    """Fail closed before an editor receives a selected preparation batch."""
    if not args.arguments or args.input or args.force or not args.workflow:
        print(
            "Usage: python run.py prepare-preflight <job-directory|vacancy-id> "
            "[<job-directory|vacancy-id> ...] --workflow prepare "
            "[--model-profile <profile>] [--document <document>]",
            file=sys.stderr,
        )
        return 2
    try:
        report = _preflight_preparation(
            args, config, project_root, registry_dir, verify_environment=True
        )
    except Exception as exc:
        print(json.dumps({"ok": False, "errors": [str(exc)], "vacancies": []}, ensure_ascii=False))
        return 2
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


def _preflight_preparation(
    args: argparse.Namespace,
    config: dict[str, str],
    project_root: Path,
    registry_dir: Path,
    *,
    verify_environment: bool = False,
    matching_context: MatchingContext | None = None,
) -> dict[str, Any]:
    """Resolve and verify a batch without mutating vacancy or package state.

    This is shared by the explicit command and the publisher.  MongoDB fields are
    read through the storage bridge and then materialised solely under
    ``.codex-work``.  A report is intentionally complete so a caller does not need
    to start drafting to discover a rejected or stale vacancy.
    """
    if not args.arguments:
        raise ValueError("preparation requires at least one explicit vacancy selector")
    context = load_preparation_context(project_root)
    matching_context = matching_context if matching_context is not None else current_matching_context(project_root)
    policy, model_label = _selected_workflow(
        args.workflow, project_root, {"prepare"}, args.model_profile
    )
    if getattr(args, "allow_low_score_cv_refresh", False) and args.document != "cv":
        raise ValueError("--allow-low-score-cv-refresh requires --document cv")
    if getattr(args, "bypass_hard_rejection_cv_refresh", False) and args.document != "cv":
        raise ValueError("--bypass-hard-rejection-cv-refresh requires --document cv")

    preparation_profiles = _preparation_profile_paths(
        args.profile, config, project_root, registry_dir, context
    )
    directories = _resolve_explicit_preparation_directories(
        registry_dir, args.arguments, limit=policy.prepare_batch_size
    )

    store = op.get_store(registry_dir)
    backend = "yaml"
    if store is None:
        if verify_environment:
            raise ValueError(
                "storage doctor did not confirm MongoDB availability; "
                "preparation preflight cannot use frozen YAML data"
            )
    else:
        backend = "mongodb"
        hello = store.client.admin.command("hello")
        if not hello.get("setName"):
            raise ValueError("storage adapter is unavailable: MongoDB must be a replica set")
        schema = store.get("storage_schema", "operational")
        if not schema or schema.get("schema_version") != 1:
            raise ValueError("storage adapter is unavailable: MongoDB storage schema is missing or incompatible")

    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    for directory in directories:
        row: dict[str, Any] = {"selector": next(
            selector for selector in args.arguments
            if directory in resolve_job_directories(registry_dir, selector)
        ), "directory": directory.name}
        try:
            snapshot = op.materialize_vacancy_snapshot(directory)
            meta = _read_yaml_file(directory / "meta.yaml", "vacancy metadata")
            required = ("id", "title", "company", "discovered_at")
            missing = [key for key in required if not str(meta.get(key) or "").strip()]
            if missing:
                raise ValueError("metadata is missing required fields: " + ", ".join(missing))
            require_retry_eligible(registry_dir, str(meta.get("company") or ""))
            if str(meta.get("status") or "").casefold() == "rejected":
                raise ValueError("vacancy is rejected and cannot be prepared")
            job = op.read_text(directory / "job.md").strip()
            if not job:
                raise ValueError("canonical job description is missing or empty")
            match = _read_yaml_file(directory / "match.yaml", "match analysis")
            hard_rejection_bypassed = _allows_explicit_hard_rejection_cv_refresh(directory, args)
            if match.get("hard_rejection") is True and not hard_rejection_bypassed:
                raise ValueError("match has hard_rejection: true; publication is blocked")
            if not _vacancy_is_fresh(directory, policy.prepare_max_age_days):
                raise ValueError(
                    f"vacancy is older than prepare_max_age_days {policy.prepare_max_age_days}"
                )
            if not _analysis_is_current(
                directory, registry_dir, preparation_profiles, policy, project_root,
                matching_context=matching_context,
            ):
                raise ValueError("match analysis is missing, stale, or from an unapproved analysis model")
            score = _match_score(directory)
            if (not policy.prepare_score_is_eligible(args.workflow, score)
                    and not _allows_explicit_low_score_cv_refresh(directory, args, score)
                    and not hard_rejection_bypassed):
                raise ValueError(_ineligible_score_message(policy, args.workflow, score))
            row.update({
                "ok": True,
                "score": score,
                "analysis_model": match.get("model"),
                "analysis_analyzed_at": match.get("analyzed_at"),
                "snapshot": str(snapshot),
                "vacancy_binding": application_vacancy_binding(snapshot),
                "hard_rejection_bypassed_by_user": hard_rejection_bypassed,
            })
        except Exception as exc:
            row.update({"ok": False, "reason": str(exc)})
            errors.append(f"{directory.name}: {exc}")
        rows.append(row)
    if errors:
        raise ValueError("; ".join(errors))
    report = {
        "ok": True,
        "backend": backend,
        "workflow": args.workflow,
        "model": model_label,
        "preparation_context_version": context.version,
        "vacancies": rows,
        "shared_candidate_context": _shared_candidate_context(
            project_root, registry_dir, preparation_profiles, context=context
        ),
    }
    if verify_environment:
        if args.document not in {"analysis", "interview-preparation"}:
            converter = HostMarkdownDocxConverter(project_root)
            try:
                report["preview"] = preview_capabilities(
                    converter.script_path, converter.options_path, converter.powershell
                )
            except DocumentQualityError as exc:
                raise ValueError(
                    "CV preview is unavailable; no canonical package can be created: " + str(exc)
                ) from exc
        from scripts.finalize_repository import preflight as finalizer_preflight

        report["worktree"] = finalizer_preflight(project_root)
    return report


def _shared_candidate_context(
    project_root: Path, registry_dir: Path, profile_paths: Sequence[Path],
    *, context: PreparationContext | None = None,
) -> dict[str, Any]:
    """Materialize verified evidence once for a selected batch, without claims or ranking."""
    context = context or load_preparation_context(project_root)
    for path in profile_paths:
        context.source_path(context.relative(path))
    profiles = [{"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                for path in profile_paths]
    bank_path = context.evidence_bank
    result: dict[str, Any] = {
        "preparation_context_version": context.version,
        "candidate_directory": context.relative(context.candidate_directory),
        "evidence_bank": context.relative(bank_path),
        "voice_sources": list(context.voice_sources),
        "profiles": profiles,
        "verified_evidence": None,
    }
    from .evidence import validate_evidence_bank

    bank_bytes = bank_path.read_bytes()
    bank = _read_yaml_file(bank_path, "candidate evidence bank")
    validate_evidence_bank(bank, project_root, context=context)
    verified = [entry for entry in bank.get("entries", [])
                if isinstance(entry, dict) and entry.get("status") == "verified"]
    digest = hashlib.sha256(bank_bytes).hexdigest()
    packet_identity = hashlib.sha256((context.version + "\n" + digest).encode()).hexdigest()
    packet = context.contained_path(f".codex-work/preparation-shared/verified-evidence-{packet_identity[:20]}.json")
    packet.parent.mkdir(parents=True, exist_ok=True)
    payload = {"schema_version": 1, "preparation_context_version": context.version,
               "source_bank": str(bank_path),
               "source_sha256": digest, "entries": verified}
    encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    if not packet.is_file() or packet.read_bytes() != encoded:
        temporary = packet.with_suffix(".json.tmp")
        temporary.write_bytes(encoded)
        os.replace(temporary, packet)
    result["verified_evidence"] = {"path": str(packet), "count": len(verified),
                                    "source_sha256": digest}
    return result

def _run_preparation_locked(
    args: argparse.Namespace,
    config: dict[str, str],
    project_root: Path,
    registry_dir: Path,
    *, matching_context: MatchingContext | None = None,
) -> int:
    if not args.arguments:
        print(
            "Usage: python run.py prepare <job-directory|vacancy-id> "
            "[<job-directory|vacancy-id> ...] --input <draft-root> "
            "--workflow prepare [--document cv|cover-letter|analysis|interview-preparation] "
            "[--force] (maximum 10 vacancies)",
            file=sys.stderr,
        )
        return 2
    if not args.input or not args.workflow:
        print("prepare requires --input and --workflow", file=sys.stderr)
        return 2

    try:
        report = _preflight_preparation(args, config, project_root, registry_dir, matching_context=matching_context)
        policy, model_label = _selected_workflow(args.workflow, project_root, {"prepare"}, args.model_profile)
        context = load_preparation_context(project_root)
        if context.version != report["preparation_context_version"]:
            raise ValueError("preparation configuration changed after preflight")
        profile_paths = _preparation_profile_paths(
            args.profile, config, project_root, registry_dir, context
        )
        directories = [registry_dir / "jobs" / str(row["directory"]) for row in report["vacancies"]]
    except Exception as exc:
        print(f"Preparation configuration error: {exc}", file=sys.stderr)
        return 2

    summary = PreparationSummary(selected=len(directories))
    for directory in directories:
        try:
            draft_directory = _preparation_draft_directory(
                args.input,
                directory,
                selection_size=len(directories),
                document=args.document,
            )
            lint = lint_application_draft(
                directory,
                draft_directory,
                document=args.document,
                vacancy_text=op.read_text(directory / "job.md"),
                context=context,
            )
            if not lint["ok"]:
                raise ValueError(
                    "draft lint failed: " + "; ".join(
                        item["code"] for item in lint["diagnostics"]
                    )
                )
            generator = ApplicationGenerator(
                registry_dir,
                profile_paths,
                project_root / "prompts" / "vacancy-application.md",
                CodexApplicationDraftClient(
                    draft_directory,
                    model=model_label,
                    document=args.document,
                ),
                HostMarkdownDocxConverter(project_root, timing_vacancy=directory.name),
                document=args.document,
                context=context,
            )
            from .preparation_timing import timed_call
            result = timed_call(project_root, "publication", directory.name,
                                lambda: generator.generate_directory(directory, force=args.force))
        except Exception as exc:
            summary.errors += 1
            print(f"{directory.name}: preparation failed: {exc}", file=sys.stderr)
            continue
        print(f"{directory.name}: {result.status}")
        if result.status == "skipped":
            summary.skipped += 1
        else:
            summary.prepared += 1

    print(f"Selected: {summary.selected}")
    print(f"Prepared: {summary.prepared}")
    print(f"Skipped unchanged: {summary.skipped}")
    print(f"Errors: {summary.errors}")
    return 1 if summary.errors else 0


def _resolve_explicit_preparation_directories(
    registry_dir: Path,
    selectors: Sequence[str],
    *,
    limit: int,
) -> list[Path]:
    if not selectors:
        raise ValueError("preparation requires at least one explicit vacancy selector")
    if len(selectors) > limit:
        raise ValueError(
            f"preparation accepts at most {limit} vacancies per Codex task; "
            f"received {len(selectors)}"
        )

    directories: list[Path] = []
    selected_by_path: dict[Path, str] = {}
    for selector in selectors:
        if selector.casefold() == "all":
            raise ValueError(
                "automatic preparation selection is disabled; use explicit vacancy IDs "
                "or registry directories"
            )
        matches = resolve_job_directories(registry_dir, selector)
        if len(matches) != 1:
            raise ValueError(f"preparation selector must resolve to one vacancy: {selector}")
        directory = matches[0].resolve()
        previous = selected_by_path.get(directory)
        if previous is not None:
            raise ValueError(
                f"duplicate vacancy selection {selector!r}; already selected as {previous!r}"
            )
        selected_by_path[directory] = selector
        directories.append(directory)
    return directories


def _preparation_draft_directory(
    input_root: Path,
    directory: Path,
    *,
    selection_size: int,
    document: str | None = None,
) -> Path:
    root = input_root.resolve()
    filename = {
        "cv": "cv.md",
        "cover-letter": "cover-letter.md",
        "analysis": "analysis.md",
        "interview-preparation": "interview-preparation.md",
    }.get(document, "cv.md")
    if selection_size == 1 and (root / filename).is_file():
        return root
    return root / directory.name


def _run_pending(
    args: argparse.Namespace,
    config: dict[str, str],
    project_root: Path,
    registry_dir: Path,
) -> int:
    try:
        selection_policy = load_selection_policy(project_root / "config/selection-policy.yaml")
        matching_context = current_matching_context(project_root)
        with workflow_lock(op.project_root(registry_dir) or registry_dir.parent, "pending", timeout_seconds=args.lock_timeout_seconds):
            return _run_pending_locked(args, config, project_root, registry_dir, selection_policy, matching_context)
    except (ValueError, OSError, WorkflowLockError) as exc:
        print(f"Pending check failed: {exc}", file=sys.stderr)
        return 1


def _run_pending_locked(
    args: argparse.Namespace,
    config: dict[str, str],
    project_root: Path,
    registry_dir: Path,
    selection_policy: SelectionPolicy,
    matching_context: MatchingContext,
) -> int:
    if not args.arguments or args.arguments[0] not in {"analyze", "prepare"}:
        print(
            "Usage: python run.py pending analyze [all|job-directory|vacancy-id] "
            "--workflow analyze; or python run.py pending prepare "
            "<job-directory|vacancy-id> [<job-directory|vacancy-id> ...] "
            "--workflow prepare (maximum 10 vacancies)",
            file=sys.stderr,
        )
        return 2
    if not args.workflow:
        print("pending requires --workflow", file=sys.stderr)
        return 2
    if args.input or args.force:
        print("--input and --force are not valid with pending", file=sys.stderr)
        return 2

    stage = args.arguments[0]
    if args.document and stage != "prepare":
        print("--document is valid only with pending prepare", file=sys.stderr)
        return 2
    selectors = args.arguments[1:]
    if stage == "analyze" and len(selectors) > 1:
        print("pending analyze accepts at most one selector", file=sys.stderr)
        return 2
    try:
        allowed = {"analyze"} if stage == "analyze" else {"prepare"}
        policy, model_label = _selected_workflow(
            args.workflow, project_root, allowed, args.model_profile
        )
        Registry(registry_dir).migrate_metadata()
        profile_paths = _profile_paths(args.profile, config, project_root, registry_dir)
        if args.pack and stage != "analyze":
            print("--pack is valid only for pending analyze", file=sys.stderr)
            return 2
        if stage == "prepare" and (not selectors or selectors == ["all"]):
            print(
                "Automatic preparation queue is disabled. "
                "Run prepare only for one to ten explicit job directories or vacancy IDs."
            )
            return 0
        if stage == "prepare":
            context = load_preparation_context(project_root)
            preparation_profiles = _preparation_profile_paths(
                args.profile, config, project_root, registry_dir, context
            )
            if getattr(args, "allow_low_score_cv_refresh", False) and args.document != "cv":
                raise ValueError("--allow-low-score-cv-refresh requires --document cv")
            if getattr(args, "bypass_hard_rejection_cv_refresh", False) and args.document != "cv":
                raise ValueError("--bypass-hard-rejection-cv-refresh requires --document cv")
            directories = _resolve_explicit_preparation_directories(
                registry_dir,
                selectors,
                limit=policy.prepare_batch_size,
            )
        else:
            selector = selectors[0] if selectors else "all"
            directories = resolve_job_directories(registry_dir, selector)
        if stage == "analyze":
            directories = sorted(directories, key=_pending_analysis_queue_key, reverse=True)
        if stage == "analyze" and args.pack:
            pack = build_analysis_pack(
                registry_dir,
                profile_paths,
                directories=directories,
                limit=args.limit,
                triage_skip=lambda directory: should_skip_model(directory, policy=selection_policy),
                model=model_label,
                allowed_models=policy.approved_analysis_model_labels(),
                context=matching_context,
            )
            dump_analysis_pack(pack, args.pack.resolve())
            print(f"Analysis pack: {args.pack.resolve()} ({len(pack.items)} vacancies)")
            return 0
        pending_prepare: list[Path] = []
        retry_rules = load_retry_rules(registry_dir)
        for directory in directories:
            meta = _read_yaml_file(directory / "meta.yaml", "vacancy metadata")
            if retry_reason(str(meta.get("company") or ""), retry_rules):
                continue
            if stage == "analyze":
                if _vacancy_status_skips_analysis(directory):
                    continue
                if should_skip_model(directory, policy=selection_policy):
                    continue
                checker = MatchAnalyzer(
                    registry_dir,
                    profile_paths,
                    CodexMatchDraftClient(
                        project_root / ".codex-work" / "unused-match.yaml",
                        model=model_label,
                    ),
                    allowed_models=policy.approved_analysis_model_labels(),
                    context=matching_context,
                )
            else:
                if not _vacancy_is_fresh(directory, policy.prepare_max_age_days):
                    continue
                if not _analysis_is_current(
                    directory,
                    registry_dir,
                    preparation_profiles,
                    policy,
                    project_root,
                    matching_context=matching_context,
                ):
                    continue
                score = _optional_match_score(directory)
                if score is None or (
                    not policy.prepare_score_is_eligible(args.workflow, score)
                    and not _allows_explicit_low_score_cv_refresh(directory, args, score)
                    and not _allows_explicit_hard_rejection_cv_refresh(directory, args)
                ):
                    continue
                checker = ApplicationGenerator(
                    registry_dir,
                    preparation_profiles,
                    project_root / "prompts" / "vacancy-application.md",
                    CodexApplicationDraftClient(
                        project_root / ".codex-work" / "unused-application",
                        model=model_label,
                        document=args.document,
                    ),
                    HostMarkdownDocxConverter(project_root),
                    document=args.document,
                    context=context,
                )
            if not checker.is_current(directory):
                if stage == "analyze":
                    print(directory)
                else:
                    pending_prepare.append(directory)
        if stage == "prepare":
            for directory in sorted(pending_prepare, key=_pending_prepare_queue_key, reverse=True):
                print(directory)
    except Exception as exc:
        print(f"Pending check failed: {exc}", file=sys.stderr)
        return 1
    return 0


def _selected_workflow(
    requested: str,
    project_root: Path,
    allowed: set[str],
    model_profile: str | None = None,
) -> tuple[WorkflowPolicy, str]:
    policy = load_workflow_policy(project_root / "config" / "codex-workflows.yaml")
    workflow = policy.workflow(requested)
    if workflow.name not in allowed:
        choices = ", ".join(sorted(name.replace("_", "-") for name in allowed))
        raise ValueError(f"workflow {requested!r} is invalid here; expected: {choices}")
    return policy, policy.resolve_model_profile(workflow.name, model_profile).model_label


def _optional_match_score(directory: Path) -> int | None:
    path = directory / "match.yaml"
    if not op.exists(path):
        return None
    return _match_score(directory)


def _allows_explicit_low_score_cv_refresh(
    directory: Path, args: argparse.Namespace, score: int
) -> bool:
    if not getattr(args, "allow_low_score_cv_refresh", False):
        return False
    if args.document != "cv":
        raise ValueError("--allow-low-score-cv-refresh requires --document cv")
    if score < 45 or not op.exists(directory / "application" / "cv.md"):
        return False
    match = _read_yaml_file(directory / "match.yaml", "match analysis")
    return match.get("recommendation") == "possible_match" and match.get("hard_rejection") is False


def _allows_explicit_hard_rejection_cv_refresh(directory: Path, args: argparse.Namespace) -> bool:
    """Permit only a user-authorized refresh of a selected, existing CV.

    The match remains a hard rejection in the canonical record.  This narrowly opens
    a truthful CV refresh for a user who knowingly wants to pursue it; it never makes
    the vacancy eligible for a new package, a different document, or automation.
    """
    if not getattr(args, "bypass_hard_rejection_cv_refresh", False):
        return False
    if args.document != "cv":
        raise ValueError("--bypass-hard-rejection-cv-refresh requires --document cv")
    if not op.exists(directory / "application" / "cv.md"):
        return False
    match = _read_yaml_file(directory / "match.yaml", "match analysis")
    return match.get("hard_rejection") is True


def _vacancy_status_skips_analysis(directory: Path) -> bool:
    try:
        meta = _read_yaml_file(directory / "meta.yaml", "vacancy metadata")
    except ValueError:
        return False
    return analysis_should_skip_status(meta)


def _analysis_is_current(
    directory: Path,
    registry_dir: Path,
    profile_paths: list[Path],
    policy: WorkflowPolicy,
    project_root: Path,
    *, matching_context: MatchingContext | None = None,
) -> bool:
    checker = MatchAnalyzer(
        registry_dir,
        profile_paths,
        CodexMatchDraftClient(
            project_root / ".codex-work" / "unused-match.yaml",
            model=policy.workflow("analyze").model_label,
        ),
        context=matching_context if matching_context is not None else current_matching_context(project_root),
    )
    return checker.is_current(
        directory, allowed_models=policy.approved_analysis_model_labels()
    )


def _match_score(directory: Path) -> int:
    path = directory / "match.yaml"
    try:
        loaded = yaml.safe_load(op.read_text(path))
    except OSError as exc:
        raise ValueError(f"match analysis is required before preparation: {path}") from exc
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid match analysis YAML {path}: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ValueError(f"match analysis must be a YAML mapping: {path}")
    score = loaded.get("score")
    if isinstance(score, bool) or not isinstance(score, int) or not 0 <= score <= 100:
        raise ValueError(f"match analysis has invalid score: {path}")
    return score


def _pending_analysis_queue_key(directory: Path) -> tuple[int, str, str]:
    try:
        meta = _read_yaml_file(directory / "meta.yaml", "vacancy metadata")
    except ValueError:
        return (0, "", directory.name)
    priority = meta.get("analysis_priority")
    if isinstance(priority, bool) or not isinstance(priority, int) or not 0 <= priority <= 100:
        priority = 0
    return (priority, str(meta.get("discovered_at") or ""), directory.name)


def _pending_prepare_queue_key(directory: Path) -> tuple[int, str, str]:
    score = _optional_match_score(directory) or 0
    try:
        meta = _read_yaml_file(directory / "meta.yaml", "vacancy metadata")
    except ValueError:
        return (score, "", directory.name)
    return (score, str(meta.get("discovered_at") or ""), directory.name)


def _ineligible_score_message(policy: WorkflowPolicy, workflow: str, score: int) -> str:
    del workflow
    if score < policy.prepare_min_score:
        return (
            f"vacancy score {score} is below prepare_min_score {policy.prepare_min_score}; "
            "no application package should be prepared"
        )
    return f"vacancy score {score} is eligible for prepare"


def _vacancy_is_fresh(directory: Path, max_age_days: int) -> bool:
    try:
        meta = _read_yaml_file(directory / "meta.yaml", "vacancy metadata")
    except ValueError:
        return False
    discovered_at = str(meta.get("discovered_at") or "")
    try:
        discovered = datetime.fromisoformat(discovered_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    if discovered.tzinfo is None:
        discovered = discovered.replace(tzinfo=timezone.utc)
    return discovered.astimezone(timezone.utc) >= datetime.now(timezone.utc) - timedelta(days=max_age_days)


def _run_doctor(
    args: argparse.Namespace,
    project_root: Path,
    sources_dir: Path,
    registry_dir: Path,
    env_path: Path,
) -> int:
    if args.arguments or args.force or args.profile or args.input or args.workflow or getattr(args, "model_profile", None):
        print("Usage: python run.py doctor [--ci]", file=sys.stderr)
        return 2
    ci_mode = bool(getattr(args, "ci", False))

    failures: list[str] = []

    def check(label: str, action: object) -> None:
        try:
            if callable(action):
                action()
            print(f"OK: {label}")
        except Exception as exc:
            failures.append(label)
            print(f"ERROR: {label}: {exc}", file=sys.stderr)

    check("workflow policy", lambda: load_workflow_policy(project_root / "config" / "codex-workflows.yaml"))
    check("selection policy", lambda: load_selection_policy(project_root / "config/selection-policy.yaml"))
    check("matching policy and prompt", lambda: current_matching_context(project_root))
    try:
        config = load_env(env_path)
        print(f"OK: source environment ({env_path})")
    except Exception as exc:
        config = {}
        failures.append("source environment")
        print(f"ERROR: source environment: {exc}", file=sys.stderr)
    for path in _profile_paths(args.profile, config, project_root, registry_dir):
        check(f"candidate source {path}", lambda path=path: _require_nonempty(path))
    for path in (
        project_root / "prompts" / "vacancy-match.md",
        project_root / "prompts" / "vacancy-application.md",
    ):
        check(f"prompt {path}", lambda path=path: _require_nonempty(path))
    if ci_mode:
        print("SKIP: host-local DOCX converter checks (--ci)")
    else:
        converter = HostMarkdownDocxConverter(project_root)
        check("DOCX converter script", lambda: _require_file(converter.script_path))
        check("DOCX options", lambda: _require_file(converter.options_path))
        if converter.powershell:
            print(f"OK: PowerShell ({converter.powershell})")
        else:
            failures.append("PowerShell")
            print("ERROR: PowerShell executable not found", file=sys.stderr)
    print("NOTE: Codex model, network, and sandbox permissions are configured outside the repository.")
    return 1 if failures else 0


def _require_file(path: Path) -> None:
    if not op.exists(path):
        raise FileNotFoundError(path)


def _require_nonempty(path: Path) -> None:
    _require_file(path)
    if not op.read_text(path).strip():
        raise ValueError("file is empty")
