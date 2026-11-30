# Run a live recovery review

This launcher prepares an isolated Python environment, runs the three focused
LangGraph/Gitea cases, audits their results and creates a small feedback ZIP.
It uses local CPU, disposable files and loopback HTTP. No model, GPU, account,
API key or paid service is needed. It does not upload or send anything.

## Before you start

Install Python 3.13 and Git. Download Gitea 1.26.4 for your platform from the
[official release directory](https://dl.gitea.com/gitea/1.26.4/) and verify its
published checksum. The launcher uses the binary you supply; it does not download
or silently execute a different one. On POSIX systems make it executable.
Windows with Python 3.13.2 is the validated environment; Linux/macOS are unverified.

Clone the repository and enter it. If an invitation provides a full commit SHA,
check out that commit before running:

```sh
git clone https://github.com/charliehuo6-blip/agent-recovery-lab.git
cd agent-recovery-lab
git checkout --detach COMMIT_FROM_INVITATION
```

Replace `COMMIT_FROM_INVITATION` with the supplied SHA. A clean checkout is required.

## One command

From the repository root, replace the binary path:

```sh
python scripts/review_local.py --binary /path/to/gitea
```

In PowerShell, use `py -3.13` in place of `python` and a quoted path to `gitea.exe`.
If `gitea` is already on PATH, omit `--binary`.

The launcher checks Python, Git, the checkout and the Gitea version. It creates a
new environment and installs all pinned dependencies from the configured Python
package index. This first setup needs internet access and can take several minutes.
The live experiment itself uses only 127.0.0.1. Your global Python packages are not
changed. The checkout supplies the project code through PYTHONPATH to its children.

For a read-only preflight first, add `--check-only`. It checks the binary and
checkout without installing anything or running the experiment; it does not check
dependencies or prove that loopback connections work.

## What success means

The command must exit 0 and show all three results:

```text
pending: PASS: empty lookup; no redispatch; original commits once
undispatched: PASS: cancelled before claim/send; fresh recovery writes once
ambiguous: PASS: zero writes; remains unresolved (availability limitation)
Persisted comments: 2. Pending case: no redispatch. Ambiguous case: unresolved.
```

It then prints the local ZIP location. In the pending case, an early lookup finds
nothing while the original request is held. Recovery sends no additional POST;
after release it reconciles one committed comment. The undispatched control stops
before the journal claim and send, then permits recovery to write once.

The third case deliberately crashes after the journal claim but before sending.
It stays unresolved. PASS here means that limitation was reproduced, not that the
task completed. These are local, controlled failure cases, not a production safety
claim or proof of remote exactly-once execution.

## Share a result without sharing private logs

The default output is a new directory under `experiments/local/`. To choose a
location, pass `--output /path/to/new-directory`. Existing directories are rejected.

```text
review-.../
  feedback.zip       result.json and feedback.txt only
  evidence/          complete raw experiment evidence, retained locally
  private/           environment, generated credentials, databases and logs
```

Extract `feedback.zip`, read `result.json`, and fill in `feedback.txt`. You can
attach those two files to the discussion where you were invited. The ZIP contains
a constructed audit summary, commit, OS/Python version, durations and hashes.
It does not copy raw evidence or arbitrary metadata fields. No usernames, hostnames,
absolute local paths, credentials or logs are selected for the ZIP. Review any
text you add yourself before sharing. Never attach `private/`.

The summary cannot prove who ran it and does not replace the raw evidence for a
detailed technical audit. State whether you personally executed the experiment.
If a reviewer needs raw evidence later, inspect those files before sharing them.

## Reuse a prepared environment or local package cache

If you already installed the pinned requirements, avoid another download:

```sh
python scripts/review_local.py --binary /path/to/gitea --prepared-python /path/to/venv/python
```

Every required package version is checked before the run. On Windows the virtual
environment executable is `Scripts/python.exe`; on POSIX it is `bin/python`.

If you have uv and a populated cache, the launcher can create a fresh environment
and install from that cache without network access:

```sh
python scripts/review_local.py --binary /path/to/gitea --uv /path/to/uv --offline
```

A missing cached dependency is a setup failure. It does not fall back to online
installation. Without `--offline`, uv may download the pinned packages.

## When something fails

| Message | Next step |
| --- | --- |
| PREFLIGHT | Check Python 3.13, Git, and a clean fixed-commit checkout. Remove no files blindly; use a fresh clone if needed. |
| GITEA | Supply the correct executable, check its version and execution permission. |
| SETUP | Check internet access or cache availability and private/setup.log. |
| VERSIONS | The prepared environment is missing a pin or uses another Python version. Use a fresh environment. |
| LIVE | Local sockets or child processes may be blocked. Inspect private/run.log and private/run/gitea/server.log. |
| AUDIT | Keep the original evidence. Report the failed stage rather than editing records to pass. |
| BUNDLE | Check write permissions. Existing outputs are never overwritten. |

Errors show a stage code instead of printing potentially private tracebacks. Setup
commands have time limits; the live runner owns its child processes and uses its
existing bounded experiment stages. Failed attempts retain private diagnostics,
and do not produce a success ZIP. To retry, use a new output directory.
The launcher never automatically deletes your work or enables remote CI.

For individual case commands and the precise assumptions, see the
[focused review guide](integrations/langgraph/REVIEW.md).

[Author validation and sample feedback bundles](verification/launcher-v1/README.md)
record the tested setup routes. These are author self-checks, not independent runs.
