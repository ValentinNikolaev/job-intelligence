from __future__ import annotations

import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from jobintel.storage_cli import _run_storage


LOCAL = "mongodb://127.0.0.1:27018/?replicaSet=rs0"


class RestoreTargetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.args = Namespace(
            operation="restore", input=Path("backup"), database="jobintel_restore_synthetic",
            artifact_output=Path("restored"), output=None,
        )

    def test_refuses_unisolated_uri_before_opening_a_client(self) -> None:
        for uri, production in (
            ("mongodb://remote.example.test:27017/", ""),
            ("mongodb+srv://remote.example.test/", ""),
            (LOCAL, LOCAL),
        ):
            with self.subTest(uri=uri), patch(
                "jobintel.storage_cli.bridge.resource_environment",
                return_value={"JOBINTEL_TEST_MONGODB_URI": uri, "MONGODB_URI": production},
            ), patch("jobintel.mongodb_storage.MongoStore") as store, patch("jobintel.backup.restore_backup") as restore:
                self.assertEqual(1, _run_storage(self.args, Path.cwd(), None))
                store.assert_not_called()
                restore.assert_not_called()

    def test_requires_rs0_before_restoring_and_connects_directly(self) -> None:
        with patch(
            "jobintel.storage_cli.bridge.resource_environment", return_value={"JOBINTEL_TEST_MONGODB_URI": LOCAL},
        ), patch("jobintel.mongodb_storage.MongoStore") as store, patch(
            "jobintel.backup.restore_backup", return_value={"ok": True},
        ) as restore:
            server = store.return_value
            server.client.admin.command.return_value = {"setName": "other"}
            self.assertEqual(1, _run_storage(self.args, Path.cwd(), None))
            restore.assert_not_called()

            server.client.admin.command.return_value = {"setName": "rs0"}
            self.assertEqual(0, _run_storage(self.args, Path.cwd(), None))
            store.assert_called_with(LOCAL, self.args.database, direct_connection=True)
            restore.assert_called_once_with(server, self.args.input, artifact_output=self.args.artifact_output)
