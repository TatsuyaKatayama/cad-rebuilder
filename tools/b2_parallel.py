"""Run a bounded pool of independent B2 proposal and check sessions."""

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import json
from pathlib import Path
import sys
from time import sleep
from uuid import uuid4

from b3_acp import ACPClient, ACPError


B2_ROLES = ("simplification-proposer", "b3-checker")


def part_id(task):
    return task["key"].split("/", 2)[2].rsplit("/", 1)[0]


def run_agent(config, packet, output, timeout):
    role = packet["role"]
    provider = config[role]
    if not isinstance(provider, dict) or set(provider) - {"argv", "model_id"}:
        raise ValueError(f"Invalid provider: {role}")
    prompt = (
        packet["instructions"] + "\n\n" + packet["procedure"] + "\n\n"
        + json.dumps({k: v for k, v in packet.items() if k not in {"instructions", "procedure"}},
                     ensure_ascii=False)
        + f"\nWrite evidence only under {output}. Read shared inputs without editing them. "
        f"Use the checkout tools under {Path(__file__).resolve().parent} with {sys.executable}. "
        "Return one JSON object with outcome, proposal_revision and evidence "
        "(a list of file paths relative to that output folder). "
        "A proposal must include a JSON evidence file with plan and proposal_revision, "
        "using the existing B2 combined plan and revision format. "
        "For a rollout, that file must also contain rollout_findings, a mapping of "
        "request ID to matched, no_match or uncertain. Record the evidence for each finding. "
        "When previous_proposal is supplied, retain unrelated decisions and cite only the changed "
        "face references in changed_faces and changed candidate IDs in changed_contact_ids. "
        "A checker must use the saved proposal revision. Never approve for the user."
    )
    with ACPClient(provider["argv"], output, timeout=timeout) as client:
        try:
            client.initialize()
            session = client.new_session(output)
            if provider.get("model_id"):
                client.select_model(session, provider["model_id"])
            answer = client.prompt(prompt)
        finally:
            (output / "acp-session.json").write_text(json.dumps({
                "session_id": client.session_id, "updates": client.updates,
            }, ensure_ascii=False, indent=2), encoding="utf-8")
    return answer


def read_result(packet, output, answer):
    revision = answer["proposal_revision"]
    files = answer["evidence"]
    if not isinstance(revision, str) or not revision or not isinstance(files, list) or not files:
        raise ValueError("Agent must return a revision and evidence files.")
    evidence = [(output / name).resolve(strict=True) for name in files]
    if any(not path.is_relative_to(output) or not path.is_file() for path in evidence):
        raise ValueError("Agent evidence must stay in its assigned attempt directory.")
    if packet["role"] == "simplification-proposer":
        from b2_confirm import plan_revision

        for path in evidence:
            if path.suffix != ".json":
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("plan"), dict):
                plan = data["plan"]
                if (plan.get("part_id") == part_id(packet)
                        and data.get("proposal_revision") == revision == plan_revision(plan)
                        and {"contacts", "faces", "manifest_sha256", "rules"} <= plan.keys()):
                    findings = data.get("rollout_findings", {})
                    if not isinstance(findings, dict) or any(
                        findings.get(request["id"]) not in ("matched", "no_match", "uncertain")
                        for request in packet.get("rollout") or ()
                    ):
                        raise ValueError("Record a finding for every assigned rollout.")
                    previous = (packet.get("previous_proposal") or {}).get("plan")
                    if previous is not None:
                        for field, key, declared in (
                            ("faces", lambda row: tuple(row["face"]), {tuple(ref) for ref in data.get("changed_faces", [])}),
                            ("contacts", lambda row: row["candidate_id"], set(data.get("changed_contact_ids", []))),
                        ):
                            before = {key(row): row for row in previous[field]}
                            after = {key(row): row for row in plan[field]}
                            changed = {ref for ref in before.keys() | after.keys()
                                       if before.get(ref) != after.get(ref)}
                            if changed != declared:
                                raise ValueError(f"Undeclared or inaccurate changes to prior {field}.")
                    break
        else:
            raise ValueError("No combined plan matching this placement and revision.")
    return answer["outcome"], evidence, revision


def run_parallel(case, config, workers, timeout, *, emit, run=run_agent, watch=False):
    if set(config) != set(B2_ROLES) or not 1 <= workers <= 16:
        raise ValueError("Configure both B2 roles and select between 1 and 16 workers.")
    failed = set()
    rework = set()
    announced = set()
    running = {}
    with ThreadPoolExecutor(max_workers=workers) as executor:
        while True:
            tasks = sorted(case.next(), key=lambda task: (
                not task["key"].startswith("B2/approve/"),
                not task["key"].startswith("B2/check/"),
            ))
            for task in tasks:
                packet = case.describe(task)
                ticket = packet["ticket"]
                if task["role"] == "user" and task["key"].startswith("B2/approve/"):
                    if ticket not in announced:
                        emit({"event": "ready_for_review", **packet})
                        announced.add(ticket)
                if (task["role"] not in B2_ROLES or not task["key"].startswith("B2/")
                        or part_id(task) in rework or ticket in failed
                        or any(active["ticket"] == ticket for active, _ in running.values())
                        or len(running) >= workers):
                    continue
                packet = case.dispatch(ticket)
                output = case.root / "artifacts" / "b2-parallel" / uuid4().hex[:16]
                output.mkdir(parents=True)
                future = executor.submit(run, config, packet, output, timeout)
                running[future] = packet, output
            if not running:
                if watch and any(task["key"].startswith("B2/approve/") for task in tasks):
                    sleep(1)
                    continue
                return len(failed)
            done, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in done:
                packet, output = running.pop(future)
                ticket = packet["ticket"]
                try:
                    outcome, evidence, revision = read_result(packet, output, future.result())
                    path = case.record(ticket, outcome, evidence, [], revision)
                    emit({"event": "recorded", "key": packet["key"], "record": str(path)})
                    if outcome == "revise":
                        # Leave the rework ready for explicit dispatch, avoiding infinite retries.
                        rework.add(part_id(packet))
                        emit({"event": "rework_required", "part_id": part_id(packet),
                              "record": str(path)})
                except (ACPError, ValueError, OSError, KeyError, TypeError) as error:
                    failed.add(ticket)
                    emit({"event": "failed", "key": packet["key"], "error": str(error)})
