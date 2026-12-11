"""Run GitHub CLI with this project's authorized GitHub identity."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

LOGIN = "ValentinNikolaev"
HOST = "github.com"
REPOSITORY = f"{LOGIN}/job-intelligence"
TOKEN_VARIABLE = "JOBINTEL_VALENTIN_GH_TOKEN"


class GitHubIdentityError(RuntimeError):
    pass


def _run(*args: str, root: Path | None, env: dict, input: bytes | None = None):
    try:
        return subprocess.run(
            ["gh", *args], cwd=root, env=env, input=input, capture_output=True, timeout=90,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitHubIdentityError(f"GitHub CLI is unavailable ({type(exc).__name__})") from exc


def _verified_environment(root: Path | None) -> dict:
    env = dict(os.environ)
    supplied_token = env.pop(TOKEN_VARIABLE, "").strip()
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN",
                 "GH_HOST", "GH_REPO", "GH_DEBUG"):
        env.pop(name, None)
    env.update(GH_HOST=HOST, GH_REPO=REPOSITORY, GH_PROMPT_DISABLED="1")
    if not supplied_token:
        result = _run("auth", "token", "--hostname", HOST, "--user", LOGIN, root=root, env=env)
        supplied_token = result.stdout.decode("utf-8").strip() if result.returncode == 0 else ""
    if not supplied_token:
        raise GitHubIdentityError(f"No GitHub credential is available for {LOGIN} on {HOST}")
    env["GH_TOKEN"] = supplied_token
    result = _run("api", "user", "--hostname", HOST, "--jq", ".login", root=root, env=env)
    if result.returncode:
        raise GitHubIdentityError(
            f"GitHub could not verify the {LOGIN} credential on {HOST}; check connectivity and authentication"
        )
    effective_login = result.stdout.decode("utf-8").strip()
    if effective_login.casefold() != LOGIN.casefold():
        raise GitHubIdentityError(f"GitHub credential must belong to {LOGIN} on {HOST}")
    return env


def run_gh(*args: str, root: Path | None = None, input: bytes | None = None) -> bytes:
    if not args:
        raise GitHubIdentityError("a GitHub CLI command is required")
    if args[0] in {"alias", "auth", "config", "extension", "ssh-key"}:
        raise GitHubIdentityError("GitHub account and CLI configuration are managed outside this project command")
    if any(arg == "--hostname" or arg.startswith("--hostname=") for arg in args):
        raise GitHubIdentityError(f"GitHub CLI hostname is fixed to {HOST}")
    env = _verified_environment(root)
    result = _run(*args, root=root, env=env, input=input)
    if result.returncode:
        detail = result.stderr.decode("utf-8", "replace").strip()
        detail = detail.replace(env["GH_TOKEN"], "[redacted]")
        raise GitHubIdentityError(f"GitHub CLI {args[0]} failed: {detail[:800]}")
    return result.stdout


def main() -> int:
    try:
        sys.stdout.buffer.write(run_gh(*sys.argv[1:], root=Path.cwd()))
    except GitHubIdentityError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
