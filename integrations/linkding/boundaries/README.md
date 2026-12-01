# Snapshot interruption boundaries

This study asks whether a pending snapshot reaches an honest terminal state after
its consumer or capture process stops. It uses PostgreSQL, a real Huey consumer,
SingleFile and Chrome against a loopback page. No remote page or model API is used.

## Prepare

Follow [the browser setup](../browser/README.md#dependencies) for the pinned
linkding source, Python dependencies, PostgreSQL binaries, SingleFile and Chrome.
Keep the combined checkout with the atomic completion and filename patches.
Make a second checkout of the same upstream commit, apply those two patches,
then apply `../patches/03-singlefile-output-validation.patch` to that checkout.
The new patch changes only SingleFile output validation and its service tests.

If `experiments/local/linkding` already contains the pinned checkout, prepare the
second variant from the lab root with:

```text
git -C experiments/local/linkding worktree add --detach ../linkding-checked 27b7303baf41bb28babc610ac8eaa486e1ddfab5
git -C experiments/local/linkding-checked apply ../../../integrations/linkding/patches/01-atomic-html-completion.patch
git -C experiments/local/linkding-checked apply ../../../integrations/linkding/patches/02-asset-filename-identity.patch
git -C experiments/local/linkding-checked apply ../../../integrations/linkding/patches/03-singlefile-output-validation.patch
```

## Short check without a database or browser

With the linkding Python environment, from the lab root:

```text
python integrations/linkding/boundaries/check_singlefile.py --source experiments/local/linkding-combined
python integrations/linkding/boundaries/check_singlefile.py --source experiments/local/linkding-checked --checked
```

Both commands should finish successfully and print six observations each.
The original accepts stale or newly written output after a nonzero exit, and accepts
stale output after a zero exit without a new write. The patch rejects those
cases. These short controls launch Python child processes with specified exit
codes; they do not claim to reproduce a browser failure themselves.

## Full real browser comparison

```powershell
python integrations/linkding/boundaries/local_run.py --postgres-bin path/to/pgsql/bin --singlefile path/to/single-file.exe --browser path/to/chrome.exe --combined experiments/local/linkding-combined --checked experiments/local/linkding-checked --output experiments/local/boundaries
```

Paths containing spaces must be quoted. Use a new output directory. The launcher
creates a private local PostgreSQL cluster and stops it in cleanup. Each case has
its own database, queue and HTTP fixture. The default repeats each of nine
scenarios twice on each source variant, producing 36 PASS lines in `matrix.log`.
PASS includes observed defects in the original source; it does not mean all
captures succeeded. For one diagnostic case, add
`--case-filter checked_failed_retry --repeats 1`.
To repeat one scenario on both versions, use `--case-filter killed_retry`.

```text
python scripts/audit_linkding_boundaries.py experiments/local/boundaries/cases
python scripts/audit_linkding_boundaries.py experiments/linkding-v5
```

The standard-library auditor checks recorded evidence, coverage and content
hashes. It does not rerun the browser. A filtered or incomplete run cannot pass
the full audit. Published evidence has two repetitions per case, not enough to
estimate a production failure probability.

## Boundaries and observations

| Scenario | How it is reached |
| --- | --- |
| normal | Capture, compress and commit without interruption |
| during_capture | Chrome requests CSS; the local server holds the response before the consumer tree is killed |
| after_capture | SingleFile returned and the temporary HTML exists, before compression |
| mid_gzip | 64 bytes were copied into gzip and flushed, without closing the stream |
| before_bookmark | Asset save ran inside the transaction, bookmark save has not run |
| after_commit | Snapshot helper returned, before releasing the task's snapshot lock |
| task_return | Huey's post-execute hook, after the application task released its lock |
| failed_retry | Interrupt after capture, then restart with a nonexistent browser executable |
| killed_retry | Interrupt after capture, then kill the retry's real SingleFile tree while Chrome awaits CSS |

The last two cases keep the consumer alive during the failed retry. They expose
whether linkding mistakes a previous attempt's temporary file for new output.
The patch removes that old output before launching and rejects nonzero exits.
It does not retry failed captures automatically. A failed capture should be
marked failure, without a latest-snapshot pointer.

The original source also leaves a suffixed ` (2).tmp` file when restarting after
capture or during compression. It saves the previous output and leaves the new
capture unused. The matrix records this separately from clean recovery. The
patched version must finish those cases without leftover temporary files.

Huey removes a queued item on dequeue. There is no separate durable task-ack
boundary here. linkding's startup scan finds pending database rows, with lock
flushing enabled. Completed rows should not be captured again.

Each observation records database status and pointer, pending count, queue and
lock state, physical gzip files, leftover temporary files, capture attempts and
offline rendering. A corrupt partial gzip is expected before restart in the
compression case. Its replacement must be readable afterward. Browser checks
cover text, CSS and an embedded PNG with HTTP and HTTPS blocked.

## Diagnosis and limits

Check `init.log`, `startup.log`, `matrix.log`, `shutdown.log`, then the affected
case's `init.log`, `crash.log`, `restart.log` and `inspect.log`. Raw diagnostic
logs and database directories are local working files, not publishable evidence.
Do not interrupt cleanup. On Windows, the driver terminates only process trees
it created. The Linux process-group branch has not been validated.

PostgreSQL remains running throughout. This is not a database crash, power-loss,
disk-full or multi-consumer study. The server intentionally pauses one local
resource; it does not simulate arbitrary websites. Offline render time is not
included in the recorded consumer-completion interval. No independent developer
reproduction or upstream acceptance is claimed.
