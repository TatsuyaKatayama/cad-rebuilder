"""Schedule and resume short CAD case tasks from saved, revision-bound evidence."""

import argparse
from hashlib import file_digest as hash_stream, sha256
import json
from itertools import count
from pathlib import Path
import sys
from uuid import uuid4

PROJECT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT / "tools"))


def digest(value):
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def file_digest(path):
    with path.open("rb") as source:
        return hash_stream(source, "sha256").hexdigest()


class Case:
    def __init__(self, root):
        self.root = root.resolve()
        self.state = self.root / "workflow-state"
        self.metadata = self.root / "case.json"
        data = json.loads(self.metadata.read_text(encoding="utf-8"))
        self.source = Path(data["input"])
        self.policy_required = data.get("schema_version", 1) >= 2
        self.records = {}
        self.fingerprints = {}
        self.rollout_path = self.root / "b2-rollouts.json"

    def rollouts(self):
        result = (json.loads(self.rollout_path.read_text(encoding="utf-8"))
                  if self.rollout_path.is_file() else {})
        for path in sorted((self.root / "b2-directives").glob("*.json")):
            request = json.loads(path.read_text(encoding="utf-8"))
            for part in request["targets"]:
                result.setdefault(part, []).append(request)
        return result

    def task(self, key, role, base, inputs, outcomes=("ok",)):
        return dict(key=key, role=role, base=base, inputs=inputs, outcomes=list(outcomes))

    def task_folder(self, ticket):
        return self.state / ticket[:32]

    def fingerprint(self, path):
        stat = path.stat()
        stamp = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino)
        previous = self.fingerprints.get(path)
        if previous is None or previous[0] != stamp:
            previous = (stamp, file_digest(path))
            self.fingerprints[path] = previous
        return previous[1]

    def saved(self, task):
        folder = self.task_folder(digest(task))
        for path in folder.glob("result.json"):
            record = json.loads(path.read_text(encoding="utf-8"))
            if record["task"] != task:
                continue
            try:
                if all(self.fingerprint(Path(p)) == checksum for p, checksum in record["evidence"].items()):
                    self.records[digest(record)] = (path, record)
                    return record
            except FileNotFoundError:
                continue
        return None

    def next(self, *, b2_only=False):
        self.records.clear()
        def chain(key, role, base, inputs, outcomes=("ok",)):
            task = self.task(key, role, base, inputs, outcomes)
            record = self.saved(task)
            if record is None:
                pending.append(task)
            return record

        pending = []
        seed = [self.fingerprint(self.metadata), self.fingerprint(self.source)]
        extraction = chain("B1", "assembly-extractor", "extract-and-verify", seed)
        if extraction is None:
            return pending
        parts = extraction["placements"]
        rollouts = self.rollouts()
        policy = None
        if self.policy_required:
            policy = chain("B2/policy", "user", "prepare-and-check-proposal", [digest(extraction)],
                           ("approved",))
            if policy is None:
                return pending
        approvals = []
        for part in parts:
            previous = digest(extraction)
            if policy is not None:
                previous = digest([previous, digest(policy)])
            if part in rollouts:
                previous = digest([previous, rollouts[part]])
            for attempt in count(1):
                proposal = chain(f"B2/propose/{part}/{attempt}", "simplification-proposer",
                                 "prepare-and-check-proposal", [previous])
                if proposal is None:
                    break
                review = chain(f"B2/check/{part}/{attempt}", "b3-checker",
                               "prepare-and-check-proposal", [digest(proposal)], ("presentable", "revise"))
                if review is None:
                    break
                if review["outcome"] == "revise":
                    previous = digest(review)
                    continue
                approval = chain(f"B2/approve/{part}/{attempt}", "user",
                                 "prepare-and-check-proposal", [digest(proposal), digest(review)],
                                 ("approved", "revise"))
                if approval is None:
                    break
                if approval["outcome"] == "revise":
                    previous = digest(approval)
                    continue
                approvals.append(digest(approval))
                break
        if pending:
            return pending
        final = chain("B2/final", "user", "prepare-and-check-proposal", approvals, ("approved",))
        if final is None or b2_only:
            return pending

        checked = []
        for part in parts:
            previous = digest(final)
            for attempt in count(1):
                built = chain(f"B3/{part}/{attempt}", "b3-worker", "rebuild-and-evaluate", [previous])
                if built is None:
                    break
                verdict = chain(f"B4/{part}/{attempt}", "b4-checker", "rebuild-and-evaluate",
                                [digest(built)], ("ok", "revise"))
                if verdict is None:
                    break
                if verdict["outcome"] == "revise":
                    previous = digest(verdict)
                    continue
                checked.append(digest(verdict))
                break
        if pending:
            return pending

        previous = checked
        reassemble = True
        for cycle in count(1):
            if reassemble:
                built = chain(f"B5.1/build/{cycle}", "assembly-space-author", "review-assembly", previous)
                if built is None:
                    return pending
                reviewed = chain(f"B5.1/check/{cycle}", "b3-checker", "review-assembly",
                                 [digest(built)], ("ok", "revise"))
                if reviewed is None:
                    return pending
                previous = [digest(reviewed)]
                if reviewed["outcome"] == "revise":
                    continue
            space = chain(f"B5.2/build/{cycle}", "assembly-space-author", "review-space", previous)
            if space is None:
                return pending
            verdict = chain(f"B5.2/check/{cycle}", "b3-checker", "review-space",
                            [digest(space)], ("ok", "repair", "reassemble"))
            if verdict is None:
                return pending
            previous = [digest(verdict)]
            if verdict["outcome"] == "ok":
                break
            reassemble = verdict["outcome"] == "reassemble"
            if reassemble:
                continue
            repair_inputs = previous
            for attempt in count(1):
                repair = chain(f"B5.3/repair/{cycle}/{attempt}", "assembly-space-author",
                               "repair-space", repair_inputs)
                if repair is None:
                    return pending
                review = chain(f"B5.3/check/{cycle}/{attempt}", "b3-checker", "repair-space",
                               [digest(repair)], ("ok", "reassemble", "revise"))
                if review is None:
                    return pending
                previous = [digest(review)]
                if review["outcome"] != "revise":
                    reassemble = review["outcome"] == "reassemble"
                    break
                repair_inputs = previous

        delivered = chain("B5/deliver", "coordinator", "review-space", previous)
        if delivered is None:
            return pending
        improvements = chain("B6/propose", "memory-reflection", "reflect-case", [digest(delivered)])
        if improvements is None:
            return pending
        adoption = chain("B6/adopt", "user", "reflect-case", [digest(improvements)], ("approved", "declined"))
        if adoption is None:
            return pending
        result = adoption
        if adoption["outcome"] == "approved":
            result = chain("B6/apply", "memory-reflection", "reflect-case", [digest(adoption)])
            if result is None:
                return pending
        chain("B6/report", "coordinator", "reflect-case", [digest(result)])
        return pending

    def record(self, ticket, outcome, files, placements, revision=None):
        task = next((item for item in self.next() if digest(item) == ticket), None)
        if task is None or outcome not in task["outcomes"]:
            raise ValueError("Ticket is stale or the outcome is invalid. Run status again.")
        if task["key"] == "B1":
            if not placements or len(set(placements)) != len(placements):
                raise ValueError("B1 requires the unique placement IDs from the checked extraction.")
        elif placements:
            raise ValueError("Placement inventory belongs to B1.")
        if task["key"].startswith(("B2/propose/", "B2/check/", "B2/approve/")):
            if not revision:
                raise ValueError("B2 requires the displayed proposal revision.")
            if not task["key"].startswith("B2/propose/"):
                expected = self.records[task["inputs"][0]][1]["proposal_revision"]
                if revision != expected:
                    raise ValueError("The proposal revision does not match the saved proposal.")
        elif revision is not None:
            raise ValueError("Proposal revision is only used for placement-level B2.")
        evidence = {}
        for file in files:
            path = file.resolve(strict=True)
            if not path.is_relative_to(self.root) or path.is_relative_to(self.state):
                raise ValueError("Evidence must be a case artifact outside workflow-state.")
            if path == self.root / "improvements.md":
                raise ValueError("Save a snapshot of improvements.md as evidence.")
            evidence[str(path)] = file_digest(path)
        if task["key"].startswith("B2/approve/") and outcome == "approved":
            part = task["key"].removeprefix("B2/approve/").rsplit("/", 1)[0]
            confirmed = False
            for name in evidence:
                path = Path(name)
                if path.suffix != ".json":
                    continue
                data = json.loads(path.read_text(encoding="utf-8"))
                saved = data.get("parts", {}).get(part, {}) if isinstance(data, dict) else {}
                if (saved.get("proposal_revision") == revision
                        and saved.get("approval_source") == "human_part_confirmation"):
                    confirmed = True
                    break
            if not confirmed:
                raise ValueError("Provide a snapshot of the matching B2 human confirmation.")
        record = dict(id=uuid4().hex, task=task, outcome=outcome, evidence=evidence, placements=placements,
                      dependencies=self.describe(task)["dependency_records"],
                      proposal_revision=revision)
        folder = self.task_folder(ticket)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "result.json"
        if path.exists():
            # A result with changed evidence is stale even if its task inputs match.
            path.rename(path.with_name(f"superseded-{uuid4().hex}.json"))
        temporary = folder / f"{record['id'][:12]}.tmp"
        with temporary.open("x", encoding="utf-8") as output:
            json.dump(record, output, ensure_ascii=False, indent=2)
        temporary.replace(path)
        return path

    def reopen(self, key):
        self.next()
        for path, record in self.records.values():
            if record["task"]["key"] == key:
                history = path.with_name(f"superseded-{uuid4().hex}.json")
                path.rename(history)
                return history
        raise ValueError("There is no current result for that task.")

    def describe(self, task):
        return dict(task, ticket=digest(task), dependency_records=[
            str(self.records[key][0]) for key in task["inputs"] if key in self.records
        ])

    def dispatch(self, ticket):
        task = next((item for item in self.next() if digest(item) == ticket), None)
        if task is None:
            raise ValueError("Ticket is stale. Run status again.")
        profile = Path(__file__).resolve().parents[2]
        from agent_roles import load_role
        instructions = None if task["role"] == "user" else load_role(task["role"])
        packet = dict(self.describe(task), case=str(self.root), instructions=instructions,
                      procedure=(profile / "workflows" / "base" / (task["base"] + ".md"))
                      .read_text(encoding="utf-8"))
        if task["key"].startswith(("B2/propose/", "B2/check/")):
            from b2_parallel import part_id
            packet["rollout"] = self.rollouts().get(part_id(task))
            extraction = next(record for _, record in self.records.values() if record["task"]["key"] == "B1")
            packet["extraction_evidence"] = list(extraction["evidence"])
            policy = next((record for _, record in self.records.values()
                           if record["task"]["key"] == "B2/policy"), None)
            packet["policy_evidence"] = list(policy["evidence"]) if policy else []
            directives = packet["rollout"] or []
            if directives:
                baseline = next((request["baselines"][part_id(task)] for request in reversed(directives)
                                 if part_id(task) in request.get("baselines", {})), None)
                packet["previous_proposal"] = baseline
            if task["key"].startswith("B2/propose/"):
                from b2_rollout import proposal_snapshot
                prior = next((record for _, record in reversed(self.records.values())
                              if record["task"]["key"].rsplit("/", 1)[0]
                              == f"B2/propose/{part_id(task)}"), None)
                if prior is not None:
                    packet["previous_proposal"] = proposal_snapshot(prior)
            packet["comparison_records"] = [
                str(path) for path, record in self.records.values()
                if record["task"]["key"].startswith(("B2/propose/", "B2/approve/"))
                and record["task"]["key"].rsplit("/", 1)[0].split("/", 2)[2] != part_id(task)
                and record["outcome"] in ("ok", "approved")
            ]
        return packet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    dispatch = commands.add_parser("dispatch")
    dispatch.add_argument("ticket")
    record = commands.add_parser("record")
    record.add_argument("ticket")
    record.add_argument("outcome")
    record.add_argument("--evidence", type=Path, action="append", required=True)
    record.add_argument("--placement", action="append", default=[])
    record.add_argument("--proposal-revision")
    reopen = commands.add_parser("reopen")
    reopen.add_argument("key")
    parallel = commands.add_parser("b2-parallel")
    parallel.add_argument("providers", type=Path)
    parallel.add_argument("--workers", type=int, default=4)
    parallel.add_argument("--timeout", type=float, default=300)
    parallel.add_argument("--watch", action="store_true",
                          help="Keep preparing revisions while placement reviews are pending")
    rollout = commands.add_parser("b2-rollout")
    rollout.add_argument("instruction")
    scope = rollout.add_mutually_exclusive_group(required=True)
    scope.add_argument("--all", action="store_true")
    scope.add_argument("--part", action="append")
    rollout.add_argument("--like")
    rollout.add_argument("--include-approved", action="store_true")
    policy = commands.add_parser("b2-policy")
    policy.add_argument("instruction")
    args = parser.parse_args()
    try:
        case = Case(args.case)
        if args.command == "status":
            pending = case.next()
            print(json.dumps([case.describe(task) for task in pending], indent=2))
        elif args.command == "dispatch":
            print(json.dumps(case.dispatch(args.ticket), indent=2))
        elif args.command == "reopen":
            print(case.reopen(args.key))
        elif args.command == "b2-rollout":
            from b2_rollout import register_rollout
            print(json.dumps(register_rollout(case, args.instruction, args.part, args.like,
                                              include_approved=args.include_approved),
                             ensure_ascii=False))
        elif args.command == "b2-policy":
            task = next((item for item in case.next() if item["key"] == "B2/policy"), None)
            if task is None or not args.instruction.strip():
                raise ValueError("A pending B2 policy and the user's confirmed instruction are required.")
            evidence = case.root / "review" / f"b2-policy-{uuid4().hex[:12]}.json"
            evidence.parent.mkdir(exist_ok=True)
            evidence.write_text(json.dumps({"instruction": args.instruction}, ensure_ascii=False),
                                encoding="utf-8")
            print(case.record(digest(task), "approved", [evidence], []))
        elif args.command == "b2-parallel":
            from b2_parallel import run_parallel
            config = json.loads(args.providers.read_text(encoding="utf-8"))
            failures = run_parallel(case, config, args.workers, args.timeout, watch=args.watch,
                                    emit=lambda event: print(json.dumps(event, ensure_ascii=False), flush=True))
            return 2 if failures else 0
        else:
            print(case.record(args.ticket, args.outcome, args.evidence, args.placement,
                              args.proposal_revision))
    except (ValueError, OSError, KeyError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
