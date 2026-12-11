from __future__ import annotations

import re
import unittest
from pathlib import Path


class WorkflowContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.project_root = Path(__file__).resolve().parents[1]

    def _read(self, relative_path: str) -> str:
        return (self.project_root / relative_path).read_text(encoding="utf-8")

    @staticmethod
    def _flat(text: str) -> str:
        return re.sub(r"\s+", " ", text).strip()

    def test_manual_skill_uses_direct_single_vacancy_analysis(self) -> None:
        source = self._read("skills/manual-vacancy-application/SKILL.md")
        distributed = self._read(
            ".agents/skills/manual-vacancy-application/SKILL.md"
        )

        self.assertEqual(source, distributed)
        self.assertNotIn("manual-job-intake", source)
        self.assertIn("python run.py add-manual --input <draft.yaml>", source)
        self.assertIn("python run.py analyze <vacancy-directory>", source)
        self.assertIn("Do not run triage", source)
        self.assertIn("`pending analyze all`", source)
        self.assertIn("`analyze-batch`", source)

    def test_shared_manual_contract_does_not_use_the_scheduled_queue(self) -> None:
        contract = self._read("prompts/job-intelligence-workflow.md")
        manual_section = contract.split("### `manual-application`", 1)[1].split(
            "### `scheduled-analysis`", 1
        )[0]

        self.assertIn("python run.py analyze <directory>", manual_section)
        self.assertIn("Do not run triage", manual_section)
        self.assertIn("`pending analyze all`", manual_section)
        self.assertIn("`analyze-batch`", manual_section)
        self.assertIn("python run.py validate-application <directory>", manual_section)

    def test_git_preflight_happens_once_before_model_work(self) -> None:
        contract = self._read("prompts/job-intelligence-workflow.md")
        workflow_skill = self._read(
            ".agents/skills/job-intelligence-workflow/SKILL.md"
        )

        self.assertIn("## One-time repository preflight", contract)
        self.assertIn("scripts/finalize_repository.py preflight", contract)
        self.assertIn("scripts/finalize_repository.py review", contract)
        self.assertIn("`gh` for remote inspection", contract)
        self.assertIn("integration changes reviewed files", contract)
        self.assertIn("one-time repository preflight", workflow_skill)

    def test_application_contract_has_bounded_research_and_output(self) -> None:
        prompt = self._read("prompts/vacancy-application.md")
        prepare = self._read(
            ".agents/skills/job-intelligence-workflow/references/prepare.md"
        )

        self.assertIn("Required minimums are 400 words for `cv_markdown`", prompt)
        self.assertIn("300 for `cover_letter_markdown`", prompt)
        self.assertIn("700 for `analysis_markdown`", prompt)
        self.assertIn("800 for `interview_preparation_markdown`", prompt)
        self.assertIn("targets are", prompt)
        self.assertIn("400–650, 300–450, 700–900, and 800–1000", prompt)
        self.assertIn("Summary` must be one concise paragraph of 50–110 words", prompt)
        self.assertIn("internal evidence markers", prompt)
        self.assertIn("Hard ceilings are 800 words for the CV", prompt)
        self.assertIn("at most two primary", prompt)
        self.assertIn("one research pass", prompt)
        self.assertIn("at most two primary", prepare)
        self.assertIn("python run.py validate-application <vacancy-directory>", prepare)

    def test_senior_cv_contract_rejects_routine_baseline_framing(self) -> None:
        prompt = self._read("prompts/vacancy-application.md")
        knowledge = self._read("config/cv-editorial-knowledge.yaml")
        quality = self._read("docs/application-quality.md")

        self.assertIn("senior_editorial_filter", knowledge)
        self.assertIn("routine operational ownership is not a differentiator", prompt)
        self.assertIn("mode: independent", prompt)
        self.assertIn("candidate-owned contribution", prompt)
        self.assertIn("routine baseline", quality)
        self.assertIn("mode: independent", quality)

    def test_quality_contract_requires_two_wave_receipt_and_grounded_cover_letter(self) -> None:
        source = self._read("jobintel/applications.py")
        for token in (
            "QUALITY_CONTRACT_VERSION = 3",
            "quality.yaml",
            "research.md",
            "evidence-map.md",
            "requirements-risks.md",
            "write-cover-letter",
            "workbench_complete",
            "evidence_stories",
            "company_motivation",
            "quality_contract_version",
        ):
            self.assertIn(token, source)
        for minimum in ("400", "300", "700", "800"):
            self.assertIn(minimum, source)

    def test_prepare_reuses_approved_analysis_profile_without_relabeling(self) -> None:
        prepare = self._read(
            ".agents/skills/job-intelligence-workflow/references/prepare.md"
        )
        shared = self._read("prompts/job-intelligence-workflow.md")
        combined = self._flat(f"{prepare} {shared}")

        self.assertIn("approved analysis profile", combined)
        self.assertIn("Preserve both model labels", combined)
        self.assertRegex(combined, r"(?i)(?:do not|never).{0,100}(?:relabel|model label)")

    def test_preparation_defaults_to_three_documents_and_conditions_letter_work(self) -> None:
        paths = (
            "AGENTS.md",
            ".agents/skills/job-intelligence-workflow/SKILL.md",
            ".agents/skills/job-intelligence-workflow/references/prepare.md",
            "prompts/vacancy-application.md",
        )
        combined = self._flat("\n".join(self._read(path) for path in paths))

        self.assertIn("Default scope: CV, application analysis and interview preparation", combined)
        self.assertIn("only for a required form field", combined)
        self.assertIn("email-only application", combined)
        self.assertIn("company's evidenced language", combined)
        self.assertIn("naturalness rating of at least 90/100", combined)
        self.assertIn("--document", combined)
        for document in ("cv", "cover-letter", "analysis", "interview-preparation"):
            self.assertIn(document, combined)
        self.assertRegex(combined, r"(?i)preserve.{0,100}(?:other|unselected)")
        self.assertRegex(combined, r"(?i)every.{0,80}Experience role.{0,120}Technologies")

    def test_final_repository_checks_run_once(self) -> None:
        contract = self._read("prompts/job-intelligence-workflow.md")
        workflow_skill = self._read(
            ".agents/skills/job-intelligence-workflow/SKILL.md"
        )
        manual_skill = self._read(
            ".agents/skills/manual-vacancy-application/SKILL.md"
        )

        for text in (contract, workflow_skill, manual_skill):
            self.assertIn("exactly once", text)
        self.assertRegex(contract, r"Repeat only a\s+specific failed check")

    def test_codex_commits_use_human_written_diff_specific_subjects(self) -> None:
        contract = self._read("prompts/job-intelligence-workflow.md")
        scheduled = self._read("prompts/scheduled-analyze.md")
        workflow_skill = self._read(
            ".agents/skills/job-intelligence-workflow/SKILL.md"
        )

        for text in (contract, scheduled, workflow_skill):
            self.assertIn("human-written", text)
            self.assertRegex(text, r"(?:staged|complete) diff")
            self.assertIn("GitHub Actions templates", text)
            self.assertIn("generic `update data`", text)

    def test_scheduled_analysis_uses_tracked_telegram_outbox(self) -> None:
        scheduled = self._read("prompts/scheduled-analyze.md")
        workflow = self._read(".github/workflows/job-intelligence-telegram.yml")

        self.assertIn("notifications/telegram/outbox/", scheduled)
        self.assertIn("prepare_min_score", scheduled)
        self.assertIn("Do not invoke `scripts/notify_telegram.py`", scheduled)
        self.assertIn('"notifications/telegram/outbox/**"', workflow)
        self.assertIn("TELEGRAM_BOT_TOKEN", workflow)
        self.assertIn("deliver_telegram_outbox.py", workflow)

    def test_collection_push_race_queues_one_clean_rerun(self) -> None:
        workflow = self._read(".github/workflows/job-intelligence-collection.yml")

        self.assertIn("actions: write", workflow)
        self.assertIn("push_retry_count", workflow)
        self.assertIn("PUSH_RETRY_COUNT", workflow)
        helper = self._read(".github/scripts/retry-collection.sh")
        self.assertIn("job-intelligence-collection.yml/dispatches", helper)
        self.assertIn('push_retry_count: "1"', helper)
        self.assertIn('Authorization: Bearer $GITHUB_TOKEN', helper)
        self.assertIn("refusing to queue another run", helper)
        self.assertLess(helper.index("exit 2"), helper.index("curl "))
        self.assertNotIn("--retry", helper)
        self.assertEqual(2, workflow.count("GITHUB_TOKEN: ${{ github.token }}"))
        self.assertEqual(2, workflow.count("bash .github/scripts/retry-collection.sh"))
        self.assertIn("if: ${{ !inputs.retry_probe }}", workflow)
        self.assertIn("github.ref == 'refs/heads/main'", workflow)
        retry = workflow.split('bash .github/scripts/retry-collection.sh "$branch"', 1)[1]
        retry = retry.split("- name: Revoke temporary Atlas runner access", 1)[0].strip()
        self.assertIn("This run did not publish its changes", retry)
        self.assertTrue(retry.endswith("exit 1"))
        self.assertNotIn("git rebase", workflow)

    def test_collection_workflow_has_bounded_safety_limits_and_gates_collection(self) -> None:
        workflow = self._read(".github/workflows/job-intelligence-collection.yml")

        self.assertIn("timeout-minutes: 75", workflow)
        self.assertIn("timeout-minutes: 45", workflow)
        self.assertIn("--lock-timeout-seconds 90", workflow)
        # Collection is intentionally soft only for its dedicated source-failure
        # status; the deterministic gate must still inspect its outcome.
        self.assertRegex(self._read(".github/scripts/run-and-report.sh"), r"status.*-eq 75")
        gate = workflow.split("- name: Gate deterministic workflow", 1)[1]
        self.assertRegex(gate, r"steps\.collect\.outcome")

    def test_collection_workflow_uses_one_combined_mongodb_report(self) -> None:
        workflow = self._read(".github/workflows/job-intelligence-collection.yml")

        self.assertEqual(1, workflow.count("python run.py api workflow-report"))
        for superseded in (
            "python run.py api workflow-summary",
            "python run.py api workflow-limits",
            "python run.py api queues analyze",
            "python run.py api queues prepare",
            "python run.py api source-usage",
            "python run.py top 20",
        ):
            self.assertNotIn(superseded, workflow)
        gate = workflow.split("- name: Gate deterministic workflow", 1)[1]
        self.assertIn("steps.workflow_report.outcome", gate)

    def test_collection_fetches_before_writer_lock_and_preserves_storage_failures(self) -> None:
        source = self._read("jobintel/cli.py")
        collection_start = source.index('if target == "all":')
        collection = source[source.rfind("def ", 0, collection_start):source.index("def _run_collector", collection_start)]

        lock_at = collection.index("workflow_lock(", collection.index('if target == "all":'))
        self.assertLess(collection.index("_collect_selected_jobs"), lock_at)
        self.assertIn("StorageError", collection)
        self.assertRegex(collection, r"(?i)(?:source|collector).{0,80}(?:exit|code)")

    def test_two_wave_preparation_has_parallel_parts_handoff_and_cv_barrier(self) -> None:
        prepare = self._flat(
            self._read(
                ".agents/skills/job-intelligence-workflow/references/prepare.md"
            )
        )
        application_prompt = self._flat(self._read("prompts/vacancy-application.md"))
        combined = f"{prepare} {application_prompt}"

        self.assertRegex(combined, r"(?i)wave 1.{0,300}parallel")
        self.assertRegex(
            combined,
            r"\.codex-work/application/<[^>]+>/parts/",
        )
        for filename in ("research.md", "evidence-map.md", "requirements-risks.md"):
            self.assertIn(filename, combined)
        self.assertRegex(
            combined,
            r"(?i)(?:coordinating|main) agent.{0,300}"
            r"(?:write|synthesi[sz]e|finali[sz]e).{0,120}(?:final.{0,40})?`cv\.md`",
        )
        self.assertRegex(
            combined,
            r"(?i)(?:wave 2.{0,160}(?:only after|cannot start before).{0,100}"
            r"(?:final )?cv|`cv\.md`.{0,180}(?:barrier|wave 2))",
        )

    def test_two_wave_preparation_assigns_wave_two_outputs_exclusively(self) -> None:
        prepare = self._flat(
            self._read(
                ".agents/skills/job-intelligence-workflow/references/prepare.md"
            )
        )
        contract = self._flat(self._read("prompts/job-intelligence-workflow.md"))
        combined = f"{prepare} {contract}"

        self.assertRegex(combined, r"(?i)wave 2.{0,300}parallel")
        for filename in ("cover-letter.md", "interview-preparation.md", "analysis.md"):
            self.assertIn(filename, combined)
        self.assertIn("$write-cover-letter", combined)
        self.assertRegex(combined, r"(?i)exclusive.{0,100}(?:owner|ownership)")

    def test_two_wave_preparation_routes_minimal_inputs(self) -> None:
        prepare = self._flat(
            self._read(
                ".agents/skills/job-intelligence-workflow/references/prepare.md"
            )
        )
        application_prompt = self._flat(self._read("prompts/vacancy-application.md"))
        combined = f"{prepare} {application_prompt}"

        self.assertIn("not the full source CV", combined)
        self.assertIn("performs no web research", combined)
        self.assertRegex(
            combined,
            r"(?i)evidence-map\.md.{0,220}(?:complete|full).{0,80}"
            r"(?:proposed |draft )?cv",
        )
        self.assertIn("only the candidate evidence needed", combined)
        self.assertIn("Do not let a role reread unneeded candidate sources", combined)

    def test_two_wave_preparation_finalizes_once_with_safe_fallback(self) -> None:
        paths = (
            ".agents/skills/job-intelligence-workflow/references/prepare.md",
            ".agents/skills/manual-vacancy-application/SKILL.md",
            "prompts/job-intelligence-workflow.md",
            "prompts/vacancy-application.md",
        )
        combined = self._flat("\n".join(self._read(path) for path in paths))

        self.assertRegex(combined, r"(?i)(?:one|single).{0,80}cross-file")
        self.assertRegex(
            combined,
            r"(?i)(?:validate-application.{0,120}\bonce\b|\bonce\b.{0,120}validate-application)",
        )
        self.assertRegex(
            combined,
            r"(?i)(?:python run\.py prepare.{0,160}\bonce\b|\bonce\b.{0,160}python run\.py prepare)",
        )
        self.assertRegex(combined, r"(?i)(?:subagents|slots).{0,120}unavailable")
        self.assertRegex(combined, r"(?i)sequential")
        self.assertRegex(
            combined,
            r"(?i)(?:vacancy isolation|isolat(?:e|ed|ion).{0,180}vacanc|"
            r"vacanc.{0,180}(?:do not|never).{0,80}(?:reuse|share))",
        )

    def test_read_only_scheduled_jobs_refresh_canonical_repository_through_preflight(self) -> None:
        for path in ("prompts/database-backup.md", "prompts/google-sheets-sync.md"):
            prompt = self._read(path)
            self.assertIn("scripts/finalize_repository.py preflight", prompt)
            self.assertIn("ValentinNikolaev", prompt)
            self.assertNotIn("repo sync", prompt)

    def test_sheets_sync_allows_a_verified_runtime_outside_an_isolated_worktree(self) -> None:
        prompt = self._read("prompts/google-sheets-sync.md")

        self.assertIn("isolated managed worktree", prompt)
        self.assertIn("already provisioned Python 3.11+", prompt)
        self.assertIn("parent checkout's provisioned runtime is allowed", prompt)
        self.assertIn("must never be copied into the worktree", prompt)
        self.assertIn("Record the executable and version in the receipt", prompt)
        self.assertIn("do not install packages during an unattended run", prompt)


if __name__ == "__main__":
    unittest.main()
