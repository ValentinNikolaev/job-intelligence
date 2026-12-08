"""Run local CV diagnostics with explicit immutable inputs and new reports."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import yaml

from .cv_attempts import attempts_replay
from .cv_benchmark import replay_corpus
from .cv_evidence_replay import evidence_replay
from .cv_fields import approved_markdown_reference, digest, read_json, read_pinned, report_fields
from .document_quality import markdown_visible_text
from .cv_regressions import evaluate_pilot, promotion, regression_run
from .cv_release import verify_release
from .cv_requirements import requirements_replay


def _fields(path: Path, root: Path) -> dict:
    data = read_json(path.read_bytes())
    inputs = {key: read_pinned(path.parent, data[key]) for key in ("expected", "extraction", "text")}
    expected = read_json(inputs["expected"])
    reference = data.get("approved_markdown")
    if reference is not None:
        markdown = read_pinned(path.parent, reference["source"]).decode("utf-8-sig")
        quality = yaml.safe_load(read_pinned(path.parent, reference["quality"]))
        if data["projection"] == "markdown_visible" and markdown_visible_text(markdown) != inputs["text"].decode("utf-8-sig"):
            raise ValueError("Text input differs from the visible Markdown projection")
        expected = approved_markdown_reference(
            markdown, quality, expected, root, reference_date=date.fromisoformat(reference["reference_date"]),
        )
    report = report_fields(expected, read_json(inputs["extraction"]), text=inputs["text"], adapter=data["adapter"])
    return {
        "mode": "observation", "projection": data["projection"],
        "expected_sha256": digest(json.dumps(expected, ensure_ascii=False, sort_keys=True).encode()),
        "expected_source_sha256": digest(inputs["expected"]), "extraction_sha256": digest(inputs["extraction"]),
        "approved_markdown_sha256": reference["source"]["sha256"] if reference else None,
        **report,
    }


def _release(path: Path) -> dict:
    data = read_json(path.read_bytes())
    receipt = read_json(read_pinned(path.parent, data["receipt"]))
    inputs = {key: read_pinned(path.parent, data[key]) if data.get(key) else None for key in ("text", "artifact")}
    return verify_release(receipt, versions=data["versions"], vacancy_id=data["vacancy_id"], **inputs)


def _promotion(path: Path) -> dict:
    data = read_json(path.read_bytes())
    pilot_pin = data.get("pilot")
    pilot = None
    if pilot_pin is not None and not (data["regression"] or data["false_block"]):
        pilot_path = (path.parent / pilot_pin["path"]).resolve()
        pilot = evaluate_pilot(pilot_path.parent, read_json(read_pinned(path.parent, pilot_pin)))
    return {**promotion({**data, "pilot_passed": bool(pilot and pilot["threshold_met"])}),
            "pilot_sha256": pilot_pin["sha256"] if pilot is not None else None}


def main(argv: list[str], *, root: Path) -> int:
    parser = argparse.ArgumentParser(prog="run.py documents cv-observe", allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    handlers = {
        "requirements": requirements_replay, "evidence": evidence_replay,
        "regressions": regression_run, "release": _release, "promotion": _promotion,
    }
    for name in ("fields", *handlers, "corpus", "attempts", "pilot"):
        command = commands.add_parser(name, allow_abbrev=False)
        command.add_argument("input", type=Path)
        command.add_argument("--output", type=Path, help="New JSON report below an ignored .codex-work directory")
        if name == "corpus":
            command.add_argument("--parser-package", required=True, type=Path)
        if name == "attempts":
            command.add_argument("--as-of", required=True)
    args = parser.parse_args(argv)
    path = (root / args.input).resolve()
    try:
        if args.action == "fields":
            result = _fields(path, root)
        elif args.action == "corpus":
            result = replay_corpus(path, root / args.parser_package)
        elif args.action == "attempts":
            result = attempts_replay(path, as_of=args.as_of)
        elif args.action == "pilot":
            result = evaluate_pilot(path.parent, read_json(path.read_bytes()))
        else:
            result = handlers[args.action](path)
        encoded = json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        if args.output:
            output = (root / args.output).resolve()
            if output.suffix != ".json" or ".codex-work" not in output.parts:
                raise ValueError("CV observation output must be JSON below .codex-work")
            with output.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(encoded)
        else:
            print(encoded, end="")
        return 0
    except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError) as exc:
        # Keep excerpts and paths out of shared command logs.
        message = str(exc) if type(exc) is ValueError else type(exc).__name__
        print(f"CV observation error: {message}", file=sys.stderr)
        return 1
