"""Combined per-part approval is explicit, current and separate from B3."""
from pathlib import Path
import json
import unittest
from unittest.mock import patch
import test_b2_web as fixtures
from b2_confirm import build_part_plan, confirmation_state, approve_part, confirmation_path
from b2_case_review import CaseReview
from b2_rollout import register_rollout
from advance_case import digest


class CombinedConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.WebReviewTests(methodName='test_pending_handoff_blocked')
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def approve(self,pid):
        state=confirmation_state(self.f.session,pid)
        return approve_part(self.f.session,dict(part_id=pid,proposal_revision=state['proposal_revision']))

    def test_preview_does_not_approve_and_one_click_binds_both_stages(self):
        state=confirmation_state(self.f.session,'1/1')
        self.assertFalse(state['approved'])
        self.assertFalse(confirmation_path(self.f.session).exists())
        self.assertTrue(state['plan']['contacts'])
        self.assertEqual(len(state['plan']['faces']),6)
        result=self.approve('1/1')
        self.assertTrue(result['approved'])
        self.assertEqual(result['approved_parts'],['1/1'])
        self.assertFalse(self.f.review.exists())
        self.assertFalse(list(self.f.bundle.glob('confirmed-b2-*')))

    def test_stale_display_rejected_and_contact_change_requires_reconfirmation(self):
        self.f.session.save(self.f.accepted())
        state=confirmation_state(self.f.session,'1/1')
        self.approve('1/1')
        request=self.f.accepted()
        request['item']['condition']['tolerance_mm']=.02
        self.f.session.save(request)
        self.assertFalse(confirmation_state(self.f.session,'1/1')['approved'])
        with self.assertRaises(ValueError):
            approve_part(self.f.session,dict(part_id='1/1',proposal_revision=state['proposal_revision']))

    def test_all_placements_materialize_guarded_handoff_in_new_directory(self):
        self.approve('1/1')
        self.approve('1/2')
        result=self.approve('1/3')
        output=Path(result['confirmed_output'])
        self.assertTrue((output/'b3-input.json').exists())
        self.assertTrue((output/'review.simplification.json').exists())
        self.assertEqual(len(result['approved_parts']),3)
        self.assertFalse(self.f.review.exists())

    def test_prepared_plan_is_reused_until_review_inputs_change(self):
        session = self.f.session
        with patch('b2_confirm.build_part_plan', wraps=build_part_plan) as build:
            ready = confirmation_state(session, '1/1')
            self.assertEqual(confirmation_state(session, '1/1'), ready)
            self.assertEqual(build.call_count, 1)
            self.assertFalse(confirmation_path(session).exists())
            session.save(self.f.accepted())
            self.assertNotEqual(confirmation_state(session, '1/1')['proposal_revision'],
                                ready['proposal_revision'])
            self.assertEqual(build.call_count, 2)

    def test_case_queue_gates_approval_and_preserves_signed_colors(self):
        session = self.f.session
        root = self.f.bundle
        source = root / 'workflow-source.step'
        source.touch()
        (root / 'case.json').write_text(json.dumps({"input": str(source), "schema_version": 2}),
                                       encoding="utf-8")
        review = CaseReview(root)
        case = review.case

        def record(key, outcome, evidence, placements=(), revision=None):
            task = next(item for item in case.next() if item["key"] == key)
            return case.record(digest(task), outcome, evidence, list(placements), revision)

        record("B1", "ok", [root / "assembly.json"], session.parts)
        self.assertTrue(review.progress(session)["policy_pending"])
        policy = root / "policy.json"
        policy.write_text('{"instruction":"keep openings"}', encoding="utf-8")
        record("B2/policy", "approved", [policy])
        part = "1/1"
        plan = confirmation_state(session, part)
        revision = plan["proposal_revision"]
        proposal = root / "checked-proposal.json"
        proposal.write_text(json.dumps(plan), encoding="utf-8")
        record(f"B2/propose/{part}/1", "ok", [proposal], revision=revision)
        self.assertFalse(review.progress(session)["queue"])
        record(f"B2/check/{part}/1", "presentable", [proposal], revision=revision)
        self.assertEqual(review.progress(session)["queue"], [part])
        with self.assertRaises(ValueError):
            review.confirm(session, {"part_id": part, "proposal_revision": "wrong"})
        review.confirm(session, {"part_id": part, "proposal_revision": revision})
        rollout = register_rollout(case, "new instruction")
        self.assertIn(part, rollout["skipped_approved"])
        signed = review.presented(session, part, review.progress(session))
        self.assertTrue(signed["approved"])
        self.assertEqual(signed["proposal_revision"], revision)
        self.assertEqual(signed["plan"], json.loads(json.dumps(plan["plan"])))

    def test_repeated_directives_keep_order_and_previous_plan(self):
        root = self.f.bundle
        source = root / "workflow-source.step"
        source.touch()
        (root / "case.json").write_text(json.dumps({"input": str(source)}), encoding="utf-8")
        case = CaseReview(root).case
        case.record(digest(case.next()[0]), "ok", [root / "assembly.json"], ["1/1"])
        proposal = confirmation_state(self.f.session, "1/1")
        path = root / "previous.json"
        path.write_text(json.dumps(proposal), encoding="utf-8")
        case.record(digest(case.next()[0]), "ok", [path], [], proposal["proposal_revision"])
        register_rollout(case, "first correction")
        register_rollout(case, "second correction")
        packet = case.dispatch(digest(case.next()[0]))
        self.assertEqual([row["instruction"] for row in packet["rollout"]],
                         ["first correction", "second correction"])
        self.assertEqual(packet["previous_proposal"]["proposal_revision"], proposal["proposal_revision"])


if __name__=='__main__':unittest.main()
