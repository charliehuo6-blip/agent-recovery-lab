# Two independent linkding fixes

Both patches apply directly to upstream commit
`27b7303baf41bb28babc610ac8eaa486e1ddfab5`. Each includes its own regression
tests. Neither has been submitted to or accepted by upstream.

| Patch | Trigger | Change |
| --- | --- | --- |
| [01: atomic HTML completion](patches/01-atomic-html-completion.patch) | Consumer dies between asset and bookmark saves | Put just those two database saves in one transaction |
| [02: asset filename identity](patches/02-asset-filename-identity.patch) | Same URL or upload name and same creation second | Include the saved asset's primary key, or a UUID for an unsaved upload, in the generated filename |

The production changes are small: patch 01 changes the HTML helper's final
database updates; patch 02 changes the shared filename helper and adds a UUID
import. The remaining diff is regression tests and three existing exact-filename
expectations. Both patch orders produce identical application code.

## Compatibility

Existing files are not renamed. Reading, streaming and deletion still use the
stored `asset.file` value; the legacy-name test covers all three operations.
Saved assets keep a stable filename on retry. Unsaved uploads retain the existing
rule that their database row is saved only after file creation succeeds. UUIDs
avoid relying on a database ID that does not yet exist. UUID collision resistance
is probabilistic; the tests do not prove mathematical uniqueness.

The filename length remains capped at 192 characters and URL/name sanitization
is unchanged. HTML, PDF and upload expectations are covered by the related
upstream tests. This patch does not reconstruct previously overwritten files,
separate existing rows that already share a filename, or clean up legacy orphan
files. No database migration is needed for newly created names.

## Reproduce

Use the pinned checkout and Python environment from [the setup guide](README.md).
Create four distinct checkouts under `experiments/local`: `linkding` (original),
`linkding-atomic`, `linkding-filename` and `linkding-combined`.
If a path already exists, choose a new path instead of overwriting it.

From the lab root in PowerShell:

```powershell
git -C experiments/local/linkding worktree add --detach ../linkding-atomic 27b7303baf41bb28babc610ac8eaa486e1ddfab5
git -C experiments/local/linkding worktree add --detach ../linkding-filename 27b7303baf41bb28babc610ac8eaa486e1ddfab5
git -C experiments/local/linkding worktree add --detach ../linkding-combined 27b7303baf41bb28babc610ac8eaa486e1ddfab5
$atomic = (Resolve-Path integrations/linkding/patches/01-atomic-html-completion.patch).Path
$filename = (Resolve-Path integrations/linkding/patches/02-asset-filename-identity.patch).Path
git -C experiments/local/linkding-atomic apply $atomic
git -C experiments/local/linkding-filename apply $filename
git -C experiments/local/linkding-combined apply $atomic $filename
experiments/local/linkding-env/Scripts/python.exe integrations/linkding/consumer_matrix.py --baseline experiments/local/linkding --atomic experiments/local/linkding-atomic --filename experiments/local/linkding-filename --combined experiments/local/linkding-combined --output experiments/local/linkding-matrix
```

Use a new output directory. This runs eight real consumer cases: four source
versions, each with a forced consumer termination and with same-second snapshot
creation from an overlapping producer. Browser work is replaced by local content.
The restart cases use linkding's existing lock-flush behavior.

| Version | Recover after kill between saves | Preserve both same-second payloads |
| --- | --- | --- |
| Original | No | No |
| Atomic only | Yes | No |
| Filename only | No | Yes |
| Both | Yes | Yes |

`PASS` means the expected outcome was observed, including the original failures.
The entire matrix completed in one run locally. This is an author run on Windows,
Python 3.13.2 and SQLite, not independent verification or a production guarantee.

From each patched checkout, run its regression module using the prepared Python:

```text
python -m pytest bookmarks/tests/test_atomic_snapshot_completion.py -q
python -m pytest bookmarks/tests/test_asset_filename_identity.py -q
```

Run only the module included by that patch, or both for the combined checkout.
For the broader combined check:

```text
python -m pytest bookmarks/tests/test_atomic_snapshot_completion.py bookmarks/tests/test_asset_filename_identity.py bookmarks/tests/test_assets_service.py bookmarks/tests/test_bookmarks_tasks.py -q
```

Create the application's `data/assets`, `data/favicons` and `data/previews`
directories if missing. Windows long-name tests may need a short writable
`TEMP` and `TMP` directory. The filename-only suite passed 92 tests; the combined
suite passed 95. After formatting the two regression files to upstream rules,
all eight regression tests passed again. Original code fails three of the five
filename tests and passes the two retry/legacy controls.

Results: [v2 evidence](../../experiments/linkding-v2).
The previous [v1 evidence](../../experiments/linkding-v1) is retained unchanged.
To audit the archived v2 observations without running Django:

```text
python scripts/audit_linkding_fixes.py experiments/linkding-v2
```

Limitations remain: one consumer with two thread workers, local fixture content,
no PostgreSQL or power-loss validation, and no multi-consumer lock-flush test.
The transaction patch remains limited to HTML completion, even though the naming
helper is shared with PDF and upload paths. No upstream comments were posted.
