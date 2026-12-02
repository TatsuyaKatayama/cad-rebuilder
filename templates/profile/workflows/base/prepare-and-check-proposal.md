# B2 · Prepare, check and approve a placement
At B2 entry, ask the user for the assembly-wide simplification policy and
confirm it before dispatching proposals. Record threshold and boundary
choices (for example, faces containing an edge at most 5 mm, fillets or
chamfers), required contacts and openings, and how exceptions take priority.
Use b2-policy to save the confirmed instruction. Each proposer and checker
uses the same policy evidence. Compare equivalent features on similar
placements using approved comparisons; explain differences in contact,
opening, geometry, or policy when the decisions differ.

The proposer saves the combined contact and simplification plan, revision,
reasons and open questions. The independent checker checks that same revision
and records presentable or revise. Presentable can include explicitly identified
questions for the user. The parent shows presentable revisions one at a time,
records the user's combined decision using the existing review UI or its
confirmation interface, then snapshots the decision for the workflow.
For an approval, include a JSON snapshot of the UI's part confirmations.
Pass --proposal-revision for proposal, check and placement approval.

While the user reviews a displayed placement, dispatch other ready placement
proposal and check tasks with b2-parallel in the background. Prepare shared
contact candidates once and keep them available in the case folder.
For a requested horizontal rollout,
record the target placements and the semantic instruction in the case, then
prepare and check those targets in the background. Remap features on each
target geometry. When a target already has a proposal, reopen its affected
task and recheck the new revision. Apply only the requested delta to the
latest saved plan and have the checker verify earlier decisions are retained.
Skip approved placements by default. Include an approved placement only when
the user specifically authorizes revision, including mating placements affected
by a shared contact correction. Preserve any published revision during
review; withdraw it and request fresh approval if its conditions change.
Present checked revisions as they finish and the review slot becomes free.
Keep working on pending tasks when a result cannot yet be shown. Each target
still needs its own current confirmation or explicit batch adoption.

When the instruction cites a similar placement, use compare-similar-placements
to attach the assembly and datum-aligned comparisons to the proposal evidence.
The checker verifies the datum correspondence and the target's own face IDs.

Archive the two review judgments before contact edits. Reopen affected
placement proposals and repeat checks and approvals when shared conditions
change. After every placement has a current approval, show the complete
assembly and record the user's separate final confirmation with the B3 handoff.
