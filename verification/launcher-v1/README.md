# Author launcher self-checks

These ZIP files were produced by the author's local Windows runs. They are sample
feedback bundles, not independent developer validations. Each contains exactly
`result.json` and `feedback.txt`; no raw logs, credentials or databases.

- `author-default-pip.zip`: default launcher route, fresh venv and pinned pip installation.
- `author-offline-uv.zip`: fresh venv and offline installation from a populated uv cache.

Both routes ran all three cases with real Gitea and fresh client processes.
Each observed two persisted comments and seven client processes, with the third
case remaining unresolved. Full raw evidence is in
[`experiments/launcher-default-pip`](../../experiments/launcher-default-pip) and
[`experiments/launcher-offline-uv`](../../experiments/launcher-offline-uv).
The [validation report](../../reports/local-launcher-validation.json) identifies
the tested source commit and bundle hashes.

To generate your own result, follow [LOCAL_REVIEW.md](../../LOCAL_REVIEW.md).
Please do not submit these author examples as your own execution.
