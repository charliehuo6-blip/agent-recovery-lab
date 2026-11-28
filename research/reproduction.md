# Reproduction

Run commands from the repository root with Python 3.11+ and `PYTHONPATH=src`.
PowerShell: `$env:PYTHONPATH = "src"`. POSIX shells: `export PYTHONPATH=src`.
The CPU workflow uses only the standard library. Editable installation is optional:
`python -m pip install -e .` installs a package build backend if it is not already present.

## No-download CPU reproduction

```sh
python -m unittest discover -s tests -v
python scripts/demo.py
python -m recovery_lab.audit experiments/oracle-v2
python -m recovery_lab.audit experiments/qwen-v1
python scripts/render_report.py --check
python -m recovery_lab.experiment --output experiments/local/oracle
python -m recovery_lab.experiment --plans experiments/qwen-adapted-plans.json --output experiments/local/qwen
```

Output folders must not exist. Each full run creates 432 isolated episodes and starts
multiple worker processes for failure cases. Allow several minutes on Windows.
Reusing the published Qwen plans requires no GPU and does not perform new inference.

## Optional new local model generation

The recorded run used the already-downloaded Qwen2.5-1.5B-Instruct snapshot
`989aa7980e4cf806f80c7fef2b1adb7bc71aa306`, an existing Torch/Transformers environment
and an RTX 3060 Laptop. Exact package versions, model-file hashes, dtype, attention
backend, prompts and tokens are in `experiments/qwen-plans.json`.

```sh
python -m recovery_lab.local_model --model /path/to/model/snapshot --output experiments/local/new-plans.json
python scripts/adapt_plans.py experiments/local/new-plans.json experiments/local/adapted-plans.json
python -m recovery_lab.experiment --plans experiments/local/adapted-plans.json --output experiments/local/new-qwen
```

The snapshot folder must contain `config.json`, `tokenizer.json` and
`model.safetensors`. The generator sets offline mode and `local_files_only=True`;
it does not fetch weights or contact a paid endpoint. Hardware/backend differences
can change model output despite greedy decoding. Check hashes and do not assume
bitwise-identical generation across machines.

The original strict parser rejected all fenced outputs. The separate adapter accepts
only one JSON object or a single exact JSON code fence. It does not extract commands
from surrounding prose or change a selected status. The strict record and adapter
provenance remain published. This compatibility rule was added after inspecting
outputs, not pre-registered. Invalid adapted plans stop a new executor run rather
than being silently repaired or excluded.

## Record format

Each `episodes.jsonl` row contains the task, frozen target, strategy, injected fault,
operation ID, child exit codes and times, event trace, final database rows and grade.
`protocol.json` records the Cartesian design and hashes of source text using the
canonical JSON digest function (UTF-8, normalized newlines). `completion.json`
fingerprints all episode records; `summary.json` contains cell aggregates.

The published auditor checks current source text against recorded fingerprints.
If source has changed, audit with the matching release rather than replacing the
historical fingerprint. Hashes establish consistency, not authenticity.

No Docker, hosted model, cloud GPU or external database is required. The optional
manual workflow checks CPU portability when explicitly dispatched; its presence
does not imply it has run.

The optional `scripts/verify_model_tokens.py --model /path/to/model/snapshot`
checks model-file hashes and reconstructs prompt/output text from the recorded token
IDs. The completed local check is in `reports/token-audit.json`. This verifies record
consistency, not independently witnessed generation.
