"""Compare fields on a pinned text projection without exposing field values."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

from .document_quality import markdown_visible_text

RULE_VERSION = "cv-fields-v1"
SCALARS = ("email", "phone", "city", "languages")
ROLE_FIELDS = ("company", "title", "period")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_pinned(root: Path, entry: dict) -> bytes:
    path = (root / entry["path"]).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Pinned file must be inside the corpus")
    data = path.read_bytes()
    if digest(data) != entry["sha256"]:
        raise ValueError("Pinned file does not match its SHA-256")
    return data


def read_json(data: bytes):
    return json.loads(data.decode("utf-8-sig"))


def normalized(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def normalize_period(value: str) -> str:
    # Normalize separators while keeping the precision of each endpoint.
    return re.sub(r"\s+", "", normalized(value).translate(str.maketrans("–—−", "---")))


def role_key(row: dict, aliases: dict) -> tuple[str, str, str]:
    employer = normalized(markdown_visible_text(row.get("company") or ""))
    title = normalized(row.get("title") or "")
    return aliases.get(employer, employer), title, normalize_period(row.get("period") or "")


def compare_fields(expected: dict, extraction: dict, *, input_sha: str, adapter: dict) -> dict:
    version_matches = all(extraction.get(key) == adapter[key] for key in ("id", "version"))
    bound = extraction.get("input_sha256") == input_sha and version_matches
    valid = bound and extraction.get("success") is True
    values = extraction.get("fields", {}) if valid else {}
    support = frozenset(adapter["supports"])
    reason = "adapter_failed" if bound else "input_or_adapter_mismatch"
    fields = {}
    for field in SCALARS:
        reference = expected.get(field)
        value = values.get(field)
        if field not in support:
            status = "unsupported"
        elif not valid or reference is None:
            status = "not_checked"
        elif not value:
            status = "missing"
        else:
            if field == "languages":
                match = sorted(map(normalized, value)) == sorted(map(normalized, reference))
            else:
                match = normalized(value) == normalized(reference)
            status = "exact" if match else "incorrect"
        item = {"status": status}
        if status == "not_checked":
            item["reason"] = reason if not valid else "no_reference"
        elif status == "incorrect":
            glued = field in {"email", "phone"} and normalized(reference) in normalized(value)
            item["reason"] = "joined_contact_values" if glued else "wrong_value"
        fields[field] = item

    aliases = {normalized(key): normalized(value) for key, value in expected.get("aliases", {}).items()}
    reference_roles = [role_key(row, aliases) for row in expected["roles"]]
    if any(not all(row) for row in reference_roles):
        raise ValueError("Expected experience must contain complete triples")
    actual_roles = [role_key(row, aliases) for row in values.get("roles", [])] if "roles" in support else []
    remaining = Counter(actual_roles)
    duplicates = Counter(actual_roles)
    roles = []
    for index, key in enumerate(reference_roles, start=1):
        if "roles" not in support:
            status = "unsupported"
        elif not valid:
            status = "not_checked"
        elif remaining[key]:
            remaining[key] -= 1
            status = "exact"
        elif any(row[0] == key[0] or row[1:] == key[1:] for row in actual_roles):
            status = "incorrect"
        else:
            status = "missing"
        row = {"role": index, "status": status}
        if status == "not_checked":
            row["reason"] = reason
        if status == "incorrect":
            row["reason"] = "triple_not_in_same_record"
        if duplicates[key] > 1:
            row["ambiguous"] = True
        roles.append(row)
    return {
        "fields": fields, "roles": roles, "unused_experience_rows": sum(remaining.values()),
        "duplicate_experience_rows": sum(count - 1 for count in duplicates.values()),
        "extraction_status": "verified" if valid else "not_checked",
    }


def role_markup_variants(text: str, roles: list[dict]) -> dict[str, str]:
    """Mark only independently identified employer lines in the split projection."""
    lines = text.splitlines(keepends=True)
    offsets = []
    for role in roles:
        triplet = [normalized(role[key]) for key in ROLE_FIELDS]
        candidates = [
            i for i in range(len(lines) - 2)
            if [normalized(line) for line in lines[i:i + 3]] == triplet
        ]
        if len(candidates) != 1 or candidates[0] in offsets:
            raise ValueError("Cannot identify a unique employer/title/period sequence")
        offsets.append(candidates[0])
    marked = {}
    for variant, prefix, link in (
        ("heading", "### ", False), ("link", "", True), ("heading_link", "### ", True),
    ):
        result = lines.copy()
        for index in offsets:
            company = lines[index].rstrip("\r\n")
            eol = lines[index][len(company):]
            visible = f"[{company}](https://example.invalid/)" if link else company
            result[index] = prefix + visible + eol
        marked[variant] = "".join(result)
    restored = lines.copy()
    marked_lines = marked["heading_link"].splitlines()
    for index in offsets:
        company = lines[index].rstrip("\r\n")
        visible = markdown_visible_text(marked_lines[index])
        restored[index] = visible + lines[index][len(company):]
    marked["restored"] = "".join(restored)
    return marked


def approved_markdown_reference(markdown: str, quality: dict, contacts: dict, root: Path, *, reference_date) -> dict:
    from .application_review import document_digest, validate_role_inventory
    from .career_coverage import _PERIOD
    from .preparation_context import resolve_preparation_context

    if quality["final_review"]["document_sha256"].get("cv") != document_digest(markdown):
        raise ValueError("An approved Markdown reference requires the hash of the reviewed CV")
    context = resolve_preparation_context(root, None)
    audit = quality["cv_audit"]
    validate_role_inventory(audit, markdown, root, reference_date=reference_date, context=context)
    roles = []
    aliases = {}
    for entry in audit["role_coverage"]:
        if entry["decision"] != "include":
            continue
        employer = entry["employer"]
        heading = markdown_visible_text(entry["heading"]).strip()
        names = {employer, *context.employer_aliases.get(employer.casefold(), ())}
        aliases.update({name: employer for name in names})
        period = _PERIOD.search(heading)
        if not period or heading[period.end():].strip():
            raise ValueError("Reviewed role heading must end in its period")
        labelled = heading[:period.start()].rstrip(" |–—-")
        for name in sorted(names, key=lambda value: (-len(value), value.casefold())):
            prefix = re.match(re.escape(name) + r"\s+[|–—-]\s+", labelled, re.IGNORECASE)
            if prefix:
                title = labelled[prefix.end():].strip()
                if title:
                    roles.append({"company": employer, "title": title, "period": period.group()})
                    break
        else:
            raise ValueError("Reviewed role heading needs an identifiable employer and job title")
    return {**contacts, "roles": roles, "aliases": aliases}


def report_fields(expected: dict, extraction: dict, *, text: bytes, adapter: dict) -> dict:
    """An envelope may come from an available adapter or an already recorded run."""
    sha = digest(text)
    result = compare_fields(expected, extraction, input_sha=sha, adapter=adapter)
    return {"rule_version": RULE_VERSION, "input_sha256": sha, "adapter": adapter, **result}
