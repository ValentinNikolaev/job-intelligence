"""Evaluate dated, source-bound requirement annotations made in Codex."""
from __future__ import annotations

import json
from collections import Counter
from datetime import date
from pathlib import Path

from .cv_fields import digest, read_json, read_pinned

RULE_VERSION = "cv-requirements-v1"
UNKNOWN = "missing_evidence"
MET = "confirmed"
NO = "mismatch"
CONFLICT = "conflicting_sources"
NA = "not_applicable"


def _month(value: str, *, last: bool) -> int:
    if len(value) == 4 and value.isdecimal():
        return int(value) * 12 + (11 if last else 0)
    if len(value) != 7:
        raise ValueError("An activity date requires YYYY or YYYY-MM")
    day = date.fromisoformat(value + "-01")
    return day.year * 12 + day.month - 1


def _union(intervals: list[tuple[int, int]]) -> int:
    count = 0
    right = -1
    for start, end in sorted(intervals):
        if end >= start:
            count += max(0, end - max(start, right + 1) + 1)
            right = max(right, end)
    return count


def months_bounds(intervals: list[dict], cutoff: date) -> tuple[int, int]:
    lower = []
    upper = []
    last = _month(cutoff.isoformat()[:7], last=True)
    for row in intervals:
        start, end = row["start"], row["end"]
        # Null end attests an ongoing activity as of the selected date.
        first_possible = _month(start, last=False)
        last_possible = min(_month(end, last=True), last) if end else last
        if end and _month(end, last=True) < first_possible:
            raise ValueError("Activity interval ends before it starts")
        lower.append((_month(start, last=True), min(_month(end, last=False), last) if end else last))
        upper.append((first_possible, last_possible))
    return _union(lower), _union(upper)


def _visible(source: dict, scope: dict, cutoff: date) -> bool:
    since = date.fromisoformat(source["observed_on"])
    until = source.get("valid_until")
    if since > cutoff or (until and cutoff >= date.fromisoformat(until)):
        return False
    return all(value == scope.get(key) for key, value in source.get("scope", {}).items())


def _sources(root: Path, raw: dict, scope: dict, cutoff: date) -> dict:
    checked = {}
    for key, source in raw.items():
        pin = source["snapshot"]
        text = read_pinned(root, pin).decode("utf-8-sig")
        quote = source["quote"]
        if not quote.strip() or quote not in text:
            raise ValueError("A requirement source does not contain its exact excerpt")
        if _visible(source, scope, cutoff):
            checked[key] = source
    return checked


def _evaluate(node: dict, sources: dict, cutoff: date) -> dict:
    if "op" in node:
        op = node["op"]
        if op not in {"AND", "OR"} or not node["children"]:
            raise ValueError("A requirement group needs a supported operator and children")
        children = [_evaluate(child, sources, cutoff) for child in node["children"]]
        applicable = [child for child in children if child["status"] != NA]
        active = [child for child in applicable if child.get("force") != "preference"]
        statuses = {child["status"] for child in active}
        decisive_failures = [child["blocker"] for child in active if child["status"] == NO]
        if not active:
            status = NA
        elif op == "AND":
            status = NO if NO in statuses else MET if statuses == {MET} else CONFLICT if CONFLICT in statuses else UNKNOWN
        else:
            status = MET if MET in statuses else NO if statuses == {NO} else CONFLICT if CONFLICT in statuses else UNKNOWN
        decisive = (any(decisive_failures) if op == "AND" else all(decisive_failures))
        return {"id": node["id"], "status": status, "blocker": status == NO and decisive, "children": children}

    employer = [key for key in node["employer"] if key in sources]
    facts = [fact for fact in node["facts"] if fact["source"] in sources]
    if node["force"] not in {"mandatory", "preference", "inferred", "unclear"}:
        raise ValueError("Unknown requirement force")
    statuses = {fact["relation"] for fact in facts}
    if not statuses <= {"supports", "contradicts", "partial", "interval"}:
        raise ValueError("Unknown candidate evidence relation")
    applicability = node.get("applicability", "unknown")
    if applicability not in {"applies", "inactive", "unknown"}:
        raise ValueError("Unknown applicability")
    applicability_source = node.get("applicability_source")
    if applicability_source not in employer:
        applicability = "unknown"
    result = {
        "id": node["id"], "force": node["force"], "employer": employer,
        "candidate": [fact["source"] for fact in facts], "applicability": applicability,
        "mechanism": node.get("mechanism", "unknown"),
    }
    if result["mechanism"] not in {"unknown", "posting", "form_field", "human", "automatic"}:
        raise ValueError("Unknown requirement mechanism")
    if result["mechanism"] == "automatic" and node.get("mechanism_source") not in employer:
        result["mechanism"] = "unknown"
    if not employer or applicability == "unknown":
        status = UNKNOWN
    elif applicability == "inactive":
        status = NA
    elif (len([key for key in node.get("conflicting_employer", []) if key in employer]) >= 2
          or {"supports", "contradicts"} <= statuses):
        status = CONFLICT
    elif "contradicts" in statuses:
        status = NO
    elif "supports" in statuses:
        status = MET
    elif "minimum_months" in node:
        minimum = node["minimum_months"]
        if type(minimum) is not int or minimum < 1:
            raise ValueError("The activity threshold must be a positive number of months")
        lower, upper = months_bounds([fact for fact in facts if fact["relation"] == "interval"], cutoff)
        result["month_bounds"] = [lower, upper]
        if lower >= minimum:
            status = MET
        elif upper < minimum and node.get("activity_history_complete_source") in result["candidate"]:
            status = NO
        else:
            status = UNKNOWN
    else:
        status = UNKNOWN
    decisive = node.get("decisive_source") in employer
    result.update(status=status, blocker=status == NO and decisive and node["force"] == "mandatory")
    if status in {UNKNOWN, CONFLICT} or (status == NO and not result["blocker"] and node["force"] == "mandatory"):
        if not node["followup"].strip():
            raise ValueError("An unresolved condition requires a specific follow-up")
        result["followup"] = node["followup"]
    return result


def evaluate_card(root: Path, card: dict) -> dict:
    cutoff = date.fromisoformat(card["as_of"])
    scope = {key: card.get(key) for key in ("vacancy_id", "requisition", "channel", "country", "stage")}
    if not scope["vacancy_id"] or not scope["channel"] or not card["profile_version"]:
        raise ValueError("Requirement card must identify its vacancy, channel and profile version")
    if card["coverage"] not in {"observed", "incomplete"}:
        raise ValueError("Unknown requirement card coverage")
    known = _sources(root, card["sources"], scope, cutoff)
    matrix_bytes = read_pinned(root, card["matrix"])
    results = [_evaluate(node, known, cutoff) for node in card["requirements"]]
    if any(row["blocker"] for row in results):
        decision = "blocker"
    elif card["coverage"] == "incomplete" or not results:
        decision = "incomplete"
    elif any(row["status"] not in {MET, NA} and row.get("force") != "preference" for row in results):
        decision = "clarify"
    else:
        decision = "observed_match"
    return {
        "scope": scope, "as_of": cutoff.isoformat(), "rule_version": RULE_VERSION,
        "profile_version": card["profile_version"], "matrix_sha256": digest(matrix_bytes),
        "card_sha256": digest(json.dumps(card, ensure_ascii=False, sort_keys=True).encode()),
        "sources": {key: {
            "sha256": source["snapshot"]["sha256"], "observed_on": source["observed_on"],
            "scope": source.get("scope", {}),
        } for key, source in known.items()},
        "decision": decision, "conditions": results, "mode": "observation",
    }


def requirements_replay(path: Path) -> dict:
    data = path.read_bytes()
    batch = read_json(data)
    if batch["schema_version"] != 1 or batch["rule_version"] != RULE_VERSION:
        raise ValueError("Unsupported requirement replay version")
    results = {}
    for case in batch["cases"]:
        key = case["id"]
        if key in results:
            raise ValueError("Duplicate requirement replay ID")
        report = evaluate_card(path.parent, case["card"])
        results[key] = {**report, "expected": case["expected"], "exact": report["decision"] == case["expected"]}
    return {
        "input_sha256": digest(data), "rule_version": RULE_VERSION,
        "counts": dict(Counter(value["decision"] for value in results.values())),
        "regressions": [key for key, value in results.items() if not value["exact"]], "cases": results,
    }
