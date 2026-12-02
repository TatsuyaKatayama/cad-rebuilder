"""Resolve B2 rollout targets and retrieve previously approved treatment."""

import json
from time import time_ns
from pathlib import Path
from uuid import uuid4

from b2_part_rules import name_key


def resolve_placements(nodes, checked, selectors):
    allowed = set(checked)
    names = {}
    for node in nodes:
        part = node["id"]
        if part not in allowed:
            continue
        for name in (node.get("name"), node.get("definition_name")):
            if name:
                names.setdefault(name_key(name), set()).add(part)
    targets = set()
    for selector in selectors:
        matches = {selector} if selector in allowed else names.get(name_key(selector), set())
        if not matches:
            raise ValueError(f"No checked placement matches {selector!r}.")
        targets.update(matches)
    return [part for part in checked if part in targets]


def approved_treatment(case, part):
    for _, record in case.records.values():
        if (record["task"]["key"].rsplit("/", 1)[0] != f"B2/approve/{part}"
                or record["outcome"] != "approved"):
            continue
        for name in record["evidence"]:
            if not name.endswith(".json"):
                continue
            data = json.loads(Path(name).read_text(encoding="utf-8"))
            signed = data.get("parts", {}).get(part, {}) if isinstance(data, dict) else {}
            if (signed.get("proposal_revision") == record["proposal_revision"]
                    and signed.get("approval_source") == "human_part_confirmation"
                    and isinstance(signed.get("plan"), dict)):
                return signed
    raise ValueError(f"Placement {part} has no current approved treatment; resolve its intent first.")


def proposal_snapshot(record):
    for name in record["evidence"]:
        if name.endswith(".json"):
            data = json.loads(Path(name).read_text(encoding="utf-8"))
            if (isinstance(data, dict) and isinstance(data.get("plan"), dict)
                    and data.get("proposal_revision") == record["proposal_revision"]):
                return data
    return None


def register_rollout(case, instruction, selectors=None, like=None, *, include_approved=False):
    if not instruction.strip():
        raise ValueError("Supply the user's instruction.")
    case.next()
    extraction = next((record for _, record in case.records.values()
                       if record["task"]["key"] == "B1"), None)
    if extraction is None:
        raise ValueError("Complete the B1 extraction before assigning a rollout.")
    checked = extraction["placements"]
    manifest = next((Path(name) for name in extraction["evidence"] if Path(name).name == "assembly.json"), None)
    nodes = json.loads(manifest.read_text(encoding="utf-8-sig"))["nodes"] if manifest else []
    targets = resolve_placements(nodes, checked, selectors) if selectors else checked
    approved = {
        record["task"]["key"].removeprefix("B2/approve/").rsplit("/", 1)[0]
        for _, record in case.records.values()
        if record["task"]["key"].startswith("B2/approve/") and record["outcome"] == "approved"
    }
    reference = None
    if like:
        matches = resolve_placements(nodes, checked, [like])
        if len(matches) != 1:
            raise ValueError("Use a placement ID to identify one reference placement.")
        if matches[0] in targets and (include_approved or matches[0] not in approved):
            raise ValueError("The reference placement must be outside the rollout targets.")
        reference = dict(part_id=matches[0], approval=approved_treatment(case, matches[0]))
    skipped = [] if include_approved else [part for part in targets if part in approved]
    targets = [part for part in targets if part not in skipped]
    if not targets:
        return dict(targets=[], skipped_approved=skipped)
    baselines = {}
    for _, record in case.records.values():
        key = record["task"]["key"]
        if key.startswith("B2/propose/"):
            part = key.removeprefix("B2/propose/").rsplit("/", 1)[0]
            if part in targets and (snapshot := proposal_snapshot(record)) is not None:
                baselines[part] = snapshot
    request = dict(id=uuid4().hex, instruction=instruction, targets=targets, reference=reference,
                   baselines=baselines, skipped_approved=skipped)
    directory = case.root / "b2-directives"
    directory.mkdir(exist_ok=True)
    destination = directory / f"{time_ns()}-{request['id']}.json"
    temporary = destination.with_suffix(".tmp")
    temporary.write_text(json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(destination)
    return request
