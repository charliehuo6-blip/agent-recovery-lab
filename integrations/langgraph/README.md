# Local LangGraph and Gitea recovery experiment

This integration reproduces the known asynchronous ToolNode sibling-lifetime issue
and evaluates an application-level containment/reconciliation layer. Read the
[contract and limits](../../research/tool-boundaries.md) before reusing the adapter.

For a smaller live run, use the [three focused recovery controls](REVIEW.md).
Each can run separately; they distinguish pending remote writes, cancellation
before dispatch and an ambiguous claim-before-send crash.

## Reproduce

Use Python 3.13.2 for the recorded environment. From the repository root, create a
virtual environment, activate it, and install the pinned dependencies:

```sh
python -m pip install -r integrations/langgraph/requirements.txt
python -m pip install --no-deps .
```

The requirements file records the complete installed environment, including test
dependencies; it does not establish compatibility on other Python/OS versions.
For development, use `PYTHONPATH=src` (PowerShell: `$env:PYTHONPATH = "src"`).
The optional `.[langgraph]` install selects only the integration's direct dependencies.
No base model, GPU, API key, hosted account or paid service is needed.

Download the unmodified Gitea 1.26.4 binary for your platform from its
[official release directory](https://dl.gitea.com/gitea/1.26.4/).
The published run used the Windows amd64 binary; compare its SHA-256 with
`experiments/tool-boundaries-v1/protocol.json`. Gitea itself requires Git.

```sh
python integrations/langgraph/run.py --binary /path/to/gitea --work /path/to/new-private-work --output /path/to/new-evidence --repeats 3
python scripts/audit_tool_boundaries.py /path/to/new-evidence
```

Both output directories must be new. Work contains disposable credentials, databases
and private logs; do not publish it. The evidence directory contains explicit
technical records without credentials or local absolute paths. The application
binds IPv4 loopback, disables mail, Actions, registration and SSH, and is terminated
after the experiment. Allow local loopback sockets in the execution environment.

The experiment launches 39 cases: 3 strategies × 4 boundaries × 3 repetitions,
plus 3 intent-only crash controls. It does not run remote CI or contact a model service.
Installations/downloads require network access; experiment traffic is loopback only.

## Verify existing records

The standard-library auditor needs no application server or integration dependencies:

```sh
python scripts/audit_tool_boundaries.py experiments/tool-boundaries-v1
python scripts/report_tool_boundaries.py --check
```

Run the actual ToolNode contract tests with the pinned environment:

```sh
python -m pytest integrations/langgraph/test_settlement.py -q -o asyncio_default_fixture_loop_scope=function
python -m unittest discover -s tests -v
```

`test_sibling_after_error[False]` verifies the original uncontained behavior, so it
passes only when the recorded symptom is observed. The paired `True` test verifies
the application improvement. They are distinct from a failing upstream regression
test. The ordinary unit suite also checks journal conflicts, claim races, reopen,
ambiguous absence and deliberate corruption of the published evidence.

## Use the containment layer

```python
from langgraph.prebuilt import ToolNode
from recovery_lab.settled_tools import SettledTools

supervisor = SettledTools()
node = ToolNode(my_async_tools, handle_tool_errors=False,
                awrap_tool_call=supervisor.wrap)

async def tool_step(state, config):
    return await supervisor.invoke(node, state, config)

# Register tool_step as the tool node in your StateGraph.
```

The hook and supervisor must be paired. This layer alone does not make effects safe
to retry. See `worker.py` for the Gitea-specific `GuardedComment` integration, which
persists intent before dispatch and refuses unknown outcomes. Existing package core
version 0.1.0 is retained because its historical source fingerprints are frozen;
the `tool-boundaries-v1` Git tag identifies this integration study. Clone that tag
for reproduction instead of installing the original v0.1.0 wheel.
