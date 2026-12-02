"""Expose the case's independently checked B2 queue to the review viewer."""

from hashlib import sha256
import json
from pathlib import Path
import sys

from b2_confirm import approve_part, confirmation_path, plan_revision, read_confirmations
from b2_rollout import proposal_snapshot

WORKFLOWS = Path(__file__).resolve().parents[1] / "templates/profile/workflows/python"
sys.path.insert(0, str(WORKFLOWS))
from advance_case import Case, digest


class CaseReview:
    def __init__(self, path):
        self.case = Case(path)

    def progress(self, session):
        pending = self.case.next(b2_only=True)
        records = list(self.case.records.values())
        rollouts = self.case.rollouts()
        signed_parts = read_confirmations(session)["parts"]
        status = {
            pid: {"part_id": pid, "status": "preparing", "ready_at": 0}
            for pid in session.parts
        }
        for path, record in records:
            key = record["task"]["key"]
            if key.startswith("B2/approve/") and record["outcome"] == "approved":
                part = key.split("/", 2)[2].rsplit("/", 1)[0]
                if part in status:
                    status[part]["status"] = "approved"
        for task in pending:
            key = task["key"]
            if not key.startswith(("B2/propose/", "B2/check/", "B2/approve/")):
                continue
            part, attempt = key.split("/", 2)[2].rsplit("/", 1)
            if part not in status:
                continue
            item = status[part]
            item["status"] = {
                "propose": "revising" if int(attempt) > 1 or part in rollouts else "preparing",
                "check": "checking", "approve": "ready",
            }[key.split("/")[1]]
            if item["status"] == "ready":
                item["reapproval"] = part in signed_parts
                item["ticket"] = digest(task)
                item["proposal_record"] = str(self.case.records[task["inputs"][0]][0])
                item["ready_at"] = self.case.records[task["inputs"][1]][0].stat().st_mtime_ns
        queue = sorted((item for item in status.values() if item["status"] == "ready"),
                       key=lambda item: item["ready_at"])
        return {
            "parts": list(status.values()), "queue": [item["part_id"] for item in queue],
            "policy_pending": any(task["key"] == "B2/policy" for task in pending),
            "final_pending": any(task["key"] == "B2/final" for task in pending),
            "final_approved": any(record["task"]["key"] == "B2/final" for _, record in records),
        }

    def presented(self, session, part, progress):
        item = next((item for item in progress["parts"] if item["part_id"] == part), None)
        if item is None:
            raise ValueError("Unknown placement.")
        approved = [row["part_id"] for row in progress["parts"] if row["status"] == "approved"]
        signed = read_confirmations(session)["parts"].get(part)
        if item["status"] == "approved":
            from b2_rollout import approved_treatment
            try:
                snapshot = approved_treatment(self.case, part)
            except ValueError:
                snapshot = signed
        elif item["status"] == "ready":
            record = json.loads(Path(item["proposal_record"]).read_text(encoding="utf-8"))
            snapshot = proposal_snapshot(record)
        else:
            snapshot = signed  # Keep the previous signed colors visible during rework.
        if not snapshot:
            return dict(plan=None, approved_parts=approved, total_parts=len(session.parts), ready=False)
        plan = snapshot["plan"]
        revision = snapshot["proposal_revision"]
        if plan["manifest_sha256"] != session.digest or plan["part_id"] != part or plan_revision(plan) != revision:
            raise ValueError("The checked proposal belongs to a different geometry or revision.")
        return dict(plan=plan, proposal_revision=revision,
                    proposal=dict(faces=[dict(face=row["face"]) for row in plan["faces"]]),
                    ready=item["status"] == "ready", approved=item["status"] == "approved",
                    approved_parts=approved, total_parts=len(session.parts))

    def confirm(self, session, request):
        from b2_review import validate_decision
        from b2_sets import validate_face

        part = request["part_id"]
        progress = self.progress(session)
        shown = self.presented(session, part, progress)
        if not shown["ready"] or shown["proposal_revision"] != request.get("proposal_revision"):
            raise ValueError("The displayed proposal is no longer ready for approval.")
        plan = shown["plan"]
        refs = [validate_face(row["face"], session.parts) for row in plan["faces"]]
        expected = {(part, index) for index in range(1, session.parts[part][1].Extent() + 1)}
        if len(refs) != len(expected) or set(refs) != expected:
            raise ValueError("The proposal must cover exactly the faces of this placement.")
        decisions = {tuple(row["face"]): row["decision"] for row in plan["faces"]}
        for row in plan["faces"]:
            if row["decision"] not in {"keep", "simplify", "omit"}:
                raise ValueError("Invalid face decision.")
            if row["decision"] != "keep" and row["face"] in session.unrendered_faces:
                raise ValueError("A changed face could not be displayed.")
        draft = session.state()["draft"]
        expected_contacts = {row["candidate_id"] for row in draft["reviews"]
                             if any(ref[0] == part for ref in row["faces"])}
        contacts = plan["contacts"]
        if len(contacts) != len(expected_contacts) or {row["candidate_id"] for row in contacts} != expected_contacts:
            raise ValueError("The proposal does not cover the current contact candidates.")
        for contact in contacts:
            pair = validate_decision(contact, session.parts)
            if not any(pid == part for pid, _ in pair) or contact["decision"] == "pending":
                raise ValueError("A contact falls outside this placement or is unresolved.")
            if contact["decision"] == "accepted" and any(
                decisions.get(ref) == "omit" for ref in pair
            ):
                raise ValueError("An accepted contact face may not be omitted.")
        result = approve_part(session, request, prepared=(plan, shown["proposal_revision"], shown["proposal"]),
                              active_approved=shown["approved_parts"])
        evidence = confirmation_path(session).read_bytes()
        directory = self.case.root / "review"
        directory.mkdir(exist_ok=True)
        snapshot = directory / f"b2-approval-{sha256(evidence).hexdigest()[:16]}.json"
        snapshot.write_bytes(evidence)
        ticket = next(item["ticket"] for item in progress["parts"] if item["part_id"] == part)
        files = [snapshot]
        if result.get("confirmed_output"):
            handoff = Path(result["confirmed_output"]) / "b3-input.json"
            if handoff.is_relative_to(self.case.root):
                files.append(handoff)
        self.case.record(ticket, "approved", files, [], shown["proposal_revision"])
        return result
