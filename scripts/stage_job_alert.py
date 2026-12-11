"""Validate a rendered Job Alert and save one restartable collector input."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jobintel.job_alerts import normalize_batch


def stage_card(payload: dict, source: str, checkpoint_root: Path) -> Path:
    if source not in {"linkedin", "arc"}:
        raise ValueError("expected linkedin or arc")
    emails = payload.get("emails") if isinstance(payload, dict) else None
    if not isinstance(emails, list) or len(emails) != 1 or not isinstance(emails[0], dict):
        raise ValueError("expected exactly one email")
    records = emails[0].get("jobs")
    if not isinstance(records, list) or len(records) != 1:
        raise ValueError("expected exactly one job card")
    jobs = normalize_batch(payload, source)
    job = jobs[0]
    if job.source_metadata["description_scope"] != "posting_text":
        raise ValueError("expected rendered posting evidence")

    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8") + b"\n"
    digest = hashlib.sha256(raw).hexdigest()
    directory = checkpoint_root / source / job.source_job_id
    path = directory / f"{digest}.json"
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=directory, suffix=".tmp", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(raw)
            handle.close()
            if os.name == "nt":
                # Windows rename is atomic and refuses to replace an existing checkpoint.
                temporary.rename(path)
            else:
                os.link(temporary, path)
        except FileExistsError:
            if path.read_bytes() != raw:
                raise ValueError("checkpoint content does not match its digest")
        finally:
            temporary.unlink(missing_ok=True)
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=("linkedin", "arc"))
    parser.add_argument("--input", type=Path, help="One-card batch JSON; defaults to UTF-8 stdin")
    args = parser.parse_args()
    try:
        raw = args.input.read_bytes() if args.input else sys.stdin.buffer.read()
        path = stage_card(json.loads(raw), args.source, ROOT / ".codex-work/job-alerts/checkpoints")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Could not stage Job Alert: {exc}\n")
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
