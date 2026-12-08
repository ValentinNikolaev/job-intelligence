"""Replay a local CV corpus using exact input bytes and independent references."""
from __future__ import annotations

import base64
import codecs
import json
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

from .cv_fields import RULE_VERSION, digest, read_json, read_pinned, report_fields, role_markup_variants

ADAPTER = {
    "id": "resume-parser-ats", "version": "1.2.3",
    "supports": ["email", "phone", "city", "roles"],
}
PROJECTIONS = {
    "original": "historical_text",
    "contacts": "contact_control",
    "split": "experience_control",
    "uppercase": "uppercase_diagnostic",
    "heading": "markdown_heading_control",
    "link": "markdown_link_control",
    "heading_link": "markdown_combined_control",
    "restored": "markdown_visible_control",
}


def run_adapter(texts: list[bytes], package: Path) -> list[dict]:
    script = Path(__file__).resolve().parents[1] / "scripts" / "cv_text_adapter.cjs"
    if not package.is_dir():
        raise ValueError("The explicit local parser directory is unavailable")
    payload = json.dumps([base64.b64encode(text).decode("ascii") for text in texts]).encode()
    try:
        proc = subprocess.run(
            ["node", str(script), str(package.resolve())], input=payload, capture_output=True, timeout=90,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("Could not run the local text adapter") from exc
    if proc.returncode:
        raise ValueError("The local text adapter failed or has the wrong package version")
    results = read_json(proc.stdout)
    if not isinstance(results, list) or len(results) != len(texts):
        raise ValueError("Unexpected number of local adapter results")
    return results


def _case_inputs(root: Path, case: dict) -> tuple[dict, dict[str, bytes]]:
    expected = read_json(read_pinned(root, case["expected"]))
    provided = case["projections"]
    if set(provided) != {"original", "contacts", "split", "uppercase"}:
        raise ValueError("A corpus case must pin the four base projections")
    inputs = {variant: read_pinned(root, item) for variant, item in provided.items()}
    split = inputs["split"]
    bom = codecs.BOM_UTF8 if split.startswith(codecs.BOM_UTF8) else b""
    inputs.update({
        variant: bom + text.encode("utf-8")
        for variant, text in role_markup_variants(split.decode("utf-8-sig"), expected["roles"]).items()
    })
    if inputs["restored"] != split:
        raise ValueError("Restored text differs from the split projection")
    return expected, inputs


def replay_corpus(manifest: Path, package: Path) -> dict:
    manifest_bytes = manifest.read_bytes()
    corpus = read_json(manifest_bytes)
    if corpus["schema_version"] != 1 or corpus["rule_version"] != RULE_VERSION or corpus["adapter"] != ADAPTER:
        raise ValueError("Corpus schema, rules or adapter version do not match")
    root = manifest.parent
    for material in corpus["materials"]:
        read_pinned(root, material)
    ids = set()
    rows = []
    texts = []
    for case in corpus["cases"]:
        if case["id"] in ids:
            raise ValueError("Duplicate corpus case ID")
        ids.add(case["id"])
        expected, inputs = _case_inputs(root, case)
        for variant, text in inputs.items():
            texts.append(text)
            rows.append((case, variant, expected))
    runtime_files = [package / "package.json", *sorted((package / "dist").rglob("*.js"))]
    runtime_sha = digest(json.dumps([
        (file.relative_to(package).as_posix(), digest(file.read_bytes())) for file in runtime_files
    ]).encode())
    results = run_adapter(texts, package)
    totals = defaultdict(Counter)
    cases = defaultdict(dict)
    for (case, variant, expected), text, extraction in zip(rows, texts, results, strict=True):
        report = report_fields(expected, extraction, text=text, adapter=ADAPTER)
        if report["extraction_status"] != "verified":
            raise ValueError("Corpus replay did not produce a verified extraction")
        counts = totals[variant]
        counts["cases"] += 1
        counts["roles_expected"] += len(report["roles"])
        counts["roles_exact"] += sum(row["status"] == "exact" for row in report["roles"])
        counts["contact_pairs_exact"] += all(report["fields"][key]["status"] == "exact" for key in ("email", "phone"))
        counts["city_expected"] += expected.get("city") is not None
        counts["city_exact"] += report["fields"]["city"]["status"] == "exact"
        counts["languages_unsupported"] += report["fields"]["languages"]["status"] == "unsupported"
        cases[case["id"]][variant] = {
            "projection": PROJECTIONS[variant],
            "expected_sha256": case["expected"]["sha256"],
            "artifact_sha256": case.get("artifact_sha256"),
            **report,
        }
    return {
        "schema_version": 1, "mode": "observation", "corpus_sha256": digest(manifest_bytes),
        "rule_version": RULE_VERSION, "adapter": ADAPTER, "adapter_runtime_sha256": runtime_sha,
        "evaluation_materials": len(corpus["materials"]),
        "summary": {name: dict(counts) for name, counts in totals.items()}, "cases": dict(cases),
    }
