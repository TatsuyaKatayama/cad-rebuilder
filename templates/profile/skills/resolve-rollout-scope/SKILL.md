---
name: resolve-rollout-scope
description: Resolve horizontal rollout scope from checked placements.
---

Use advance_case.py CASE b2-rollout with repeated --part placement IDs or names, or --all for exhaustive feature discovery. The lookup is implemented in tools/b2_rollout.py. Resolve named scope and reference ambiguity before dispatch. Preserve the original words and the intended treatment.
