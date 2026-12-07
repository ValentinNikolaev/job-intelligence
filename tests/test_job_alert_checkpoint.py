import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path

from jobintel.job_alerts import JobAlertCollector
from scripts.stage_job_alert import stage_card


def linkedin_card():
    url = "https://www.linkedin.com/jobs/view/1234/"
    text = "Go Engineer\nExample Ltd\nItaly\nHybrid\nBuild APIs in Go."
    return {
        "schema_version": 2,
        "emails": [{
            "message_id": "test-message",
            "sender": "jobalerts-noreply@linkedin.com",
            "subject": "Go jobs",
            "received_at": "2026-12-07T08:30:00+00:00",
            "body_text": f"Go Engineer\nExample Ltd\n{url}",
            "jobs": [{
                "title": "Go Engineer",
                "company": "Example Ltd",
                "source_url": url,
                "description": text,
                "posting_text": text,
                "location": "Italy",
                "remote_working": "Hybrid",
            }],
        }],
    }


class JobAlertCheckpointTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_checkpoint_can_be_read_by_a_fresh_collector(self):
        payload = linkedin_card()
        path = stage_card(payload, "linkedin", self.root)
        self.assertEqual(path.parent, self.root / "linkedin" / "1234")
        self.assertEqual(json.loads(path.read_bytes()), payload)
        record, = JobAlertCollector({"LINKEDIN_INPUT": str(path)}, "linkedin").fetch()
        self.assertEqual(record.source_job_id, "1234")
        self.assertEqual(record.source_metadata["description_scope"], "posting_text")
        self.assertEqual(record.source_metadata["remote_working"], "Hybrid")
        self.assertIsNone(record.remote)

    def test_invalid_or_unrendered_card_leaves_no_checkpoint(self):
        for alter in (
            lambda email: email["jobs"][0].update(location="France"),
            lambda email: email["jobs"][0].pop("posting_text"),
            lambda email: email["jobs"].append(email["jobs"][0]),
        ):
            payload = linkedin_card()
            alter(payload["emails"][0])
            with self.assertRaises(ValueError):
                stage_card(payload, "linkedin", self.root)
            self.assertEqual(list(self.root.iterdir()), [])

    def test_retries_and_concurrent_captures_preserve_complete_evidence(self):
        first = linkedin_card()
        changed = deepcopy(first)
        changed["emails"][0]["jobs"][0]["posting_text"] += "\nBenefits"
        with ThreadPoolExecutor(max_workers=3) as executor:
            paths = list(executor.map(
                lambda payload: stage_card(payload, "linkedin", self.root),
                [first, changed, first],
            ))
        self.assertEqual(paths[0], paths[2])
        self.assertNotEqual(paths[0], paths[1])
        self.assertEqual(json.loads(paths[0].read_bytes()), first)
        self.assertEqual(json.loads(paths[1].read_bytes()), changed)
        self.assertCountEqual(paths[0].parent.iterdir(), paths[:2])
