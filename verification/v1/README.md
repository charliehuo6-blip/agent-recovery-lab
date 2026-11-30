# External verification packet v1

**Request:** independently run one local case and report whether the instructions,
measured outcomes and stated limitations hold. A failure to install or reproduce
is useful feedback. No endorsement is requested.

The experiment is fixed at
[`b51b57c088082246b8ca24d4c91791253d83eba3`](https://github.com/charliehuo6-blip/agent-recovery-lab/tree/b51b57c088082246b8ca24d4c91791253d83eba3).
The packet is separate from that subject commit: use a detached worktree so later
documentation changes cannot silently change the experiment. Keep this packet
checkout for its collector and feedback template. Record its commit too if you
share a review. [Machine-readable contract](protocol.json).

## Choose the kind of review

| Route | What it establishes | What it does not establish |
| --- | --- | --- |
| Live Huey run below | Local consumer crashes and recovery outcomes on your machine | Production safety or remote-write atomicity |
| Audit archived evidence | Internal consistency of existing records | That you independently executed the experiment |
| Upstream code/contract review | Whether the semantics and scope are useful and accurate | Adoption, a merged fix or endorsement |

Start with the live Huey route. There is one dependency, no server to configure,
and no GPU, model or API key. Installation can download free packages; execution
uses local CPU, SQLite files and child processes. The recorded Windows run took
about 55 seconds excluding installation. Allow 10–15 minutes for first-time setup
and feedback; downloads and different hardware can take longer. Linux/macOS are
valuable additional environments, but are not covered by the author's results.

## 1. Pin the subject and prepare the environment

From a writable directory, with Git and Python 3.13 installed:

```sh
git clone https://github.com/charliehuo6-blip/agent-recovery-lab.git agent-recovery-review
cd agent-recovery-review
git rev-parse HEAD
git worktree add --detach ../agent-recovery-subject b51b57c088082246b8ca24d4c91791253d83eba3
cd ../agent-recovery-subject
git rev-parse HEAD
```

The final command must print `b51b57c088082246b8ca24d4c91791253d83eba3`.
Use a fresh clone if these directory names already exist; do not overwrite an
existing checkout. The first SHA identifies the packet, the second the experiment.

Windows PowerShell:

```powershell
py -3.13 -m venv .venv-huey
.venv-huey\Scripts\python.exe -m pip install --require-hashes -r integrations/huey/requirements.txt
.venv-huey\Scripts\python.exe -m pip install .
```

macOS/Linux equivalents (not validated locally by the author):

```sh
python3.13 -m venv .venv-huey
.venv-huey/bin/python -m pip install --require-hashes -r integrations/huey/requirements.txt
.venv-huey/bin/python -m pip install .
```

Stop on an installation error and complete the failure feedback. Use the same
environment's Python for every following command. With uv, the equivalent two
installation commands are `uv pip install --python .venv-huey --require-hashes -r integrations/huey/requirements.txt`
and `uv pip install --python .venv-huey .`; a populated cache permits `--offline`.
The author's packet validation used this offline uv route and a non-editable install.

## 2. Execute the experiment, then audit it

From `agent-recovery-subject`, Windows PowerShell:

```powershell
.venv-huey\Scripts\python.exe integrations/huey/run.py --work experiments/local/review-work --output experiments/local/review-evidence --repeats 1
.venv-huey\Scripts\python.exe scripts/audit_huey.py experiments/local/review-evidence
```

On macOS/Linux replace `.venv-huey\Scripts\python.exe` with `.venv-huey/bin/python`.
Both directories must be new. For another run choose different names consistently
in the run, audit and collection commands. Do not run Python with `-O` or set
`PYTHONOPTIMIZE`; the auditor uses assertions.

The run ends with `Recorded 17 cases. Run scripts/audit_huey.py to verify outcomes.`
Both commands must exit 0. The audit must report:

| Strategy | Cases | Completed once | Missing posting | Extra postings | Committed without result |
| --- | ---: | ---: | ---: | ---: | ---: |
| native | 5 | 1 | 3 | 0 | 1 |
| replay | 5 | 4 | 0 | 1 | 0 |
| durable | 5 | 5 | 0 | 0 | 0 |

Also required: **17 cases, 97 fresh child processes, nine hard-killed consumers,
one concurrency control and one payload-conflict control**. The failures of native
restart and blind replay are expected measured outcomes. A timeout, import error,
skipped case or unexpected assertion is not a successful reproduction.

The durable strategy uses an application transaction receipt as its completion
authority; it does not restore the missing original Huey result. Its guarantee
depends on the business write and receipt sharing the same SQLite transaction.
The ledger is controlled test data, not a real payment system. Read the pinned
[design and limits](https://github.com/charliehuo6-blip/agent-recovery-lab/blob/b51b57c088082246b8ca24d4c91791253d83eba3/integrations/huey/README.md).

## 3. Collect results locally

Still inside the pinned subject checkout:

```powershell
.venv-huey\Scripts\python.exe ../agent-recovery-review/verification/v1/collect.py --repo . --evidence experiments/local/review-evidence --output experiments/local/verification.zip
```

Expected output:

```text
VERIFIED: 17 cases match the pinned baseline.
Bundle created locally. Review feedback.md and files before sharing; nothing was sent.
```

The collector requires the exact subject commit and no tracked modifications. It
reruns that commit's auditor and checks the exact one-repeat outcome. It never
overwrites an existing output. It creates:

```text
verification.zip
  verification.json
  feedback.md
  evidence/episodes.jsonl
  evidence/protocol.json
  evidence/status.json
  evidence/manifest.json
```

`verification.json` contains the subject SHA, source collector hash, environment
reported by the run, elapsed time, outcome summary and raw evidence hashes. It does
not add your username, hostname, environment variables or directory paths. Only
the four named evidence files are copied; private logs and databases are excluded.
This is a structural audit, not proof of who executed the experiment. Previously
copied evidence could also pass, so the reviewer must state what they actually ran.

Extract the ZIP, fill in `feedback.md`, and review all files before sharing. If you
have manually added private information to the evidence, remove it from anything
you share and explain the modification; do not describe edited evidence as the
original audited bundle. You can send the filled feedback separately without
repacking the evidence. No upload or message is performed by the collector.

## If anything fails

Use [feedback.md](feedback.md) without a bundle if necessary. Report the relative
command, OS/Python version, failed stage and concise error. Keep partial evidence;
do not alter the expected table to make the run pass.

| Error | Next step |
| --- | --- |
| Dependency/setup failure | Check Python 3.13 and the same environment for installation and execution |
| Existing run directories | Select new work and evidence directories |
| Gate timeout or worker failure | Inspect that case's private log, then share only the relevant redacted error |
| `WRONG_COMMIT` / `MODIFIED_SOURCE` | Use the detached pinned checkout, without changing tracked files |
| `INCOMPLETE_EVIDENCE` / `AUDIT_FAILED` | Preserve the failed run; send failure feedback instead of a verified bundle |
| `WRONG_MATRIX` | Run `--repeats 1`; the published 51-case archive is not this live-review result |
| `OUTPUT_EXISTS` | Choose a new ZIP filename |
| `OUTPUT_LOCATION` | Keep the output ZIP outside the evidence directory |
| `INPUT_ERROR` | Check Git availability and paths; confirm the run produced all four files |
| `OPTIMIZED_PYTHON` | Remove `-O` and unset `PYTHONOPTIMIZE` |

For archive-only review, the pinned checkout supports
`python scripts/audit_huey.py experiments/huey-v1`. Label that feedback as an audit
of saved evidence, not an independent live run.

## Review materials and status

- [Independent reproduction invitation draft](invitation.md).
- [Separate LangGraph and Huey upstream review drafts](upstream-review.md).
- [Feedback template for successful and failed attempts](feedback.md).
- [Author's local packet validation](validation.json).
- [Example result receipt from the author's self-check](author-self-check.json).

No independent review is claimed by this packet. Author self-checks, independent
reproduction, maintainer comments, accepted contributions and real-workflow use
must be recorded as separate evidence. The invitation and review notes are drafts;
publishing them here does not mean they have been sent to anyone.
