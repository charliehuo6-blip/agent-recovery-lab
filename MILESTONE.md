# Local validation milestone

Status as of December 1, 2026: implementation and local evidence complete;
independent live validation remains open. This is a review milestone, not a production
release or an upstream endorsement.

## Completed

* Reproducible recovery studies using real local applications and child processes.
* Three small linkding patches submitted as separate upstream PRs.
* A browser comparison covering nine interruption and retry scenarios, two source
  variants and two repetitions per scenario.
* Published input versions, source hashes, output HTML, original execution batches,
  an incomplete observation and the focused rerun.
* Offline audits with negative tests for missing or misleading evidence.
* A short live SingleFile service check that does not need a browser or database.

The frozen linkding evidence is at
[`355ca0c3865c391477cc078a00d93f47ca8bbc5b`](https://github.com/charliehuo6-blip/agent-recovery-lab/tree/355ca0c3865c391477cc078a00d93f47ca8bbc5b).
The browser comparison adds output validation to the previous two patches.
The standalone output-validation PR was also checked separately: seven service
tests and six subprocess controls pass on the upstream baseline with only that patch.
Counts from different studies are not added into a single success rate.

## Upstream review

| PR | Scope | Checked state |
| --- | --- | --- |
| [#1571](https://github.com/sissbruecker/linkding/pull/1571) | Atomic HTML snapshot completion | Open, not merged |
| [#1572](https://github.com/sissbruecker/linkding/pull/1572) | Asset filename collisions | Open, not merged |
| [#1573](https://github.com/sissbruecker/linkding/pull/1573) | Leftover SingleFile output | Open, not merged |

These are dated observations. The linked PRs are the authority for their current
status. Respond to concrete review or check failures when available. A lack of
response is not validation, and the project need not grow while review is pending.

## Remaining validation

Update on December 3: an external contributor has reported three passing synthetic
policy checks on macOS. The [source and scope](reports/external-policy-check.md)
are recorded separately. This does not complete the live reproduction milestone.

1. One developer independently runs a fixed version and reports their environment,
   commands and observed outcomes. Setup failures count as useful feedback, but
   not as successful reproduction.
2. Record the result with a public source or the reviewer's permission to quote it.
   Keep a short subprocess reproduction separate from a full browser reproduction.
3. Address confirmed defects in the code or instructions. Record upstream acceptance
   only if a maintainer explicitly approves or merges the relevant change.

The first external reproduction completes the independent-check milestone.
It does not establish production safety, adoption or correctness on every platform.
An upstream merge is a separate outcome and is not guaranteed by this milestone.

## Scope boundary

No new application integration or larger experiment matrix is required to present
this work. Reopen implementation for a reproducible defect, a broken reproduction
instruction, or specific upstream review. Keep previous evidence immutable and
publish follow-up results as a new record when behavior changes.

[Independent check and feedback form](verification/linkding-v1/README.md) ·
[Full study index](STUDIES.md)
