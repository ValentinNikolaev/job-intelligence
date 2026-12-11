# Scheduled vacancy analysis — canonical Codex task prompt

This file is the source of truth for the scheduled Codex task. The automation
definition must instruct Codex to read and execute this file in full; it must not
duplicate or silently override these steps. The repository workflow policy and
installed skills may be composed together: use the selected `analyze` profile from
`config/codex-workflows.yaml`, invoke `$job-intelligence-workflow` in analysis mode,
and use any specialized skills it explicitly routes to. The automation's configured
model must match the selected profile; the repository cannot change the active model
during a run.

Configure this Scheduled Task with the model and reasoning from the selected `analyze`
profile in `config/codex-workflows.yaml` (default: `luna_medium`). Keep current matches
from historical approved models out of the analysis queue. Use an isolated managed
worktree of the configured repository for the run.

Read `AGENTS.md` and `prompts/job-intelligence-workflow.md`, invoke
`$job-intelligence-workflow` in analysis mode, and use a
batch of up to 15 sealed pending vacancies when the batch contract is available.
Acquire the shared collection/analysis lock before fetching, pulling, inspecting the
queue, running triage, or creating the pack. Keep it through publication, catalog
generation, verification, commit, and push, and release it after success or failure:
`python run.py workflow-lock acquire analysis --lock-token-file .codex-work/workflow-lock-token.txt --lock-timeout-seconds 3600 --env <primary-sources-.env>`.
Set `JOBINTEL_WORKFLOW_LOCK_TOKEN` from that token file for every guarded command in
the run. A managed worktree may omit ignored configuration files. Before the storage
doctor and before any guarded command, locate the configured MongoDB environment in
the primary checkout (currently `sources/.env`) and load its variables into the
process environment without copying the file into the worktree, printing secrets, or
tracking it. If the configured environment cannot be loaded, stop before queue work;
do not fall back to frozen registry files.

Every `python run.py` invocation that needs project configuration must pass that
absolute primary-checkout path explicitly as `--env <primary-sources-.env>`, including
`storage doctor`, `api`, `triage`, `pending analyze`, and `analyze-batch`. The launcher
loads that file only into the invoked process, preserving an existing process override;
it never copies or prints dotenv values. Do not rely on setting a shell environment in
one command and then invoking a later command: scheduled shell commands may use
separate processes. A missing explicit `--env` file is a hard preflight failure.

Before repository inspection or synchronization, verify the GitHub CLI identity and
write access for the configured repository. Run `gh auth status --hostname github.com`
and `gh api user --jq .login`; if the active account is not the intended account for
the repository, switch explicitly with `gh auth switch --hostname github.com --user
<correct-account>` and verify the login again. Confirm that this account can push to
the repository before starting finalization, then run `gh auth setup-git` so the Git
transport used by the finalizer uses the selected account. Verify the effective
transport/account with a non-destructive remote check; a successful `gh api` identity
alone is insufficient when Git uses a stale SSH identity. If no authenticated account
with write access is available, continue only through local analysis and verification,
then stop before commit/push and report the account/access blocker. Do not use a
different account silently and do not force-push.

Only after acquiring the lock, refresh the clean isolated checkout with
`python scripts/finalize_repository.py preflight`. Before inspecting the analysis
queue, run `python run.py analyze-batch recover --env <primary-sources-.env>`.
The recovery command verifies pending publication records against the remote
default branch and rebuilds any missing match Markdown and Telegram manifests
from MongoDB. If it reports a nonzero `restored` count, regenerate the catalog,
run the required checks, and publish those files using the reviewed finalizer.
Then run the recovery command again and require `restored=0` before reporting
publication complete. End this run after recovery publication and leave new
analysis for the next run. Keep an unconfirmed publication pending and report
the failing step. Retry in a clean worktree to avoid publishing artifacts left
by an earlier attempt. This applies even when the analysis queue is empty.

Otherwise record the authoritative backlog
before analysis with `python run.py api workflow-summary --json --env <primary-sources-.env>`, then inspect queue
details with `python run.py api queues analyze --json --limit 30 --env <primary-sources-.env>`. Do not rely on stale
task context when deciding which vacancies are pending.
While holding that token, create the pack with:
`python run.py --workflow analyze pending analyze all --limit 15 --pack .codex-work/analyze-pack.yaml --env <primary-sources-.env>`.
Treat that newly written pack as the only batch source for the current run. Evaluate
every record independently using the pack's prompt and matching-policy snapshot.
Copy its full schema-2 envelope unchanged, including prompt, policy, output schema,
profile/vacancy payloads, versions and `pack_sha256`, and add a strict `results` mapping.
Before publication, verify that the batch item directories and
result keys exactly match the current pack; never reuse items or results from an
earlier run. Publish with `python run.py analyze-batch --input
.codex-work/analyze-batch.yaml --workflow analyze --model-profile <selected-profile> --env <primary-sources-.env>`.
If the configured model is
unavailable or does not match, report the mismatch and do not publish. Never call the
OpenAI Platform API from project code. The workflow skill owns its final catalog step.
After the Codex run, record exact usage only when the current Codex surface exposes it:
`python run.py usage record --workflow analyze --model <configured-label>
--input-tokens <n> --output-tokens <n> --total-tokens <n> --credits <n>`. If exact
usage is unavailable, report that it is unavailable; do not record a fabricated
zero-token or zero-credit estimate.

`analyze-batch` commits the MongoDB matches and their publication record in the
same transaction, then writes the Markdown and one tracked JSON manifest under
`notifications/telegram/outbox/` when the fresh batch contains at least one newly
analyzed vacancy with a score at or above `prepare_min_score` and without a hard
rejection. It fails closed before publication if an eligible vacancy is missing its
company, title, vacancy ID, directory, or source URL. Include the outbox manifest in
the same analysis commit and push. Do not invoke `scripts/notify_telegram.py`, `curl`,
or any other external sender from this Codex task, and do not create an ignored local
Telegram draft. The separate `Job Intelligence Telegram Delivery` GitHub Actions
workflow owns delivery, tracked receipts, and moving confirmed manifests to
`notifications/telegram/sent/`.

After publication and catalog generation, run `python run.py api workflow-summary
--json --env <primary-sources-.env>` again. Report `pending_analyze` before, after, and as a delta. Keep the catalog
total separate and never report "catalog vacancies not processed this run": that
subtraction measures only the current run, not the pending-analysis backlog.

When repository files changed, inspect the staged diff before committing and write a
natural, human-written subject that states what this run actually accomplished. Use the
number of analyzed vacancies or another concrete result when it makes the subject more
informative. Do not select from the GitHub Actions templates and do not fall back to a
generic `update data`, `update files`, `workflow changes`, or `automated update`
subject. Put the workflow/run identifier and mechanical file counts in the commit body.
Use `python scripts/finalize_repository.py review`, inspect its complete patch, then
`python scripts/finalize_repository.py publish --subject <specific-subject> --body
<run-metadata>`. Verify its reported remote head and run `analyze-batch recover`
with the same environment again to confirm the published record. If it rebuilds
artifacts, report publication pending and preserve the recovered files.
If Telegram delivery advances the remote branch after the push and recovery
reports that revision is unavailable locally, rerun the finalizer preflight
from the clean worktree and retry recovery.
Release the lock after success or failure with
`python run.py workflow-lock release --lock-token-file .codex-work/workflow-lock-token.txt --env <primary-sources-.env>`.
Leave the shared checkout untouched.
