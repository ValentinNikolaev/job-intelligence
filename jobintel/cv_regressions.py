"""Evaluate regression runs and blind-pilot promotion evidence."""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

from .cv_fields import digest, read_json, read_pinned

RULE_VERSION = "cv-regressions-v1"
FAMILIES = {"go", "php", "tech_lead"}
AXES = {"skimming", "relevance", "evidence", "trust", "clarity"}


def source_windows(as_of: str, source: dict) -> dict:
    cutoff = date.fromisoformat(as_of)
    rome = ZoneInfo("Europe/Rome")
    ranges = []
    for index in range(4):
        end = cutoff - timedelta(days=7 * index)
        start = end - timedelta(days=7)
        commits = []
        for commit in source["commits"]:
            timestamp = datetime.fromisoformat(commit["committed_at"])
            if timestamp.tzinfo is None:
                raise ValueError("Source commit timestamp must include a timezone")
            if start <= timestamp.astimezone(rome).date() < end and commit["relevant_paths"]:
                commits.append(commit["sha"])
        coverage = source["windows"].get(start.isoformat())
        complete = coverage is not None and coverage.get("complete") is True
        status = "confirmed" if complete and commits else "missing" if complete else "unknown"
        reason = (coverage or {}).get("reason")
        if not reason and status != "confirmed":
            reason = "no_relevant_commit" if complete else "history_not_fully_read"
        ranges.append({"start": start.isoformat(), "end_exclusive": end.isoformat(), "status": status,
                       "commits": sorted(set(commits)), "reason": reason})
    statuses = {row["status"] for row in ranges}
    overall = "unknown" if "unknown" in statuses else "inactive" if "missing" in statuses else "active"
    return {
        "status": overall, "branch": source["branch"], "head_sha": source.get("head_sha"),
        "last_verified": source.get("last_verified"), "lineage": source.get("lineage"),
        "windows": ranges,
    }


def _comparison(root: Path, baseline: dict, current: dict) -> dict:
    previous = baseline.get("value")
    if baseline["case_sha256"] != current["case_sha256"]:
        return {"status": "insufficient_data", "reason": "case_version_changed", "previous": previous}
    status = current["status"]
    observed = None
    receipt_sha = None
    if status in {"not_repeated", "insufficient_data"}:
        if not current.get("reason"):
            raise ValueError("An incomplete replay requires a reason")
    elif status == "measured":
        receipt = current["receipt"]
        observed = read_json(read_pinned(root, receipt))
        receipt_sha = receipt["sha256"]
        for key in current["value_at"]:
            observed = observed[key]
        policy = baseline["comparison"]
        if policy == "equal":
            passed = previous == observed
        elif policy == "at_least":
            passed = observed >= previous
        elif policy == "at_most":
            passed = observed <= previous
        else:
            raise ValueError("Unsupported regression comparison")
        status = "passed" if passed else "regression"
    else:
        raise ValueError("Unknown regression observation status")
    return {"status": status, "reason": current.get("reason"), "previous": previous, "current": observed,
            "receipt_sha256": receipt_sha}


def compare_regressions(root: Path, data: dict) -> dict:
    if data["schema_version"] != 1 or data["rule_version"] != RULE_VERSION:
        raise ValueError("Unsupported CV regression report version")
    baseline = read_json(read_pinned(root, data["baseline"]))
    observations = data["observations"]
    if observations.keys() - baseline.keys():
        raise ValueError("A regression observation has no baseline case")
    cases = {}
    for key, old in baseline.items():
        new = observations.get(key)
        cases[key] = _comparison(root, old, new) if new else {
            "status": "not_repeated", "reason": "no_observation", "previous": old.get("value"),
        }
    return {
        "as_of": data["as_of"], "project_revision": data["project_revision"],
        "rule_version": RULE_VERSION, "baseline_sha256": data["baseline"]["sha256"],
        "cases": cases, "coverage": dict(Counter(row["status"] for row in cases.values())),
        "sources": {key: source_windows(data["as_of"], row) for key, row in data["sources"].items()},
    }


def _scores(root: Path, pair: dict, order: list, pinned: dict, *, plan_sha: str) -> tuple[dict, list[str]]:
    review = read_json(read_pinned(root, pinned))
    if (review["pair_id"] != pair["id"] or review["plan_sha256"] != plan_sha
            or not review["reviewer"].strip() or review["reviewer"] in pair["authors"]):
        raise ValueError("Each pilot score must be bound to the plan, pair and an independent reviewer")
    result = {}
    objections = []
    for item in review["scores"]:
        blind_id = item["blind_id"]
        if blind_id not in order or blind_id in result or item["text_sha256"] != pair["texts"][blind_id]["sha256"]:
            raise ValueError("Pilot score does not reference a unique exact blind text")
        axes = item["axes"]
        if set(axes) != AXES or any(
            type(row["value"]) is not int or not 1 <= row["value"] <= 5 or not row["reason"].strip()
            for row in axes.values()
        ):
            raise ValueError("Pilot score requires five rated axes and concrete reasons")
        for issue in item["issues"]:
            if issue["class"] in {"material_unsupported_claim", "required_fact_lost"}:
                if not issue["reason"].strip():
                    raise ValueError("A material finding requires an exact observation")
                objections.append(blind_id)
        result[blind_id] = sum(row["value"] for row in axes.values())
    if set(result) != set(order):
        raise ValueError("Pilot review must cover both blind texts")
    return result, objections


def evaluate_pilot(root: Path, data: dict) -> dict:
    plan = read_json(read_pinned(root, data["plan"]))
    if plan["schema_version"] != 1 or data["schema_version"] != 1:
        raise ValueError("Unsupported CV pilot version")
    key = read_json(read_pinned(root, data["blind_key"]))
    reviews = data["reviews"]
    pairs = plan["pairs"]
    family_counts = Counter(row["family"] for row in pairs)
    if family_counts != {family: 4 for family in FAMILIES} or len({row["vacancy_id"] for row in pairs}) != 12:
        raise ValueError("Pilot requires 12 distinct approved vacancies, four per role family")
    identifiers = {pair["id"] for pair in pairs}
    if len(identifiers) != 12 or identifiers != set(key) or not set(reviews) <= identifiers:
        raise ValueError("Pilot plan, key and reviews must use the same pair IDs")
    for field in ("model", "profile", "rubric"):
        if not plan[field].strip():
            raise ValueError("Pilot must freeze model, profile and rubric")
    if type(plan["token_budget"]) is not int or plan["token_budget"] < 1:
        raise ValueError("Pilot must freeze a positive token budget")
    positions = Counter()
    deltas = {family: [] for family in FAMILIES}
    cases = {}
    for pair in pairs:
        for field in ("vacancy_snapshot", "candidate_snapshot"):
            read_pinned(root, pair[field])
        approval = read_json(read_pinned(root, pair["approval"]))
        if approval.get("vacancy_id") != pair["vacancy_id"] or approval.get("approved") is not True:
            raise ValueError("A pilot pair needs approval for that exact vacancy")
        if not pair["language"].strip() or type(pair["word_limit"]) is not int or pair["word_limit"] < 1:
            raise ValueError("Pilot pair must freeze its language and word limit")
        order = pair["order"]
        control = key[pair["id"]]
        if len(order) != 2 or len(set(order)) != 2 or set(order) != set(pair["texts"]) or control not in order:
            raise ValueError("Pilot pair needs exactly two distinct blinded variants and one control")
        for blind_id in order:
            text = read_pinned(root, pair["texts"][blind_id]).decode("utf-8-sig")
            if len(text.split()) > pair["word_limit"]:
                raise ValueError("Pilot variant exceeds the frozen word limit")
        positions[(pair["family"], order.index(control))] += 1
        if pair["id"] not in reviews:
            cases[pair["id"]] = {"status": "not_reviewed"}
            continue
        scores, objections = _scores(root, pair, order, reviews[pair["id"]], plan_sha=data["plan"]["sha256"])
        experimental, = (value for value in order if value != control)
        gain = scores[experimental] - scores[control]
        deltas[pair["family"]].append(gain)
        cases[pair["id"]] = {
            "status": "reviewed", "gain": gain, "material_objection": experimental in objections,
            "review_sha256": reviews[pair["id"]]["sha256"],
        }
    if any(positions[(family, 0)] != 2 for family in FAMILIES):
        raise ValueError("Pilot control position must be balanced within each family")
    medians = {family: median(values) if len(values) == 4 else None for family, values in sorted(deltas.items())}
    complete = all(value is not None for value in medians.values())
    passed = complete and sum(value >= 3 for value in medians.values()) >= 2 and not any(
        case.get("material_objection") for case in cases.values()
    )
    return {"complete": complete, "threshold_met": passed, "medians": medians, "cases": cases,
            "plan_sha256": data["plan"]["sha256"], "blind_key_sha256": data["blind_key"]["sha256"]}


def promotion(rule: dict) -> dict:
    if rule["state"] not in {"observation", "blocking"}:
        raise ValueError("Unknown CV rule enforcement state")
    if rule["regression"] or rule["false_block"]:
        return {"state": "observation", "reason": "regression_or_false_block"}
    gate = (
        rule.get("owner") and rule.get("source") and rule.get("trigger")
        and rule["pilot_passed"] and (rule["independent_reproduction"] or rule["target_channel_observed"])
    )
    if gate and rule.get("explicit_approval"):
        return {"state": "blocking", "reason": "approved_after_pilot"}
    return {"state": "observation", "reason": "promotion_evidence_incomplete"}


def regression_run(path: Path) -> dict:
    data = path.read_bytes()
    return {"input_sha256": digest(data), **compare_regressions(path.parent, read_json(data))}
