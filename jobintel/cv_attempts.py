"""Read-only replay of attempts and outcomes known at a date."""
from __future__ import annotations

from collections import Counter
from datetime import date
from pathlib import Path

from .cv_fields import digest, read_json, read_pinned

RULE_VERSION = "cv-attempts-v1"
ATTEMPT_LINKS = {"submission_id", "in_reply_to", "requisition_receipt"}
OUTCOMES = {
    "auto_ack", "human_reply", "interview_invitation", "interview",
    "offer", "rejection", "position_closed", "withdrawal", "alternate_application_route",
}


def _records(root: Path, rows: list) -> dict:
    checked = {}
    for row in rows:
        key = row["id"]
        if key in checked:
            if checked[key] != row:
                raise ValueError("An observation ID has conflicting records")
            continue
        source = read_pinned(root, row["source"]).decode("utf-8-sig")
        quote = row["quote"]
        if not quote.strip() or quote not in source:
            raise ValueError("An observation must name an exact excerpt from its pinned source")
        checked[key] = row
    return checked


def _dated(row: dict, cutoff: date) -> bool:
    observed = date.fromisoformat(row["observed_on"])
    occurred = date.fromisoformat(row["occurred_on"]) if row.get("occurred_on") else None
    if occurred and occurred > observed:
        raise ValueError("An event cannot occur after it was observed")
    return observed <= cutoff


def _material(root: Path, attempt: dict) -> dict:
    material = attempt.get("material")
    if material is None:
        return {"binding": "unknown"}
    proof = material["binding"]
    if proof == "verified_archive_receipt":
        rows = read_json(read_pinned(root, material["verification"]))
        matched = [
            row for row in rows
            if row["id"] == attempt.get("source_submission_id")
            and row["vacancy_id"] == attempt.get("source_vacancy_id")
        ]
        if len(matched) != 1 or matched[0].get("sha256_verified") is not True:
            raise ValueError("An archived artifact requires a uniquely verified prior receipt")
        return {"binding": "exact_file", "artifact_sha256": matched[0]["sha256"],
                "verification": "prior_verified_archive_receipt",
                "verification_sha256": material["verification"]["sha256"]}
    if proof not in {"exact_file", "text_projection", "message_only"}:
        raise ValueError("Unknown sent material binding")
    content = read_pinned(root, material["file"])
    if proof in {"text_projection", "message_only"}:
        return {"binding": proof, "text_sha256": digest(content)}
    sha = digest(content)
    release = material.get("release")
    result = {"binding": "exact_file", "artifact_sha256": sha, "verification": "current_bytes"}
    if release is not None:
        receipt = read_json(read_pinned(root, release))
        from .application_review import review_digest

        identity = {key: value for key, value in receipt.items() if key != "receipt_sha256"}
        vacancy_id = attempt.get("source_vacancy_id", attempt["vacancy_id"])
        if (receipt["artifact_sha256"] != sha or receipt["receipt_sha256"] != review_digest(identity)
                or receipt["vacancy_id"] != vacancy_id):
            raise ValueError("Sent file does not match the cited CV release")
        result["release_receipt_sha256"] = receipt["receipt_sha256"]
    return result


def observe_attempts(root: Path, records: dict, *, as_of: str) -> dict:
    if records["schema_version"] != 1 or records["rule_version"] != RULE_VERSION:
        raise ValueError("Unsupported attempt observations version")
    cutoff = date.fromisoformat(as_of)
    attempts = {}
    for key, attempt in _records(root, records["attempts"]).items():
        if not _dated(attempt, cutoff):
            continue
        if attempt["confirmation"] not in {"confirmed", "unconfirmed"}:
            raise ValueError("Unknown attempt confirmation")
        attempts[key] = {
            "vacancy_id": attempt["vacancy_id"], "channel": attempt["channel"],
            "occurred_on": attempt.get("occurred_on"), "observed_on": attempt["observed_on"],
            "confirmation": attempt["confirmation"], "source_sha256": attempt["source"]["sha256"],
            "material": _material(root, attempt),
            "outcomes": [],
        }
    vacancies = {}
    unresolved = {}
    for key, outcome in _records(root, records["outcomes"]).items():
        if not _dated(outcome, cutoff):
            continue
        kind = outcome["kind"]
        if kind not in OUTCOMES:
            raise ValueError("Unknown outcome kind")
        scope = outcome["vacancy_id"]
        target = outcome.get("attempt_id")
        method = outcome["binding"]
        attempt = attempts.get(target)
        occurred = outcome.get("occurred_on")
        included = {
            "id": key, "kind": kind, "occurred_on": occurred, "observed_on": outcome["observed_on"],
            "binding": method, "source_sha256": outcome["source"]["sha256"],
        }
        if method in ATTEMPT_LINKS:
            if not attempt or attempt["vacancy_id"] != scope or attempt["confirmation"] != "confirmed":
                unresolved[key] = {**included, "reason": "attempt_not_confirmed_in_scope"}
            elif occurred and attempt["occurred_on"] and occurred < attempt["occurred_on"]:
                unresolved[key] = {**included, "reason": "outcome_precedes_attempt"}
            else:
                attempt["outcomes"].append(included)
        elif method == "vacancy_only" and not target:
            vacancies.setdefault(scope, []).append(included)
        elif method == "unresolved":
            unresolved[key] = {**included, "reason": "no_direct_link"}
        else:
            raise ValueError("Unknown or inconsistent outcome binding")
    confirmed = [row for row in attempts.values() if row["confirmation"] == "confirmed"]
    dated = [row for row in confirmed if row["occurred_on"]]
    vacancy_rejections = {
        row["vacancy_id"] for row in confirmed if any(event["kind"] == "rejection" for event in row["outcomes"])
    }
    vacancy_rejections.update(
        key for key, events in vacancies.items() if any(event["kind"] == "rejection" for event in events)
    )
    return {
        "as_of": as_of, "rule_version": RULE_VERSION, "mode": "observation",
        "summary": {
            "confirmed_attempts": len(confirmed), "dated_denominator": len(dated),
            "confirmed_undated": len(confirmed) - len(dated),
            "materials": dict(Counter(row["material"]["binding"] for row in confirmed)),
            "vacancies_with_observed_rejection": len(vacancy_rejections),
        },
        "attempts": attempts, "vacancy_outcomes": vacancies, "unresolved_outcomes": unresolved,
    }


def attempts_replay(path: Path, *, as_of: str) -> dict:
    data = path.read_bytes()
    return {"input_sha256": digest(data), **observe_attempts(path.parent, read_json(data), as_of=as_of)}
