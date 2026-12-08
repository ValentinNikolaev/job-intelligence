"""Record user-confirmed application history and publish grounded Codex drafts."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .accounts import AccountConfigurationError, AccountContext, resolve_account_arguments
from .storage_bridge import operation_resources

from pymongo.errors import PyMongoError

from .application_lifecycle import ApplicationLifecycle, DRAFT_KINDS, EVENT_KINDS, profile_questions


def main(argv=None, *, root: Path | None = None, context: AccountContext | None = None) -> int:
    try:
        context, arguments = resolve_account_arguments(
            list(sys.argv[1:] if argv is None else argv), root=root, context=context,
            default_root=Path(__file__).resolve().parents[1],
        )
        with operation_resources(context):
            return _main(arguments, root=context.project_root)
    except AccountConfigurationError as exc:
        print(f"Account configuration error: {exc}", file=sys.stderr)
        return 2


def _main(argv=None, *, root: Path) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--account", help="account identifier (default: current)")
    parser.add_argument("--project-root", type=Path, help="account project directory")
    commands = parser.add_subparsers(dest="command", required=True)
    inquiry = commands.add_parser("record-company-inquiry", help="record a confirmed hiring inquiry without a vacancy")
    for field in ("company-key", "company", "inquiry-id", "sent-on", "recipient", "subject"):
        inquiry.add_argument("--" + field, required=True)
    inquiry.add_argument("--message-file", type=Path, required=True)
    inquiry.add_argument("--confirm-sent", action="store_true")
    check_inquiry = commands.add_parser("verify-company-inquiry")
    check_inquiry.add_argument("--company-key", required=True)
    check_inquiry.add_argument("--inquiry-id", required=True)
    submission = commands.add_parser("record-submission", help="record exact files already sent by the user")
    submission.add_argument("vacancy")
    submission.add_argument("--submission-id", required=True)
    submission.add_argument("--sent-on", required=True)
    submission.add_argument("--observed-on", help="Date the submission evidence became known")
    submission.add_argument("--artifact", type=Path, action="append", required=True)
    submission.add_argument("--confirm-sent", action="store_true")
    for name in ("channel", "positioning", "format", "role-family"):
        submission.add_argument("--" + name)
    event = commands.add_parser("record-event", help="record an observed outcome without changing vacancy status")
    event.add_argument("vacancy")
    event.add_argument("--submission-id", required=True)
    event.add_argument("--event-id", required=True)
    event.add_argument("--kind", choices=sorted(EVENT_KINDS), required=True)
    event.add_argument("--occurred-on", required=True)
    event.add_argument("--observed-on", help="Date the outcome evidence became known")
    event.add_argument("--note-file", type=Path)
    event.add_argument("--note-origin", choices=["employer_message", "user_description", "not_provided"], default="not_provided")
    verify = commands.add_parser("verify-submission", help="check immutable snapshots against canonical recorded hashes")
    verify.add_argument("vacancy")
    verify.add_argument("--submission-id", required=True)
    for command in ("report", "followups"):
        commands.add_parser(command).add_argument("--as-of")
    commands.add_parser("profile-questions")
    draft = commands.add_parser("publish-draft", help="validate a named-vacancy draft; never sends messages")
    draft.add_argument("vacancy")
    draft.add_argument("--kind", choices=sorted(DRAFT_KINDS), required=True)
    draft.add_argument("--draft", type=Path, required=True)
    draft.add_argument("--approved-vacancy", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "profile-questions":
            print(json.dumps({"questions": profile_questions(root)}, ensure_ascii=False, indent=2))
            return 0
        lifecycle = ApplicationLifecycle(root)
        if args.command == "record-company-inquiry":
            result = lifecycle.record_company_inquiry(company_key=args.company_key, company=args.company,
                inquiry_id=args.inquiry_id, sent_on=args.sent_on, recipient=args.recipient,
                subject=args.subject, message_file=args.message_file, confirmed=args.confirm_sent)
        elif args.command == "verify-company-inquiry":
            result = lifecycle.verify_company_inquiry(company_key=args.company_key, inquiry_id=args.inquiry_id)
        elif args.command == "record-submission":
            result = lifecycle.record_submission(args.vacancy, submission_id=args.submission_id,
                sent_on=args.sent_on, artifacts=args.artifact, confirmed=args.confirm_sent,
                channel=args.channel, positioning=args.positioning, format=args.format, role_family=args.role_family,
                observed_on=args.observed_on)
        elif args.command == "record-event":
            note = None
            if args.note_file:
                with (root / args.note_file).open(encoding="utf-8-sig", newline="") as handle:
                    note = handle.read()
            result = lifecycle.record_event(args.vacancy, submission_id=args.submission_id,
                event_id=args.event_id, kind=args.kind, occurred_on=args.occurred_on,
                note=note, note_origin=args.note_origin, observed_on=args.observed_on)
            if args.kind == "rejection":
                result = {**result, "status_action_required": "Use run.py status only on the user's explicit request; "
                          "preserve the full message in registry/feedback and the manual status audit note."}
        elif args.command == "verify-submission":
            result = lifecycle.verify_submission(args.vacancy, submission_id=args.submission_id)
        elif args.command == "report":
            result = lifecycle.report(as_of=args.as_of)
        elif args.command == "followups":
            result = lifecycle.followups(as_of=args.as_of)
        else:
            result = lifecycle.publish_draft(args.vacancy, kind=args.kind,
                draft=json.loads((root / args.draft).read_text(encoding="utf-8-sig")), approved_vacancy=args.approved_vacancy)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, PyMongoError) as exc:
        print(f"Application lifecycle error: {exc}", file=sys.stderr)
        return 2


cli_main = main


if __name__ == "__main__":
    raise SystemExit(main())
