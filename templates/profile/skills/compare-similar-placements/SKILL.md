---
name: compare-similar-placements
description: Compare B2 reference and target CAD in assembly and datum-aligned images, including reversed parts.
---

Use `tools/b2_compare_placements.py` with the B1 bundle, source and target
placement IDs, and a new evidence directory. Pass the reference approval and
target proposal via `--reference-plan` and `--target-plan`. View the images
before interpreting the colors. Face labels refer to each placement separately.

First inspect the assembly view. Identify corresponding physical datums such
as the mating face, bore axis and a clocking feature. Record an origin, a Z
direction and an X direction for each placement in world coordinates and
pass them with `--alignment`. For reversed FH/RH orientations, choose local
positive Z on each part to point towards the same functional side. Use
`--section-y-mm` to compare equal local offsets through a bore or passage.
Inspect the aligned front, top, isometric and section images together.

The proposer uses the images and measurements to locate the target features
and prepares its color plan. The checker independently verifies the datums,
the corresponding faces and any differing contact or opening conditions.
Where images are inconclusive, measure axes, diameters or face adjacency
with the existing B2 tools and record what remains uncertain. Keep image and
datum evidence in the case and explain intentional differences.
