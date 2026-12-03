# External policy check

On December 1, 2026, XBSTACK contributor `1320800521` reported running a
separate SQLite fixture after reviewing the three recovery controls.
Their environment was macOS arm64, Python 3.10.2 and SQLite 3.35.5.
All three assertion-based cases passed, according to their report.

[Reviewer report](https://github.com/xbstack/langgraph-timeout-resume-side-effect-repro/issues/1#issuecomment-7298376495)
and [fixed source](https://github.com/xbstack/langgraph-timeout-resume-side-effect-repro/blob/a852111235d38d3b4c0c4dbe8f7ca274e93fa976/repro/empty_lookup_policy_contract.py).
The reviewer read this project's review guide at
`dba32d3631ffb18213babf23eb968d698e27db04`.

| Case | Reported outcome |
| --- | --- |
| A claimed write is pending and lookup returns nothing | Recovery waits; the original write later commits once |
| No claim and no request was sent | Recovery makes one first write |
| A durable claim exists but no write occurred | Recovery leaves the operation unresolved |

This is external execution of a separately implemented synthetic policy fixture.
It supports the distinction between avoiding duplicate writes and completing work.
The reviewer did not run this repository's Gitea or LangGraph integration because
Gitea and Python 3.13 were unavailable on their current PATH. Their fixture uses a
local SQLite transaction, which does not establish atomicity across a remote API.
There is no claim here of independently reproduced browser, HTTP or worker recovery.
The environment and pass results above are reviewer-reported, not measurements
collected by this project. The linked source was inspected when recording this note.

## Next independent check

The remaining target is a live run of the same three controls with Gitea and the
client processes. Use the [local launcher](../LOCAL_REVIEW.md), starting with its
`--check-only` option to identify missing prerequisites before installing anything.
Keep Python 3.13 and Gitea 1.26.4 as the specified integration environment; the
synthetic result on Python 3.10 does not establish integration compatibility.

A useful result records the exact commit, OS, Python and Gitea versions, the
command, and all three outcomes. Share the launcher's `feedback.zip` after review.
If setup fails, report the failing prerequisite or command instead of marking the
integration as passed.
