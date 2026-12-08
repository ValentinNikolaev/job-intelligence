"""Trace selected evidence across exact, independently annotated CV versions."""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

import yaml

from .application_review import document_digest, review_digest
from .cv_fields import digest, read_json, read_pinned
from .document_quality import markdown_visible_text

RULE_VERSION = "cv-evidence-v1"


def _evidence(root: Path, facts: dict) -> dict:
    checked = {}
    for key, fact in facts.items():
        source = read_pinned(root, fact["source"]).decode("utf-8-sig")
        quote = fact["quote"]
        if not quote.strip() or quote not in source:
            raise ValueError("An evidence annotation has no exact supporting excerpt")
        checked[key] = {"role": fact["role"], "source_sha256": fact["source"]["sha256"]}
    return checked


def _anchors(root: Path, version: dict, facts: dict) -> tuple[str, dict]:
    source = read_pinned(root, version["text"])
    text = source.decode("utf-8-sig")
    audit = read_json(read_pinned(root, version["audit"]))
    bound = audit["text_sha256"]
    if bound != digest(source):
        raise ValueError("cv_audit is stale for the selected text")
    indexed = defaultdict(set)
    quality_decisions = None
    claims = None
    lines = text.splitlines()
    if version["kind"] == "markdown":
        from .applications import _markdown_section

        experience = _markdown_section(text, "Experience")
        roles = re.split(r"^###\s+([^\n]+)\n", experience, flags=re.MULTILINE)
        role_text = {
            heading: markdown_visible_text(body)
            for heading, body in zip(roles[1::2], roles[2::2], strict=True)
        }
        visible = markdown_visible_text(text)
        summary_text = markdown_visible_text(_markdown_section(text, "Summary"))
        if "quality" in version:
            quality = yaml.safe_load(read_pinned(root, version["quality"]))
            if quality["final_review"]["document_sha256"].get("cv") != document_digest(text):
                raise ValueError("Grounding review is stale for the selected CV")
            quality_decisions = {markdown_visible_text(item["text"]) for item in quality["cv_audit"]["bullet_decisions"]
                                 if item["decision"] in {"keep", "rewrite"}}
            ledger = yaml.safe_load(read_pinned(root, version["claims"]))
            claims = [claim for claim in ledger["claims"] if claim["document"] in {"cv", "cv_markdown"}]
        elif "claims" in version:
            raise ValueError("Current CV claims require the paired quality review")
    elif version["kind"] == "historical_text":
        visible = text
        role_text = {}
        # Curated role spans delimit plain historical projections without inventing sections.
        for item in audit.get("role_spans", []):
            start, end = item["lines"]
            if not 1 <= start <= end <= len(lines) or item["role"] in role_text:
                raise ValueError("Invalid or duplicate historical role span")
            role_text[item["role"]] = "\n".join(lines[start - 1:end])
    else:
        raise ValueError("Unsupported evidence projection kind")

    for item in audit["bullet_decisions"]:
        if item["decision"] not in {"keep", "rewrite", "remove", "omit"}:
            raise ValueError("Invalid cv_audit bullet decision")
        if item["decision"] in {"remove", "omit"}:
            continue
        role, exact_text = item["role"], item["text"]
        location = item["location"]
        if location not in {"experience", "summary"} or not exact_text.strip():
            raise ValueError("Invalid CV evidence location")
        if location == "summary" and version["kind"] == "markdown":
            present_in = summary_text
        elif location == "summary":
            summary = audit["summary_span"]
            if not 1 <= summary[0] <= summary[1] <= len(lines):
                raise ValueError("Invalid historical summary span")
            present_in = "\n".join(lines[summary[0] - 1:summary[1]])
        else:
            present_in = role_text.get(role, "")
        visible_anchor = markdown_visible_text(exact_text) if version["kind"] == "markdown" else exact_text
        if visible_anchor not in present_in or visible_anchor not in visible:
            raise ValueError("Evidence anchor is absent from its exact CV location")
        if location == "experience" and quality_decisions is not None and visible_anchor not in quality_decisions:
            raise ValueError("Experience anchor must match a kept or rewritten cv_audit decision")
        for key in item["evidence_ids"]:
            if key not in facts:
                raise ValueError("CV anchor has an unrecognized evidence ID")
            if claims is not None and not any(
                key in claim["evidence_ids"] and markdown_visible_text(claim["text"]) == visible_anchor for claim in claims
            ):
                raise ValueError("CV anchor must match an exact claim and evidence ID in the reviewed ledger")
            fingerprint = (
                digest(exact_text.encode("utf-8")), role, location, facts[key]["role"] == role,
            )
            indexed[key].add(fingerprint)
    return bound, dict(indexed)


def compare_evidence(root: Path, data: dict) -> dict:
    if data["schema_version"] != 1 or data["rule_version"] != RULE_VERSION:
        raise ValueError("Unsupported CV evidence replay version")
    facts = _evidence(root, data["facts"])
    before_sha, before = _anchors(root, data["before"], facts)
    after_sha, after = _anchors(root, data["after"], facts)
    rows = {}
    for key in facts:
        old = before.get(key, set())
        new = after.get(key, set())
        old_attributed = {anchor for anchor in old if anchor[3]}
        new_attributed = {anchor for anchor in new if anchor[3]}
        if new and new != new_attributed:
            status = "attribution_issue"
        elif not new and old_attributed:
            status = "lost"
        elif not old_attributed and new_attributed:
            status = "added"
        elif new and new != old_attributed:
            status = "rewritten"
        elif new:
            status = "retained"
        else:
            status = "unrepresented"
        changed = new != old
        rows[key] = {
            "status": status, "exact_text_review_required": changed,
            "source_sha256": facts[key]["source_sha256"],
            "before_anchor_sha256": sorted(anchor[0] for anchor in old),
            "after_anchor_sha256": sorted(anchor[0] for anchor in new),
            "lost_locations": sorted({anchor[2] for anchor in old_attributed} - {anchor[2] for anchor in new_attributed}),
        }
    return {
        "mode": "observation", "rule_version": RULE_VERSION,
        "before_sha256": before_sha, "after_sha256": after_sha,
        "annotation_sha256": review_digest(data), "facts": rows,
    }


def evidence_replay(path: Path) -> dict:
    data = path.read_bytes()
    return {"input_sha256": digest(data), **compare_evidence(path.parent, read_json(data))}
