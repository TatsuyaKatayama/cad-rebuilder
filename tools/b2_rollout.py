"""Resolve B2 rollout targets and retrieve previously approved treatment."""

import json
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


def register_rollout(case, instruction, selectors=None, like=None):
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
    reference = None
    if like:
        matches = resolve_placements(nodes, checked, [like])
        if len(matches) != 1:
            raise ValueError("Use a placement ID to identify one reference placement.")
        if matches[0] in targets:
            raise ValueError("The reference placement must be outside the rollout targets.")
        reference = dict(part_id=matches[0], approval=approved_treatment(case, matches[0]))
    rollouts = case.rollouts()
    request = dict(id=uuid4().hex, instruction=instruction, targets=targets, reference=reference)
    for part in targets:
        rollouts.setdefault(part, []).append(request)
    temporary = case.rollout_path.with_name(f"rollouts-{request['id'][:12]}.tmp")
    temporary.write_text(json.dumps(rollouts, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(case.rollout_path)
    return request
