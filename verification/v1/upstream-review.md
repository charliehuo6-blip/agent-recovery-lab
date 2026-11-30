# Upstream review notes — drafts, not sent

These are separate review requests. Neither project is asked to adopt the whole
lab. Before any future outreach, check current discussions, contribution rules and
candidate patches; the notes below do not establish current approval or assignment.

## LangGraph: confirm the cancellation contract first

Suggested context: a reply to the existing discussion or a relevant fix PR after
testing its exact commit. Avoid repeating the existing Gitea summary.

> I reduced the repeated-cancellation case to a standalone two-case pytest file.
> A single cancellation lets asynchronous tool cleanup finish; cancelling the
> graph again during cleanup interrupts it on the pinned baseline. The proposed
> assertion is that cleanup finishes before the graph returns cancellation.
>
> Is that behavior intended to be guaranteed, or should a second cancellation be
> allowed to interrupt cleanup? This is adjacent to #9678's ordinary tool-error
> path, so I would not treat a failure as evidence that the sibling-error fix is
> incomplete without agreement on scope.
>
> [Standalone test](https://github.com/charliehuo6-blip/agent-recovery-lab/blob/b51b57c088082246b8ca24d4c91791253d83eba3/reproducers/langgraph_repeated_cancel.py)
> · [Baseline, controls and limits](https://github.com/charliehuo6-blip/agent-recovery-lab/blob/b51b57c088082246b8ca24d4c91791253d83eba3/reproducers/README.md)

Baseline: LangGraph 1.2.24, prebuilt 1.1.3, Python 3.13.2 on Windows.
Run the standalone file with pytest and pytest-asyncio in the appropriate environment:

```sh
python -m pytest langgraph_repeated_cancel.py -q -o asyncio_default_fixture_loop_scope=function
```

The pinned baseline yields one pass, one cleanup assertion failure and exit 1.
For a candidate PR, use its development environment rather than reinstalling the
baseline pins. Record the candidate SHA and actual outcome before adding any
candidate-specific claims. A maintainer's decision that this behavior is out of
scope is a useful result; do not relabel it as acceptance of the test contract.

## Huey: review an application recipe, not a bug claim

Suggested context: an appropriate documentation/example discussion after checking
current project guidance. Prepare an upstream-shaped example only if the scope is
welcome; this packet is an external review aid, not an upstream PR.

> I made a small SqliteHuey crash-recovery example around the documented loss of
> in-flight tasks. It shows both the missing-write case and a duplicate when a
> caller blindly replays after the business commit.
>
> The application alternative records intent before enqueue and commits its local
> SQLite write and receipt together. It does not change Huey or claim safety for
> remote writes. Would this be useful as a recovery recipe, and is the explanation
> of Huey's delivery/result behavior accurate?
>
> [Reproduction and scope](https://github.com/charliehuo6-blip/agent-recovery-lab/blob/b51b57c088082246b8ca24d4c91791253d83eba3/integrations/huey/README.md)
> · [Application adapter](https://github.com/charliehuo6-blip/agent-recovery-lab/blob/b51b57c088082246b8ca24d4c91791253d83eba3/src/recovery_lab/ledger_outbox.py)

Specific review questions:

- Does the experiment represent the documented hard-crash behavior fairly?
- Is using an application receipt while the original Huey result remains missing
  clearly explained?
- Are the same-database atomicity requirement and unsupported remote effects clear?
- Is this best kept as an external example, or would a smaller recipe be useful?

No novel algorithm, production incident rate, maintainer endorsement or external
adoption is claimed. Reviewing this description, running the fixture, accepting a
documentation contribution and deploying the pattern are different outcomes.
