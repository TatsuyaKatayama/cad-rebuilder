import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event
import unittest

from advance_case import Case, digest
from b2_confirm import plan_revision
from b2_parallel import part_id, run_parallel
from b2_rollout import register_rollout


class ParallelB2Tests(unittest.TestCase):
    def test_rollout_and_check_can_finish_while_another_placement_is_running(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'source.step'
            source.touch()
            (root / 'case.json').write_text(json.dumps({'input': str(source)}), encoding='utf-8')
            assembly = root / 'assembly.json'
            assembly.write_text(json.dumps({'nodes': [
                {'id': '1/1', 'name': 'FH'}, {'id': '1/2', 'name': 'RH'},
            ]}), encoding='utf-8')
            case = Case(root)
            case.record(digest(case.next()[0]), 'ok', [assembly], ['1/1', '1/2'])
            original = {task['key']: digest(task) for task in case.next()}
            request = register_rollout(case, 'Fill bolt holes', ['rh'])
            self.assertEqual(request['targets'], ['1/2'])
            revised = {task['key']: digest(task) for task in case.next()}
            self.assertEqual(original['B2/propose/1/1/1'], revised['B2/propose/1/1/1'])
            self.assertNotEqual(original['B2/propose/1/2/1'], revised['B2/propose/1/2/1'])
            both_started = Barrier(2)
            review_ready = Event()
            events = []

            def run(_config, packet, output, _timeout):
                part = part_id(packet)
                plan = dict(part_id=part, contacts=[], faces=[], manifest_sha256='fixture', rules=[])
                revision = plan_revision(plan)
                evidence = output / 'evidence.json'
                evidence.write_text(json.dumps({
                    'plan': plan, 'proposal_revision': revision,
                    'rollout_findings': {request['id']: 'no_match'} if part == '1/2' else {},
                }), encoding='utf-8')
                if packet['role'] == 'simplification-proposer':
                    both_started.wait(timeout=8)
                    if part == '1/1':
                        self.assertTrue(review_ready.wait(timeout=8))
                    outcome = 'ok'
                else:
                    outcome = 'presentable'
                return dict(outcome=outcome, proposal_revision=revision, evidence=[evidence.name])

            def emit(event):
                events.append(event)
                if event['event'] == 'ready_for_review' and part_id(event) == '1/2':
                    review_ready.set()

            self.assertEqual(run_parallel(case, {'simplification-proposer': {}, 'b3-checker': {}},
                                          2, 10, emit=emit, run=run), 0)
            ready = [part_id(e) for e in events if e['event'] == 'ready_for_review']
            self.assertEqual(ready, ['1/2', '1/1'])
            self.assertTrue(all(t['role'] == 'user' for t in case.next()))
