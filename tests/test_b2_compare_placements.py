import json
import unittest

from PIL import Image

import test_b2_web as fixtures
from b2_compare_placements import compare, datum_frame
from b2_confirm import confirmation_state


class PlacementComparisonTests(unittest.TestCase):
    def test_reversed_datums_and_revision_bound_images(self):
        fixture = fixtures.WebReviewTests(methodName="test_pending_handoff_blocked")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        def frame(direction):
            return dict(origin_mm=[0, 0, 0], z_direction=[0, 0, direction], x_direction=[1, 0, 0])

        alignment = dict(reference=frame(1), target=frame(-1))
        self.assertEqual(datum_frame(alignment["target"])[1][:, 2].tolist(), [0, 0, -1])
        plans = []
        for part in ("1/1", "1/2"):
            packet = confirmation_state(fixture.session, part)
            path = fixture.bundle / f"plan-{part[-1]}.json"
            path.write_text(json.dumps(packet), encoding="utf-8")
            plans.append((path, packet["proposal_revision"]))
        output = fixture.bundle / "comparison"
        result = compare(fixture.bundle, "1/1", "1/2", output, alignment=alignment,
                         reference_plan=plans[0][0], target_plan=plans[1][0], sections=(0.5,))
        self.assertEqual(result["plan_revisions"], [item[1] for item in plans])
        self.assertEqual(len(result["images"]), 7)
        self.assertEqual(result["sections"][0]["edge_counts"], [4, 4])
        with Image.open(output / "aligned-front.png") as image:
            self.assertGreater(image.width, image.height)
            self.assertGreater(len(image.getcolors(20000)), 8)
        with self.assertRaisesRegex(ValueError, "Color plan does not match"):
            compare(fixture.bundle, "1/1", "1/2", fixture.bundle / "wrong",
                    reference_plan=plans[1][0])
