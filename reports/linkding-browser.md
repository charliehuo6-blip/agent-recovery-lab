# Real browser snapshots through linkding

This study replaces the earlier local HTML writer with linkding's real SingleFile
subprocess. A loopback page serves a version marker, separate CSS and a PNG.
Chrome captures it, linkding writes the gzip and database rows, and a separate
browser opens the saved HTML with HTTP and HTTPS access blocked.

## Results

| Production code | Normal save | Pointer recovered after consumer kill | Both same-second snapshots preserved |
| --- | --- | --- | --- |
| Original | Yes | No | No |
| Atomic completion | Yes | Yes | No |
| Asset-specific filenames | Yes | No | Yes |
| Both patches | Yes | Yes | Yes |

The full run has 12 cases: four normal saves, four forced consumer terminations,
and four same-second cases. Each case runs once. All cases match their stated
expectations, including the original source's failures. This is not a success
rate measured from production traffic.

The normal cases confirm that all four variants can generate a real browser
snapshot. The kill cases pause between the two database saves, after SingleFile
has returned. PostgreSQL rolls back the completed-asset update only with the
atomic patch. On restart with lock flushing, the consumer then processes that
pending asset and saves the bookmark pointer.

The collision cases hold the first capture while a second producer creates an
asset with a timestamp forced into the same second. Both assets point to the
same bookmark URL; the page serves revision 1 for the first capture and revision 2
for the second. The original filenames overwrite revision 1. The naming patch
preserves both. A transaction alone does not prevent that overwrite.

## Content checks

Every recorded physical gzip is decompressed and opened in a separate Chrome
session with page HTTP and HTTPS requests blocked. The checks require:

* The correct revision marker for the asset that owns the file.
* The expected body text.
* Computed CSS color `rgb(18, 52, 86)`.
* A loaded, embedded PNG with natural width 4.
* No external stylesheet links and no attempted HTTP or HTTPS resource requests.

The known collision cases deliberately retain the first asset's wrong marker.
The file itself still renders correctly, but it contains revision 2 rather than
revision 1. Structural validity alone would miss this data loss.

Raw saved HTML, SHA-256 digests, rendered observations and the fixture's HTTP
request records are archived. Retries are checked for the correct page contents,
not identical HTML bytes: SingleFile capture metadata can change between attempts.

## What changed from the previous study

The real content-type HEAD request, SingleFile execution and browser capture are
no longer replaced with fixture return values. The fixture still controls the
page contents, timestamp and pause points so the comparison is reproducible.
PostgreSQL holds application data and SQLite holds the Huey queue and lock.

The application source remains pinned at
`27b7303baf41bb28babc610ac8eaa486e1ddfab5` with the same two proposed production
patches. SingleFile is the official standalone Windows 2.0.75 executable, matching
the CLI version in linkding's Dockerfile but not its Node packaging or dependency
override. Container-specific browser extension options are disabled for this run.

## Reproduce and inspect

[Local setup and commands](../integrations/linkding/browser/README.md) include
normal-save diagnosis and automatic temporary PostgreSQL startup and shutdown.
[Evidence](../experiments/linkding-v4/consumer-results.json),
[environment](../experiments/linkding-v4/environment.json), and
[manifest](../experiments/linkding-v4/manifest.json) pin the recorded run.
Saved fixture HTML is under `experiments/linkding-v4/html`.

```text
python scripts/audit_linkding_browser.py experiments/linkding-v4
```

This command audits saved evidence; it does not run a browser or reproduce the
live experiment. Negative tests corrupt case counts, kill status, pointers,
image rendering, CSS, network observations and HTTP records to check rejection.

## Development failures and limits

Two initial full-run attempts stopped before a completed case. The first did not
retain a usable child-process traceback. A normal-save diagnostic then passed.
With separate matrix logging, the next attempt exposed a Windows PermissionError
when reading the progress file during replacement. The driver now retries that
observation on the next poll and terminates the owned consumer process tree on
Windows when cleanup is needed. The first attempt's cause was not independently
established. These attempts are excluded from the final run and were retained
locally. They are not reported as application defects.

Recorded on Windows with Chrome, Python 3.13.2, Django 6.0.7, Huey 2.5.5,
psycopg 3.3.2 and PostgreSQL 17.12. No Linux, Docker or independent-user run.
The experiment does not serve the linkding web UI, run Supervisor, kill a browser
mid-capture, crash PostgreSQL, or test power loss. One consumer uses two threads;
this is not distributed coordination. A small local page does not establish
capture fidelity for arbitrary websites. The two upstream PRs remain proposals.
