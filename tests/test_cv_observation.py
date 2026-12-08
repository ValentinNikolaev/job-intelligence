from __future__ import annotations

import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from jobintel.cv_attempts import observe_attempts
from jobintel.cv_evidence_replay import compare_evidence
from jobintel.application_review import document_digest
from jobintel.cv_fields import digest, report_fields, role_markup_variants
from jobintel.cv_observation_cli import _promotion
from jobintel.cv_regressions import AXES, compare_regressions, evaluate_pilot, promotion, source_windows
from jobintel.cv_release import release_receipt, retain_receipts, verify_release
from jobintel.cv_requirements import evaluate_card, months_bounds


def triple(company, title="Engineer", period="2021 – 2023"):
    return {"company": company, "title": title, "period": period}


class CVFieldTests(unittest.TestCase):
    def setUp(self):
        self.text = b"Pinned projection"
        self.adapter = {"id": "test", "version": "1", "supports": ["email", "phone", "city", "roles"]}
        self.expected = {
            "email": "engineer@example.invalid", "phone": "+123456789", "city": "Example City",
            "roles": [triple("Quick-Ship"), triple("Studio", period="2022–2023")],
        }
        self.extraction = {**self.adapter, "input_sha256": digest(self.text), "success": True}

    def compare(self, fields):
        return report_fields(self.expected, {**self.extraction, "fields": fields},
                             text=self.text, adapter=self.adapter)

    def test_exact_contacts_and_whole_role_triples_keep_date_precision(self):
        result = self.compare({
            "email": "engineer@example.invalid", "phone": "engineer@example.invalid | +123456789",
            "city": "Backend Engineer",
            "roles": [
                triple("### [Quick-Ship](https://example.invalid)", period="2021-2023"),
                triple("Quick-Ship", period="2021-2023"),
                triple("Studio", period="January 2022 – 2023"),
            ],
        })
        self.assertEqual(["exact", "incorrect"], [row["status"] for row in result["roles"]])
        self.assertEqual(2, result["unused_experience_rows"])
        self.assertEqual(1, result["duplicate_experience_rows"])
        self.assertEqual("exact", result["fields"]["email"]["status"])
        self.assertEqual("joined_contact_values", result["fields"]["phone"]["reason"])
        self.assertEqual("wrong_value", result["fields"]["city"]["reason"])
        self.assertEqual("unsupported", result["fields"]["languages"]["status"])

    def test_cannot_join_partial_rows_or_verify_changed_input(self):
        roles = [triple("Quick-Ship", title="Architect"), triple("Other", title="Engineer")]
        self.assertEqual("incorrect", self.compare({"roles": roles})["roles"][0]["status"])
        self.assertEqual("missing", self.compare({})["fields"]["city"]["status"])
        for key, value in (("input_sha256", "0" * 64), ("version", "2"), ("success", False)):
            with self.subTest(key=key):
                extraction = {**self.extraction, key: value, "fields": {"roles": self.expected["roles"]}}
                result = report_fields(self.expected, extraction, text=self.text, adapter=self.adapter)
                self.assertEqual("not_checked", result["roles"][0]["status"])

    def test_markdown_controls_change_only_employer_lines_and_restore_bytes(self):
        text = "Experience\r\nQuick-Ship – North\r\nEngineer\r\n2021 – 2023\r\n"
        variants = role_markup_variants(text, [triple("Quick-Ship – North")])
        self.assertIn("\r\n### Quick-Ship – North\r\n", variants["heading"])
        self.assertIn("\r\n[Quick-Ship – North](", variants["link"])
        self.assertIn("\r\n### [Quick-Ship – North](", variants["heading_link"])
        self.assertEqual(text, variants["restored"])


class PinnedTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.files = 0

    def pin(self, value):
        self.files += 1
        data = value.encode() if isinstance(value, str) else json.dumps(value).encode()
        path = self.root / str(self.files)
        path.write_bytes(data)
        return {"sha256": digest(data), "path": path.name}

    def row(self, quote, **fields):
        return {"source": self.pin(quote), "quote": quote, **fields}


class RequirementTests(PinnedTest):
    def test_dated_decisive_rule_and_alternatives(self):
        matrix = self.pin("Queue A or Queue B. Geographic eligibility addressed separately.")
        fact = self.pin("Uses Queue B. Lives outside the permitted area.")

        def source(snapshot, quote, observed_on, channel="direct"):
            return {"snapshot": snapshot, "quote": quote, "observed_on": observed_on,
                    "scope": {"vacancy_id": "role", "channel": channel}}

        def leaf(key, employer, facts):
            return {"id": key, "force": "mandatory", "employer": [employer], "facts": facts,
                    "applicability": "applies", "applicability_source": employer, "decisive_source": employer,
                    "followup": "Verify this scope on the form."}

        geography = leaf("residence", "letter", [{"source": "geo", "relation": "contradicts"}])
        card = {
            "vacancy_id": "role", "channel": "direct", "profile_version": "profile-v1",
            "coverage": "observed", "matrix": matrix, "as_of": "2026-10-23", "sources": {
                "post": source(matrix, "Queue A or Queue B.", "2026-10-23"),
                "queue": source(fact, "Uses Queue B.", "2026-10-23"),
                "geo": source(fact, "Lives outside the permitted area.", "2026-10-23"),
                "letter": source(self.pin("Only in-region candidates."), "Only in-region candidates.", "2026-10-27"),
            },
            "requirements": [
                {"id": "queue", "op": "OR", "children": [
                    leaf("a", "post", []), leaf("b", "post", [{"source": "queue", "relation": "supports"}]),
                ]},
                geography,
            ],
        }
        first = evaluate_card(self.root, card)
        self.assertEqual("clarify", first["decision"])
        self.assertEqual("confirmed", first["conditions"][0]["status"])
        card["as_of"] = "2026-10-27"
        self.assertEqual("blocker", evaluate_card(self.root, card)["decision"])
        card["sources"]["letter"]["scope"]["channel"] = "other"
        self.assertEqual("clarify", evaluate_card(self.root, card)["decision"])
        card["sources"]["letter"]["quote"] = "Unverified wording"
        with self.assertRaisesRegex(ValueError, "exact excerpt"):
            evaluate_card(self.root, card)

    def test_bounds_exclude_double_counted_overlapping_months(self):
        self.assertEqual((19, 30), months_bounds([
            {"start": "2022", "end": "2023-08"}, {"start": "2023-05", "end": "2024-06"},
        ], date(2024, 6, 30)))


class EvidenceAndReleaseTests(PinnedTest):
    def test_lost_evidence_and_rewording_keep_role_attribution(self):
        role = "Example – Engineer – 2022 – 2025"
        source = self.pin("Reduced load. Created a reliable rollback.")
        before = f"## Summary\nReduced load.\n## Experience\n### {role}\n- Reduced load.\n\n- Created a reliable rollback."
        after = f"## Summary\nSystems engineering.\n## Experience\n### {role}\n- Reduced database load."

        def version(text, anchors):
            pin = self.pin(text)
            return {"text": pin, "kind": "markdown", "audit": self.pin({
                "text_sha256": pin["sha256"], "bullet_decisions": anchors,
            })}

        def anchor(key, text, location="experience"):
            return {"role": role, "location": location, "text": text, "decision": "keep", "evidence_ids": [key]}

        data = {
            "schema_version": 1, "rule_version": "cv-evidence-v1",
            "facts": {"load": {"source": source, "quote": "Reduced load.", "role": role},
                      "rollback": {"source": source, "quote": "Created a reliable rollback.", "role": role}},
            "before": version(before, [anchor("load", "Reduced load.", "summary"),
                                       anchor("load", "Reduced load."),
                                       anchor("rollback", "Created a reliable rollback.")]),
            "after": version(after, [anchor("load", "Reduced database load.")]),
        }
        result = compare_evidence(self.root, data)
        self.assertEqual("lost", result["facts"]["rollback"]["status"])
        self.assertEqual("rewritten", result["facts"]["load"]["status"])
        self.assertEqual(["summary"], result["facts"]["load"]["lost_locations"])
        self.assertTrue(result["facts"]["load"]["exact_text_review_required"])
        quality = self.pin({"final_review": {"document_sha256": {"cv": document_digest(after)}},
                            "cv_audit": {"bullet_decisions": [{"decision": "rewrite", "text": "Reduced database load."}]}})
        claims = self.pin({"claims": [{"document": "cv", "text": "Reduced database load.", "evidence_ids": ["load"]}]})
        data["after"].update(quality=quality, claims=claims)
        self.assertEqual("rewritten", compare_evidence(self.root, data)["facts"]["load"]["status"])
        data["after"]["claims"] = self.pin({"claims": []})
        with self.assertRaisesRegex(ValueError, "exact claim"):
            compare_evidence(self.root, data)

        data["after"] = version(after, [{**anchor("load", "Reduced database load."), "role": "Wrong role"}])
        with self.assertRaisesRegex(ValueError, "exact CV location"):
            compare_evidence(self.root, data)

    def test_release_binds_exact_files_and_retains_prior_receipt(self):
        text, artifact = b"CV\n", b"export bytes"
        versions = {"preparation_context_version": "v3", "profile_version": "candidate-v1"}
        quality = {
            "grounding": {"document_sha256": {"cv": "sha256:" + digest(text)},
                          "preparation_context_version": "v3"},
            "exports": {"cv": {"source_sha256": digest(text), "artifact_sha256": digest(artifact)}},
        }
        receipt = release_receipt(vacancy_id="vacancy", versions=versions, quality=quality, text=text, artifact=artifact)
        self.assertEqual([], verify_release(receipt, text=text, artifact=artifact, versions=versions)["rerun"])
        self.assertEqual(["export_review"], verify_release(receipt, text=text, artifact=b"edit", versions=versions)["rerun"])
        self.assertEqual(["text_review", "export_review"],
                         verify_release(receipt, text=b"CV edited\n", artifact=artifact, versions=versions)["rerun"])
        self.assertEqual(["text_review", "export_review"],
                         verify_release(receipt, text=text, artifact=artifact,
                                        versions=versions, vacancy_id="another-vacancy")["rerun"])
        self.assertEqual([receipt], retain_receipts({"cv_release": receipt}, None))
        with self.assertRaisesRegex(ValueError, "differs from the version reviewed"):
            release_receipt(vacancy_id="vacancy", versions=versions, quality=quality, text=b"edited", artifact=artifact)


class AttemptTests(PinnedTest):
    def test_late_receipt_and_outcomes_do_not_cross_attempts_or_roles(self):
        common = {"confirmation": "confirmed"}
        first = self.row("Portal receipt", id="portal", vacancy_id="r", channel="portal",
                         occurred_on="2026-11-16", observed_on="2026-11-16",
                         material={"binding": "text_projection", "file": self.pin("CV projection")}, **common)
        second = self.row("JOIN receipt", id="join", vacancy_id="r", channel="join",
                          occurred_on="2026-11-18", observed_on="2026-11-19", **common)
        undated = self.row("Evidence of submission", id="undated", vacancy_id="x", channel="direct",
                           observed_on="2026-11-19", **common)
        rejection = self.row("Employer rejection", id="outcome-1", vacancy_id="r", kind="rejection",
                             binding="vacancy_only", occurred_on="2026-11-20", observed_on="2026-11-20")
        other = self.row("Interview for a different vacancy", id="outcome-2", vacancy_id="other",
                         kind="interview_invitation", binding="submission_id", attempt_id="portal",
                         occurred_on="2026-11-20", observed_on="2026-11-20")
        data = {"schema_version": 1, "rule_version": "cv-attempts-v1", "attempts": [first, second, second, undated],
                "outcomes": [rejection, other]}
        early = observe_attempts(self.root, data, as_of="2026-11-18")
        late = observe_attempts(self.root, data, as_of="2026-11-21")
        self.assertEqual(1, early["summary"]["confirmed_attempts"])
        self.assertEqual(3, late["summary"]["confirmed_attempts"])
        self.assertEqual(2, late["summary"]["dated_denominator"])
        self.assertEqual({"binding": "unknown"}, late["attempts"]["join"]["material"])
        self.assertEqual([], late["attempts"]["portal"]["outcomes"])
        self.assertEqual("rejection", late["vacancy_outcomes"]["r"][0]["kind"])
        self.assertIn("outcome-2", late["unresolved_outcomes"])


class RegressionTests(PinnedTest):
    def test_incomplete_windows_preserve_last_known_revision(self):
        summary = source_windows("2026-12-08", {
            "branch": "main", "last_verified": "old-sha", "commits": [
                {"sha": "relevant", "committed_at": "2026-12-07T22:30:00+00:00", "relevant_paths": ["rules.md"]},
                {"sha": "too_late", "committed_at": "2026-12-07T23:30:00+00:00", "relevant_paths": ["rules.md"]},
                {"sha": "dependency", "committed_at": "2026-11-29T10:00:00+00:00", "relevant_paths": []},
            ],
            "windows": {"2026-12-01": {"complete": True}, "2026-11-24": {"complete": True}},
        })
        self.assertEqual(["confirmed", "missing", "unknown", "unknown"], [row["status"] for row in summary["windows"]])
        self.assertEqual("unknown", summary["status"])
        self.assertEqual("old-sha", summary["last_verified"])

    def test_compares_receipt_values_and_preserves_a_missing_replay(self):
        baseline_case = {"case_sha256": "pinned-case", "comparison": "at_least", "value": 10}
        baseline = self.pin({"checked": baseline_case, "unavailable": baseline_case})
        result = compare_regressions(self.root, {
            "schema_version": 1, "rule_version": "cv-regressions-v1", "baseline": baseline,
            "project_revision": "a" * 40, "as_of": "2026-12-08", "sources": {},
            "observations": {"checked": {"status": "measured", "case_sha256": "pinned-case",
                                         "receipt": self.pin({"counts": [9]}), "value_at": ["counts", 0]}},
        })
        self.assertEqual({"regression": 1, "not_repeated": 1}, result["coverage"])
        self.assertEqual(9, result["cases"]["checked"]["current"])

    def test_blind_pilot_all_families_and_rollback_policy(self):
        pairs, key, drafts, reviews = [], {}, {}, {}
        snapshot = self.pin("Versioned approved vacancy evidence")
        for family in ("go", "php", "tech_lead"):
            for index in range(4):
                pair_id = f"{family}-{index}"
                texts = {"blind-1": self.pin("Control."), "blind-2": self.pin("Experimental.")}
                pairs.append({
                    "id": pair_id, "vacancy_id": pair_id, "family": family, "vacancy_snapshot": snapshot,
                    "candidate_snapshot": snapshot, "approval": self.pin({"vacancy_id": pair_id, "approved": True}),
                    "language": "en", "word_limit": 50,
                    "order": ["blind-1", "blind-2"] if index < 2 else ["blind-2", "blind-1"],
                    "texts": texts, "authors": ["author-a", "author-b"],
                })
                key[pair_id] = "blind-1"
                drafts[pair_id] = {"pair_id": pair_id, "reviewer": "reviewer", "scores": [{
                    "blind_id": blind, "text_sha256": texts[blind]["sha256"], "issues": [],
                    "axes": {axis: {"value": value, "reason": "Exact phrase independently assessed"} for axis in AXES},
                } for blind, value in (("blind-1", 3), ("blind-2", 4))]}
        plan = self.pin({
            "schema_version": 1, "model": "chosen-model", "profile": "fixed", "rubric": "five axes",
            "token_budget": 1000, "pairs": pairs,
        })
        reviews.update({key: self.pin({**row, "plan_sha256": plan["sha256"]}) for key, row in drafts.items()})
        data = {"schema_version": 1, "plan": plan, "blind_key": self.pin(key), "reviews": reviews}
        self.assertTrue(evaluate_pilot(self.root, data)["threshold_met"])
        reviews.pop("go-0")
        self.assertFalse(evaluate_pilot(self.root, data)["complete"])
        rule = {"state": "blocking", "regression": True, "false_block": False}
        self.assertEqual("observation", promotion(rule)["state"])
        eligible = {"state": "observation", "owner": "operator", "source": "observed form", "trigger": "exact mismatch",
                    "independent_reproduction": True, "regression": False, "false_block": False, "explicit_approval": True}
        blocked = self.pin({**eligible, "pilot_passed": True})
        self.assertEqual("observation", _promotion(self.root / blocked["path"])["state"])
        reviews["go-0"] = self.pin({**drafts["go-0"], "plan_sha256": plan["sha256"]})
        approved = self.pin({**eligible, "pilot": self.pin(data)})
        self.assertEqual("blocking", _promotion(self.root / approved["path"])["state"])
