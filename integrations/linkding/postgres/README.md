# PostgreSQL consumer recovery

This extends the SQLite study with a real PostgreSQL application database.
The Huey queue and lock store remain SQLite, as configured by this fixture.
A real Huey consumer runs two thread workers. The driver forcibly terminates
the whole consumer process between the asset save and the bookmark save,
then starts a new process. PostgreSQL itself stays running.

The source is pinned to linkding `27b7303baf41bb28babc610ac8eaa486e1ddfab5`.
The two production patches are the frozen files in `../patches`.
SingleFile and content-type requests use local fixtures. No API key, GPU,
cloud service, web server, or browser is needed.

## Prepare

Use the Python 3.13 environment and pinned linkding dependencies from
[the existing setup guide](../README.md#prepare-the-pinned-source).
Install the PostgreSQL driver in that same environment:

```text
python -m pip install "psycopg[binary]==3.3.2"
```

Prepare the four checkouts using [the patch review instructions](../PATCH_REVIEW.md#reproduce).
Their names below are `linkding`, `linkding-atomic`, `linkding-filename`,
and `linkding-combined`, all under `experiments/local`.
The test-only isolation changes discussed in upstream PR #1489 are not needed
for this experiment, which does not run Django TestCase classes.

For the simplest local route, extract the PostgreSQL 17.12 Windows binary archive
linked from the [official Windows downloads](https://www.postgresql.org/download/windows/).
Pass its `pgsql/bin` directory to the launcher below. It creates a new local cluster,
chooses a loopback port, generates a temporary password and stops the server in
cleanup. It does not install a service. Keep the local database folder out of Git.

```powershell
python integrations/linkding/postgres/local_run.py --postgres-bin path/to/pgsql/bin --baseline experiments/local/linkding --atomic experiments/local/linkding-atomic --filename experiments/local/linkding-filename --combined experiments/local/linkding-combined --output experiments/local/postgres-local
```

This writes case results to `experiments/local/postgres-local/cases/results.json`.
After a complete run, independently check those observations with:

```text
python scripts/audit_linkding_postgres.py experiments/local/postgres-local/cases
```

The output directory must be new. The launcher supports the same `--case-filter`
as the matrix. If it fails, inspect `init.log`, `startup.log` and `shutdown.log`.
Do not force-close the launcher while it is cleaning up the server.

Alternatively, start a disposable local PostgreSQL server yourself.
The same server must stay running through the matrix.
Set these environment variables in PowerShell to its connection settings:

```powershell
$env:PGHOST = '127.0.0.1'
$env:PGPORT = '5432'
$env:PGUSER = 'review'
$env:PGPASSWORD = '<local temporary password>'
```

The role needs permission to create and drop databases. Use a disposable server,
not an application database. The driver accepts only a loopback host, creates
randomly named databases, and drops each database it created after its case.
It does not initialize, stop, or remove your PostgreSQL server.

## Run against an already started server

From the lab root, use the prepared environment's Python:

```powershell
python integrations/linkding/postgres/matrix.py --baseline experiments/local/linkding --atomic experiments/local/linkding-atomic --filename experiments/local/linkding-filename --combined experiments/local/linkding-combined --output experiments/local/postgres-consumer
```

The output directory must be new. A successful complete run prints 16 `PASS`
lines and writes `results.json`. `PASS` means the observed result matched the
stated expectation, including failures that the original source still has.
Use `--case-filter atomic_restart_flush` to diagnose just one case in a new
output directory; a partial run cannot pass the full evidence auditor.

| Source | Recovery with lock flush | Both same-second payloads survive |
| --- | --- | --- |
| Original | No | No |
| Atomic patch | Yes | No |
| Filename patch | No | Yes |
| Both patches | Yes | Yes |

Each source also runs two controls. Without startup lock flushing, the old lock
blocks recovery even when the transaction patch leaves the asset pending.
With distinct creation seconds and no crash, both snapshots survive on all four
versions. Each case runs once; these are deterministic boundary fixtures, not
production failure rates or repeated statistical trials.

After a killed transaction, an independent process checks that the asset is
pending and the bookmark pointer is unchanged. The physical snapshot file can
already exist at this point: database rollback does not roll back file writes.
Recovery must reconcile this by completing the pending work. Gzip payloads,
filenames and SHA-256 digests are recorded alongside the database rows.

## Check recorded results

```text
python scripts/audit_linkding_postgres.py experiments/linkding-v3
```

This offline command needs only Python's standard library. It checks all 16 cases,
eight forced terminations, transaction boundaries, pending states, locks, pointers,
task errors and file contents. It does not rerun the application. The archived
manifest pins source scripts, patch inputs and evidence using normalized SHA-256.

## Diagnose a failed run

Connection refused: check the server is running and `PGHOST` / `PGPORT` match.
Authentication or CREATE DATABASE failure: check the disposable role and password.
Missing psycopg: install the pinned driver in the Python environment used to run.
Timeout or early consumer exit: inspect the case's `crash.log`, `restart.log`,
or `concurrent.log`. Keep the partial output and rerun in a fresh directory.
If the parent process is forcibly killed, its final cleanup may not execute;
stop the disposable server and remove its temporary cluster after inspection.

Raw local logs can contain checkout paths. They are not part of the public bundle.
Never include passwords or live database directories when sharing results.

## Limits

Windows only. One consumer with two thread workers and one overlapping producer.
No Linux, multi-consumer, power-loss, server-crash, browser, or independent-user
validation. `database_read_check` is a successful query, not a physical database
integrity scan. These results do not establish distributed exactly-once execution.
Both production changes remain proposals, not accepted upstream fixes.
