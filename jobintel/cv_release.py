"""Bind existing CV publication checks to the exact staged Markdown and DOCX."""
from __future__ import annotations

from collections.abc import Mapping

from .application_review import review_digest
from .cv_fields import digest

RULE_VERSION = "cv-release-v1"
SCOPED_VERSIONS = (
    "profile_version", "vacancy_version", "preparation_context_version", "prompt_version",
    "analysis", "company_version", "model",
)


def release_receipt(*, vacancy_id: str, versions: Mapping, quality: Mapping, text: bytes, artifact: bytes) -> dict:
    grounding = quality["grounding"]
    export = quality["exports"]["cv"]
    source_sha, artifact_sha = digest(text), digest(artifact)
    if grounding["document_sha256"].get("cv") != "sha256:" + source_sha:
        raise ValueError("CV release text differs from the version reviewed for grounding")
    if export["source_sha256"] != source_sha or export["artifact_sha256"] != artifact_sha:
        raise ValueError("CV release files differ from the versions checked at export")
    context = versions["preparation_context_version"]
    if grounding["preparation_context_version"] != context:
        raise ValueError("CV release grounding belongs to a different preparation context")
    receipt = {
        "schema_version": 1, "rule_version": RULE_VERSION, "vacancy_id": vacancy_id,
        "versions": {key: versions[key] for key in SCOPED_VERSIONS if key in versions},
        "text_sha256": source_sha, "artifact_sha256": artifact_sha, "artifact_format": "docx",
        "grounding_sha256": review_digest(grounding),
        "export_sha256": review_digest(export), "visual_review": export.get("visual_review"),
        "stage_status": {
            "text": "verified", "format": "verified", "requirements": "not_checked", "parser": "not_checked",
        },
    }
    receipt["receipt_sha256"] = review_digest(receipt)
    return receipt


def retain_receipts(previous: Mapping, current: dict | None) -> list:
    history = list(previous.get("cv_release_history", []))
    prior = previous.get("cv_release")
    if isinstance(prior, Mapping) and prior != current and prior not in history:
        history.append(dict(prior))
    return history


def verify_release(
    receipt: dict, *, text: bytes | None, artifact: bytes | None, versions: Mapping, vacancy_id: str | None = None,
) -> dict:
    bound = {key: versions.get(key) for key in receipt["versions"]}
    valid_identity = receipt["receipt_sha256"] == review_digest({
        key: value for key, value in receipt.items() if key != "receipt_sha256"
    })
    if not valid_identity:
        raise ValueError("CV release receipt SHA-256 does not match")
    text_matches = text is not None and digest(text) == receipt["text_sha256"]
    artifact_matches = artifact is not None and digest(artifact) == receipt["artifact_sha256"]
    vacancy_matches = vacancy_id is None or vacancy_id == receipt["vacancy_id"]
    changes = []
    if not vacancy_matches or bound != receipt["versions"] or not text_matches:
        changes.extend(("text_review", "export_review"))
    elif not artifact_matches:
        changes.append("export_review")
    return {"text_matches": text_matches, "artifact_matches": artifact_matches,
            "vacancy_matches": vacancy_matches if vacancy_id is not None else None, "rerun": changes}
