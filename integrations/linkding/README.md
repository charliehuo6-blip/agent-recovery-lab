# linkding: snapshot completion after a consumer crash

This case runs linkding's Django models, file-backed SQLite, and Huey 2.5.5.
The source is fixed at
[`27b7303baf41bb28babc610ac8eaa486e1ddfab5`](https://github.com/sissbruecker/linkding/tree/27b7303baf41bb28babc610ac8eaa486e1ddfab5).
The browser and content-type request are replaced by local fixtures. No model,
API key, Docker, or paid service is required. Dependency setup needs downloads
unless the packages are already cached.

## The recovery problem

HTML snapshot creation saves a completed asset, then updates its bookmark's
`latest_snapshot` pointer. Killing the writer between those saves can leave a
complete asset with an empty or old pointer. Startup recovery only selects
pending assets, so it does not repair that state.

The candidate [patch](atomic-html-completion.patch) wraps only the two final
database saves in `transaction.atomic()`. Browser and file operations stay outside
the transaction. This is a local proposed fix, not an accepted upstream change.

linkding already starts its consumer with `run_huey -f` in its Supervisor
configuration. That flag clears stale task locks. The consumer experiment honors
that behavior and includes a no-flush negative control. It does not claim that
linkding's normal startup lacks lock recovery.

## Prepare the pinned source

Run from the agent-recovery-lab root. Use Python 3.13 and Git.
The recorded environment is Windows with Python 3.13.2; other operating systems
have not been validated. Do not point these scripts at production data.

```powershell
New-Item -ItemType Directory -Force experiments/local | Out-Null
git clone https://github.com/sissbruecker/linkding.git experiments/local/linkding
git -C experiments/local/linkding checkout --detach 27b7303baf41bb28babc610ac8eaa486e1ddfab5
git -C experiments/local/linkding worktree add --detach ../linkding-patched 27b7303baf41bb28babc610ac8eaa486e1ddfab5
$patch = (Resolve-Path integrations/linkding/atomic-html-completion.patch).Path
git -C experiments/local/linkding-patched apply --check $patch
git -C experiments/local/linkding-patched apply $patch
py -3.13 -m venv experiments/local/linkding-env
experiments/local/linkding-env/Scripts/python.exe -m pip install --require-hashes -r integrations/linkding/requirements.txt
experiments/local/linkding-env/Scripts/python.exe -m pip install pytest==9.0.3 pytest-django==4.11.1
```

Runtime requirements come from the pinned upstream lock. uWSGI is excluded
because this test does not serve the web application and was run on Windows.
The test-only dependencies above are installed separately.

## Run the live consumer and producer cases

```powershell
experiments/local/linkding-env/Scripts/python.exe integrations/linkding/consumer_probe.py --baseline experiments/local/linkding --patched experiments/local/linkding-patched --output experiments/local/linkding-consumer
```

The output directory must be new. Each case creates its own database, task queue,
and asset folder. The script starts a real Huey `Consumer.run()` loop with two
thread workers and its startup hooks. It kills the entire consumer child process
at the selected save boundary, then starts a new consumer process. The periodic
scheduler is disabled, and queue polling is shortened for the test. Supervisor,
the web server, and a real browser are not started.

The eight cases cover both source versions:

| Case | Original | Transaction patch |
| --- | --- | --- |
| Kill between saves; restart with lock flush | Lock cleared, pointer still missing | Lock cleared, pending work recovered |
| Same kill; restart without lock flush | Stale lock retained | Stale lock retained, pending work blocked |
| Add a second snapshot while the first is running, different timestamp seconds | Both contents preserved | Both contents preserved |
| Same overlap, timestamps forced into the same second | Earlier content overwritten | Earlier content overwritten |

`PASS` means the case matched its stated expectation, including the negative
controls and known failures. It does not mean every case recovered successfully.
The concurrent cases use a second producer process while the first task holds
the snapshot lock. Two worker threads execute the queued work; this is not a
test of multiple independent consumers or distributed locking.

## The separate filename collision

The filename contains the snapshot creation timestamp to second precision and
the URL, but no asset ID. Two assets for the same bookmark in the same second
therefore share a file. The test forces that timestamp boundary and writes a
different payload for each asset. Both rows become complete, but the earlier
row reads the later payload. Using timestamps two seconds apart is the control.

This remains unresolved by the database patch. The test demonstrates a naming
collision, not a measured production incident rate. It does not require browser
operations to execute simultaneously.

## Smaller regression and service-level controls

Copy `test_atomic_snapshot_completion.py` into `bookmarks/tests/` in either
upstream checkout, then run the prepared Python executable from that checkout:

```text
python -m pytest bookmarks/tests/test_atomic_snapshot_completion.py -q
```

Expected: original code has two failures and one pass; patched code has three
passes. The patched test plus `test_bookmarks_tasks.py` and
`test_assets_service.py` passed all 90 tests locally. Create `data/assets`,
`data/favicons`, and `data/previews` first if needed. Windows filename tests may
require a shorter writable `TEMP` and `TMP` directory.

For the twelve service-writer controls, including an existing snapshot pointer:

```powershell
experiments/local/linkding-env/Scripts/python.exe integrations/linkding/process_probe.py --baseline experiments/local/linkding --patched experiments/local/linkding-patched --output experiments/local/linkding-service
```

That script kills the service writer directly and executes startup recovery in
a new process. Its scope is narrower than the full consumer loop above.

## Evidence and limits

See [saved results](../../experiments/linkding-v1) and the
[technical report](../../reports/linkding-recovery.md). Results contain constructed
case summaries; raw local databases and logs remain outside version control.
Published file hashes identify the reproduction scripts and patch.

All runs are local author verification. There is no independent reproduction,
maintainer acceptance, or production deployment evidence. The patch does not
cover PostgreSQL, power loss, PDF snapshots, uploads, or repairing rows that were
already inconsistent. Files remain outside database transactions. The default
lock-flush behavior is tested after the old consumer has died; clearing locks
while another consumer is still active is outside this experiment.

If setup fails, report the pinned commit, OS, Python version, command and first
error after removing private paths and credentials. A timeout or early exit
leaves a local case log for diagnosis. Do not report a partial result file as a
completed run; the consumer suite must contain all eight cases.
