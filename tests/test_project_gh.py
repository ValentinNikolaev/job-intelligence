from __future__ import annotations

import os
import unittest
from subprocess import CompletedProcess
from unittest.mock import patch

from jobintel import project_gh


def result(stdout=b"", *, code=0, stderr=b""):
    return CompletedProcess([], code, stdout, stderr)


class ProjectGitHubIdentityTests(unittest.TestCase):
    def test_selects_only_named_local_profile_and_removes_ambient_tokens(self):
        with patch.dict(os.environ, {"GH_TOKEN": "wrong", "GITHUB_TOKEN": "bot", "GH_REPO": "other/repo"}, clear=True):
            with patch.object(project_gh, "_run", side_effect=[
                result(b"personal "), result(b"valentinnikolaev "), result(b"fixture"),
            ]) as shell:
                self.assertEqual(b"fixture", project_gh.run_gh("repo", "view"))

        lookup, identity, command = shell.call_args_list
        self.assertEqual(("auth", "token", "--hostname", "github.com", "--user", "ValentinNikolaev"), lookup.args)
        self.assertEqual(("api", "user", "--hostname", "github.com", "--jq", ".login"), identity.args)
        self.assertEqual(("repo", "view"), command.args)
        self.assertEqual("personal", command.kwargs["env"]["GH_TOKEN"])
        self.assertNotIn("GITHUB_TOKEN", command.kwargs["env"])
        self.assertEqual("ValentinNikolaev/job-intelligence", command.kwargs["env"]["GH_REPO"])

    def test_stored_token_belonging_to_a_different_account_stops_before_operation(self):
        with patch.dict(os.environ, {}, clear=True):
            with patch.object(project_gh, "_run", side_effect=[result(b"wrong"), result(b"other-account")]) as shell:
                with self.assertRaisesRegex(project_gh.GitHubIdentityError, "must belong to ValentinNikolaev"):
                    project_gh.run_gh("workflow", "run", "collection.yml")
        self.assertEqual(2, shell.call_count)

    def test_network_failure_stops_before_operation_without_printing_credential(self):
        with patch.dict(os.environ, {}, clear=True):
            with patch.object(project_gh, "_run", side_effect=[
                result(b"sensitive"), result(code=1, stderr=b"sensitive"),
            ]) as shell:
                with self.assertRaises(project_gh.GitHubIdentityError) as error:
                    project_gh.run_gh("repo", "view")
        self.assertNotIn("sensitive", str(error.exception))
        self.assertEqual(2, shell.call_count)

    def test_operation_error_redacts_the_verified_credential(self):
        with patch.dict(os.environ, {}, clear=True):
            with patch.object(project_gh, "_run", side_effect=[
                result(b"sensitive"), result(b"ValentinNikolaev"), result(code=1, stderr=b"failed with sensitive"),
            ]):
                with self.assertRaisesRegex(project_gh.GitHubIdentityError, "failed with \\[redacted\\]"):
                    project_gh.run_gh("repo", "view")
