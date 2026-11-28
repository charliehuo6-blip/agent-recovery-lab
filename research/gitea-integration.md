# Application integration: Gitea issue comments

## Why this action

An issue-comment POST creates a visible, persistent application object. Sending the
same body twice creates two comments. A local Gitea installation supplies real HTTP
routing, authentication, application logic and SQLite persistence without modifying
the upstream application or using a hosted service. The experiment exercises that
application, rather than replacing its API with a fake HTTP server.

The adapter is intentionally loopback-only. It is a local integration prototype,
not a client for production Gitea installations. All repositories, accounts and issues
in the recorded study are disposable synthetic fixtures. No messages are sent to
external users. The model-facing plan is fixed; this follow-up measures execution,
not language-model reasoning or autonomous replanning.

## Different contracts from the original service

The original SQLite tool service atomically records an operation receipt with its
mutation. Gitea's comment endpoint does not provide that receipt mechanism. Calling
the new strategy `verified` would obscure this difference, so it is called `reconcile`.

The adapter appends `<!-- recovery-lab:OPERATION -->` to the comment body. On recovery
it checks all comments on that issue for one matching marker, the exact expected
body and the authenticated author's login. Conflicting bodies, authors or duplicate
markers fail closed. The client journal binds the target identity, issue endpoint,
operation and payload hash. Reusing a journal for another request is rejected.

| Strategy | Durable pending/done journal | Remote marker lookup | Shared local OS lock |
|---|---|---|---|
| retry | No | No | No |
| checkpoint | Yes | No | No |
| reconcile | Yes | Yes | No |
| locked_reconcile | Yes | Yes | Yes |

Lookup and POST are separate HTTP operations. Two processes can both observe no marker
and then both write. The locked strategy holds an OS file lock across journal inspection,
lookup, POST and completion persistence. On Windows this uses `msvcrt.locking`; process
exit releases the lock even when `os._exit` bypasses cleanup. The Unix `flock` branch
is included but has not been exercised in the published Windows run.

All cooperating workers for one logical operation must use the same local lock path,
stable target identity and payload. Distinct lock directories provide no coordination.
Markers must remain readable and unchanged. A completed local journal is trusted;
remote comment deletion after completion is not repaired. There is no guarantee across
machines, power loss, external writers, altered markers or database rollback.

## API contract checked against the application

The pinned version is Gitea **1.26.4**, downloaded from the official distribution
and matched against its official HTTPS SHA256 file. The binary is not redistributed.
This is checksum verification, not independent signature verification.

The issue-specific endpoint `GET /repos/{owner}/{repo}/issues/{index}/comments`
returns all comments. It has `since` and `before` filters, but no page/limit contract
in this version. In contrast, the repository-wide comments endpoint supports paging.
An initial preflight incorrectly assumed paging for the issue endpoint and repeatedly
received the same comment. The adapter was corrected before the formal run, with a
regression test requiring a single unfiltered request. The corresponding upstream
[implementation](https://github.com/go-gitea/gitea/blob/v1.26.4/routers/api/v1/repo/issue_comment.go)
and the live instance's Swagger schema were checked. No upstream bug is claimed.

Other preflight work isolated Gitea's default SSH path and verified startup outside
the restricted local-network execution environment. These are development checks,
not extra successful formal episodes. A complete one-repeat preflight preceded the
three-repeat recorded study. Source fingerprints freeze the tested implementation
at the start of that study; this is not an externally timestamped preregistration.

## Reproduce on a local Windows computer

Requirements: Python 3.11+, Git on PATH, and the pinned Gitea Windows x64 binary.
No Docker, GPU, model download, API subscription or third-party Python package is
required. Obtain the binary and its SHA256 file from the
[official version directory](https://dl.gitea.com/gitea/1.26.4/), then verify the
binary against [the published provenance](../experiments/gitea-v1/download.json).

From this repository in PowerShell, using paths of your choice outside the checkout:

```powershell
$env:PYTHONPATH = "$PWD/src"
python scripts/run_gitea.py --binary C:/lab/gitea.exe --work C:/lab/gitea-run --output experiments/local/gitea-reproduction --repeats 3
python scripts/audit_gitea.py experiments/local/gitea-reproduction
```

The work and output directories must not already exist. The harness creates a fresh
application database, local account and private repository; binds only to 127.0.0.1;
disables registration, SSH, email, Actions and scheduled jobs; and stops the application
after the run. It does not install a Windows service. Configuration, passwords,
client journals and server/worker logs remain in the private work directory. Do not
publish that directory. Publication uses projected records with repository-relative
API paths, application IDs, comment text and process events, without credentials,
hostnames or local absolute filesystem paths.

For an existing disposable local instance, `python -m recovery_lab.gitea --help`
describes the worker. Its private JSON configuration requires `url`, `username`,
`password`, `endpoint`, `strategy`, `operation`, `text`, `target_identity` and, for
`locked_reconcile`, `lock`. The journal parent must exist. This interface deliberately
does not accept a remote hostname. Never place credentials in a tracked file.

## Audit without running Gitea

```sh
python scripts/audit_gitea.py experiments/gitea-v1 --check
python scripts/report_gitea.py --check
python -m unittest discover -s tests -v
```

The first two commands use only the Python standard library and published files;
they do not make network requests. Project tests include tampering with the SQLite
export, restart snapshot, HTTP IDs, checkpoint IDs, experiment coverage and race
lookup records, with the checksum layer removed so semantic checks must catch edits.

## Interpretation

The main result is a concrete integration boundary: client-side reconciliation fixes
the observed serial ambiguous-commit failures, but is insufficient under concurrent
retry. A shared local lock addresses the tested same-host race. It cannot turn an
ordinary comment API into a distributed transactional idempotency service.

The HTTP proxy drops only one response after Gitea returns 201. This demonstrates a
specific ambiguous-success case, not arbitrary packet loss, a stalled server that
commits later, or network-partition behavior. Worker crashes occur at selected code
boundaries. Service restart validates process-restart persistence, not power-loss safety.
Mechanical repetitions are not independent production incidents. Timing is not a
benchmark, and no external adoption or upstream maintainer endorsement is claimed.
