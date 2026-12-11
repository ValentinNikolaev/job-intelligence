from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
import uuid
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from jobintel.analysis_publication import (
    materialize_analysis_publication,
    reconcile_analysis_publications,
    save_analysis_publication,
    verified_analysis_remote_revision,
)
from jobintel import storage_bridge
from jobintel.matching import AnalysisResult, AnalysisSummary, MatchAnalyzer, MatchError, build_analysis_pack
from jobintel.models import NormalizedJob
from jobintel.mongodb_storage import MongoStore
from jobintel.registry import Registry
from tests.test_matching_batch import payload


class AnalysisPublicationTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.registry = self.root / "registry"
        self.match_file = self.registry / "jobs" / "first-role" / "match.md"
        self.pack = {
            "pack_sha256": "example-pack",
            "items": [{
                "directory": "first-role",
                "vacancy_id": "first-id",
                "source_url": "https://example.test/first",
                "vacancy": {"metadata": {"company": "Example", "title": "Engineer"}},
            }],
        }
        self.results = {"first-role": payload(82)}
        self.vacancy = {"directory": "first-role", "match": self.results["first-role"]}
        self.analyzer = Mock(model="codex:test")
        self.store = Mock()
        self.store.transaction.side_effect = nullcontext

    def save(self):
        self.store.get.side_effect = lambda collection, key: self.vacancy if collection == "vacancies" else None
        self.store.put.side_effect = lambda collection, key, value, **kw: {
            **value, "_id": key, "revision": 1,
        }
        with patch("jobintel.analysis_publication.publish_analysis_batch") as publish:
            publish.return_value = AnalysisSummary(
                selected=1, analyzed=1,
                published=[AnalysisResult("analyzed", "first-id", "first-role", 82)],
            )
            summary, publication = save_analysis_publication(
                self.store, self.pack, self.results, self.analyzer, minimum_score=65,
            )
        publish.assert_called_once_with(self.pack, self.results, self.analyzer, write_markdown=False)
        self.store.get.side_effect = None
        self.assertEqual(1, summary.analyzed)
        self.assertFalse(self.match_file.exists())
        self.assertEqual("analysis-publication:example-pack", publication["_id"])
        return publication

    def test_recover_after_outbox_failure_until_remote_proof_exists(self) -> None:
        publication = self.save()
        self.store.put.reset_mock()
        self.store.get.return_value = self.vacancy
        self.store.list.return_value = [publication]
        with patch("jobintel.analysis_publication.enqueue_notification", side_effect=OSError("disk")):
            with self.assertRaisesRegex(OSError, "disk"):
                materialize_analysis_publication(self.store, publication, self.root, self.registry)

        with patch("jobintel.analysis_publication._git_blob", return_value=None):
            self.assertEqual((1, 0), reconcile_analysis_publications(self.store, self.root, self.registry, "base"))
        self.store.put.assert_not_called()
        outbox = next((self.root / "notifications/telegram/outbox").glob("*.json"))
        self.assertIn("82/100", self.match_file.read_text(encoding="utf-8"))

        with patch("jobintel.analysis_publication._git_blob") as blob:
            references = {
                self.match_file.relative_to(self.root).as_posix(): self.match_file.read_bytes(),
                outbox.relative_to(self.root).as_posix(): outbox.read_bytes(),
            }
            blob.side_effect = lambda root, revision, path: references.get(path)
            self.assertEqual((0, 1), reconcile_analysis_publications(self.store, self.root, self.registry, "published"))
        self.store.put.assert_called_once_with(
            "operational_logs", publication["_id"], {"payload": {
                "request_sha256": publication["payload"]["request_sha256"],
                "published_revision": "published",
            }}, expected_revision=1,
        )

    def test_recovery_uses_newer_match_without_sending_old_alert(self) -> None:
        publication = self.save()
        self.store.get.return_value = {"directory": "first-role", "match": payload(40)}
        self.store.list.return_value = [publication]
        with patch("jobintel.analysis_publication._git_blob", return_value=None):
            self.assertEqual((1, 0), reconcile_analysis_publications(self.store, self.root, self.registry, "base"))
        self.assertIn("40/100", self.match_file.read_text(encoding="utf-8"))
        self.assertFalse((self.root / "notifications/telegram/outbox").exists())

    def test_recovery_reports_a_superseded_manifest_left_by_a_failed_attempt(self) -> None:
        publication = self.save()
        self.store.get.return_value = self.vacancy
        outbox = materialize_analysis_publication(self.store, publication, self.root, self.registry)

        self.store.get.return_value = {"directory": "first-role", "match": payload(40)}
        self.store.list.return_value = [publication]
        with patch("jobintel.analysis_publication._git_blob", return_value=None):
            with self.assertRaisesRegex(MatchError, "superseded Telegram manifest"):
                reconcile_analysis_publications(self.store, self.root, self.registry, "base")
        self.assertTrue(outbox.is_file())
        self.assertIn("82/100", self.match_file.read_text(encoding="utf-8"))

    def test_replay_reuses_a_saved_batch_and_rejects_replaced_results(self) -> None:
        publication = self.save()
        self.store.get.return_value = publication
        with patch("jobintel.analysis_publication.publish_analysis_batch") as publish:
            summary, recovered = save_analysis_publication(
                self.store, self.pack, self.results, self.analyzer, minimum_score=65,
            )
            self.assertEqual(1, summary.skipped)
            self.assertEqual(publication, recovered)
            with self.assertRaisesRegex(MatchError, "different results"):
                save_analysis_publication(
                    self.store, self.pack, {"first-role": payload(90)}, self.analyzer, minimum_score=65,
                )
        publish.assert_not_called()

    def test_remote_revision_missing_from_checkout_requires_refresh(self) -> None:
        revision = "a" * 40
        remote = [b'{"nameWithOwner":"example/jobs","defaultBranchRef":{"name":"main"}}', revision.encode()]
        with patch("scripts.finalize_repository.gh", side_effect=remote), patch(
            "jobintel.analysis_publication.subprocess.run", return_value=subprocess.CompletedProcess([], 128, b""),
        ):
            with self.assertRaisesRegex(MatchError, "not available locally; refresh"):
                verified_analysis_remote_revision(self.root)

    def test_recovery_rejects_artifacts_left_by_another_attempt(self) -> None:
        remote = [b'{"nameWithOwner":"example/jobs","defaultBranchRef":{"name":"main"}}', b"a" * 40]
        responses = [
            subprocess.CompletedProcess([], 0, b""),
            subprocess.CompletedProcess([], 0, b"?? notifications/telegram/outbox/\n"),
        ]
        with patch("scripts.finalize_repository.gh", side_effect=remote), patch(
            "jobintel.analysis_publication.subprocess.run", side_effect=responses,
        ):
            with self.assertRaisesRegex(MatchError, "requires a clean worktree"):
                verified_analysis_remote_revision(self.root)


@unittest.skipUnless(os.environ.get("JOBINTEL_TEST_MONGODB_URI"), "Mongo replica-set test environment is required")
class MongoAnalysisPublicationTests(unittest.TestCase):
    def test_journal_write_failure_rolls_back_matches_without_writing_markdown(self) -> None:
        store = MongoStore(os.environ["JOBINTEL_TEST_MONGODB_URI"], f"jobintel_test_{uuid.uuid4().hex}")
        self.addCleanup(store.close)
        self.addCleanup(store.client.drop_database, store.database_name)
        store.ensure_schema()
        with tempfile.TemporaryDirectory() as temporary, patch.object(storage_bridge, "get_store", return_value=store):
            root = Path(temporary)
            registry = Registry(root / "registry")
            profile = root / "profile.md"
            profile.write_text("Backend engineer.", encoding="utf-8")
            vacancy = registry.upsert(
                NormalizedJob("direct", "one", "https://example.test/one", "Backend", "Example", "Build APIs.")
            )
            pack = build_analysis_pack(registry.root, [profile], model="codex:test").to_dict()
            analyzer = MatchAnalyzer(registry.root, [profile], Mock(model="codex:test"))
            results = {vacancy.directory: payload(82)}
            original_put = store.put

            def put(collection, key, value, **kwargs):
                if collection == "operational_logs" and key.startswith("analysis-publication:"):
                    raise OSError("journal unavailable")
                return original_put(collection, key, value, **kwargs)

            with store.lease("test:analysis-publication"), patch.object(store, "put", side_effect=put):
                with self.assertRaisesRegex(OSError, "journal unavailable"):
                    save_analysis_publication(store, pack, results, analyzer, minimum_score=65)

            self.assertIsNone(store.get("vacancies", vacancy.vacancy_id).get("match"))
            self.assertFalse((registry.jobs_dir / vacancy.directory / "match.md").exists())
