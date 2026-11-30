---
name: coordinate-parallel-review
description: Dispatch parallel B2 tasks and collect presentable proposals.
---

Use advance_case.py CASE b2-parallel PROVIDERS --workers N with tools/b2_parallel.py. Start it as one background process and consume ready_for_review events while the user reviews. Present one checked revision at a time. Compare all scoped placements with saved results, including no-match reports. Resume failed or revised work from status after reviewing the evidence.
