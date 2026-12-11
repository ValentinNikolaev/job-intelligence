from __future__ import annotations

import json
import re
import unittest
from contextlib import contextmanager, redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch


class CollectionSafetyContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.root = Path(__file__).resolve().parents[1]

    def _read(self, path: str) -> str:
        return (self.root / path).read_text(encoding="utf-8")

    def test_run_and_report_softens_only_dedicated_source_error_code(self) -> None:
        script = self._read(".github/scripts/run-and-report.sh")
        self.assertRegex(script, r"failure_mode.*soft")
        self.assertRegex(script, r'\[ "\$status" \] -eq 75|\[ "\$status" -eq 75')
        # A generic soft-mode branch would hide storage, lease, or deterministic
        # failures and is expressly outside the collection safeguard contract.
        self.assertNotRegex(script, r'if \[ "\$status" -ne 0 \].*failure_mode.*soft.*exit 0')

    def test_collection_reports_committed_store_counts_without_git_diff(self) -> None:
        from jobintel.models import CollectorSummary
        from jobintel.storage_contract import StorageError

        class Empty:
            def fetch(self):
                return []

        with TemporaryDirectory() as temporary:
            output = Path(temporary) / "collection.json"
            args = ("--collection-summary", str(output))
            self.assertEqual(0, self._main_with(
                Empty(), store_result=CollectorSummary(source="fake", created=3, rejected=8), extra_args=args,
            ))
            self.assertEqual({"created": 3, "rejected": 8}, json.loads(output.read_text(encoding="utf-8")))
            output.unlink()
            self.assertEqual(1, self._main_with(Empty(), store_error=StorageError("write failed"), extra_args=args))
            self.assertFalse(output.exists())

    def test_collection_workflow_does_not_use_hour_long_lock_wait(self) -> None:
        workflow = self._read(".github/workflows/job-intelligence-collection.yml")
        self.assertNotIn("--lock-timeout-seconds 3600", workflow)
        self.assertEqual(2, len(re.findall(r"--lock-timeout-seconds(?:=| )90", workflow)))

    def _main_with(
        self,
        collector,
        *,
        store_error=None,
        lock_error=None,
        lock_enter=None,
        usage_error=None,
        additional_collectors=None,
        store_result=None,
        extra_args=(),
    ):
        import jobintel.cli as cli

        registry = MagicMock()
        rejected = MagicMock()
        usage = MagicMock()
        if usage_error:
            usage.record_many.side_effect = usage_error
        lock = MagicMock()
        lock.__enter__.side_effect = lock_enter or lock_error
        lock.__exit__.return_value = False

        def store(name, summary, jobs, registry, rejected, **kwargs):
            if store_error is not None:
                raise store_error
            return store_result if store_result is not None else summary

        store_patch = patch.object(cli, "_store_collected_jobs", side_effect=store)
        collectors = {"fake": collector, **(additional_collectors or {})}
        with patch.object(cli, "load_env", return_value={}), patch.object(
            cli, "discover_collectors", return_value=collectors
        ), patch.object(cli, "Registry", return_value=registry), patch.object(
            cli, "RejectedRegistry", return_value=rejected
        ), patch.object(cli, "ApiUsageLog", return_value=usage), patch.object(
            cli, "load_retry_rules", return_value=()
        ), patch.object(cli.op, "project_root", return_value=self.root), patch.object(
            cli, "workflow_lock", return_value=lock
        ), store_patch:
            return cli.main([
                "all" if additional_collectors else "fake", "--sources", str(self.root / "sources"),
                "--registry", str(self.root / "registry"), *extra_args,
            ])

    def test_complete_source_outage_is_fatal(self) -> None:
        class Failing:
            def fetch(self):
                raise RuntimeError("temporary source outage")

        self.assertEqual(1, self._main_with(Failing()))

    def test_idle_alert_collector_does_not_mask_an_outage(self) -> None:
        from jobintel.job_alerts import JobAlertCollector

        class Failing:
            def fetch(self):
                raise RuntimeError("temporary source outage")

        with TemporaryDirectory() as temporary:
            missing = Path(temporary) / "alerts.json"
            idle = JobAlertCollector({"LINKEDIN_INPUT": str(missing)}, "linkedin")
            self.assertEqual(1, self._main_with(Failing(), additional_collectors={"linkedin": idle}))
            self.assertEqual(0, self._main_with(idle))

    def test_partial_composite_source_failure_returns_tolerated_exit(self) -> None:
        class PartiallyFailing:
            sources_total = 3
            sources_failed = 1
            errors = 1

            def fetch(self):
                return []

        self.assertEqual(75, self._main_with(PartiallyFailing()))

    def test_fetch_completes_before_writer_lock_entry(self) -> None:
        events: list[str] = []

        class Empty:
            def fetch(self):
                events.append("fetch")
                return []

        def enter_lock():
            events.append("lock")

        self.assertEqual(0, self._main_with(Empty(), lock_enter=enter_lock))
        self.assertEqual(["fetch", "lock"], events)

    def test_persistence_and_lock_failures_are_fatal(self) -> None:
        class Empty:
            def fetch(self):
                return []

        from jobintel.storage_contract import StorageError
        self.assertEqual(1, self._main_with(Empty(), store_error=StorageError("write failed")))
        self.assertEqual(1, self._main_with(Empty(), lock_error=RuntimeError("lock failed")))

    def test_api_usage_failure_is_fatal(self) -> None:
        class Empty:
            def fetch(self):
                return []

        from jobintel.storage_contract import StorageError

        self.assertEqual(1, self._main_with(Empty(), usage_error=StorageError("usage failed")))

    def test_per_row_storage_error_is_not_converted_to_source_error(self) -> None:
        import jobintel.cli as cli
        from jobintel.models import CollectorSummary, NormalizedJob
        from jobintel.storage_contract import StorageLeaseError

        job = NormalizedJob(
            source="test",
            source_job_id="job-1",
            source_url="https://example.test/jobs/1",
            title="PHP Backend Engineer",
            company="Example",
            description="Build PHP services.",
        )
        registry = MagicMock()
        registry.upsert.side_effect = StorageLeaseError("lease lost")

        with patch.object(cli.op, "get_store", return_value=None), self.assertRaises(StorageLeaseError):
            cli._store_collected_jobs(
                "test",
                CollectorSummary(source="test", fetched=1),
                [job],
                registry,
                MagicMock(),
            )

    def test_store_phase_emits_structured_timing_events(self) -> None:
        import jobintel.cli as cli
        from jobintel.models import CollectorSummary, NormalizedJob, UpsertResult

        job = NormalizedJob(
            source="test",
            source_job_id="job-1",
            source_url="https://example.test/jobs/1",
            title="PHP Backend Engineer",
            company="Example",
            description="Build PHP services.",
        )
        registry = MagicMock()
        registry.upsert.return_value = UpsertResult("unchanged", "vacancy-1", "example")
        stderr = StringIO()

        with patch.object(cli.op, "get_store", return_value=None), redirect_stderr(stderr):
            result = cli._store_collected_jobs(
                "test",
                CollectorSummary(source="test", fetched=1),
                [job],
                registry,
                MagicMock(),
            )

        self.assertEqual(1, result.unchanged)
        events = [json.loads(line) for line in stderr.getvalue().splitlines()]
        self.assertEqual("collector.store.started", events[0]["event"])
        self.assertEqual("collector.store.finished", events[-1]["event"])
        progress = next(event for event in events if event["event"] == "collector.store.progress")
        self.assertEqual((1, 1), (progress["processed"], progress["total"]))
        self.assertEqual("completed", events[-1]["status"])
        self.assertEqual(1, events[-1]["unchanged"])
        self.assertGreaterEqual(events[-1]["elapsed_ms"], 0)

    def test_bulk_commit_failure_does_not_report_staged_successes(self) -> None:
        import jobintel.cli as cli
        from jobintel.models import CollectorSummary, NormalizedJob, UpsertResult
        from jobintel.storage_contract import StorageConflictError

        @contextmanager
        def failed_batch(*args, **kwargs):
            yield None
            raise StorageConflictError("bulk commit failed")

        registry = MagicMock()
        registry.upsert.return_value = UpsertResult("created", "one", "one")
        summary = CollectorSummary(source="test")
        job = NormalizedJob("test", "one", "https://example.test/one", "PHP Engineer", "Example", "PHP backend")
        with patch.object(cli.op, "vacancy_batch", failed_batch), self.assertRaises(StorageConflictError):
            cli._store_collected_jobs("test", summary, [job], registry, MagicMock())
        self.assertEqual(0, summary.created)


if __name__ == "__main__":
    unittest.main()
