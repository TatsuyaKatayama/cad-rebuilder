# B2 · Prepare, check and approve a placement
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
task and recheck the new revision. Preserve any published revision during
review; withdraw it and request fresh approval if its conditions change.
Present checked revisions as they finish and the review slot becomes free.
Keep working on pending tasks when a result cannot yet be shown. Each target
still needs its own current confirmation or explicit batch adoption.

Archive the two review judgments before contact edits. Reopen affected
placement proposals and repeat checks and approvals when shared conditions
change. After every placement has a current approval, show the complete
assembly and record the user's separate final confirmation with the B3 handoff.
