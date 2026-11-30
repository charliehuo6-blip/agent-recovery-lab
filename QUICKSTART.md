# Run the local reproduction

This route runs real LangGraph ToolNode calls on your CPU, compares repeated
cancellation with application containment, and checks the archived Gitea results.
No GPU, model download, API key, Docker or Gitea installation is needed.
Dependency installation needs internet access unless packages are already cached;
the reproduction itself runs locally with tracing disabled.

Allow a few minutes for setup on a typical connection. Package downloads can take
longer. The [validation record](reports/quickstart-validation.json) records the
measured execution time and tested environment; it is not a cross-platform timing
guarantee. Python 3.13 is recommended because that is the locally verified version.
On the recorded Windows machine, execution took 77 seconds on the first run and
13 seconds on the second, excluding installation. Installation was verified in a
fresh virtual environment using uv and cached packages offline; uncached download
time was not measured.
The project requires Python 3.11 or newer. Other Python/OS combinations have not
been verified by this quickstart record.

## 1. Get the code and prepare an isolated environment

You need Git and Python already installed. Use a terminal in a writable directory.
If you already have the repository, start inside its root and skip cloning.

```sh
git clone https://github.com/charliehuo6-blip/agent-recovery-lab.git
cd agent-recovery-lab
```

Windows PowerShell (no activation or execution-policy change needed):

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r integrations/langgraph/requirements.txt -e .
.venv\Scripts\python.exe scripts/quickstart.py
```

macOS / Linux (equivalent commands, not locally validated here):

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r integrations/langgraph/requirements.txt -e .
.venv/bin/python scripts/quickstart.py
```

Use the same virtual-environment Python for installation and execution. Stop if
installation fails. If you use uv, the equivalent installation is
`uv pip install --python .venv -r integrations/langgraph/requirements.txt -e .`.
An existing uv cache also supports `--offline`; a first installation requires
downloads. All dependencies are free; no hosted execution is part of this flow.

## 2. Recognize a successful reproduction

The command should print:

```text
upstream: single=PASS; double=EXPECTED CLEANUP FAILURE
naive_drain: single=PASS; double=EXPECTED CLEANUP FAILURE
contained: single=PASS; double=PASS
ToolNode integration controls: 7 passed
Archived Gitea evidence: 39 cases verified (not rerun)
VERIFIED: expected failures reproduced; containment and controls passed.
```

The overall command exits **0** only when all observations match. The baseline
failures must be the precise cleanup assertion; an import error, timeout, skip or
unrelated assertion cannot count as a successful reproduction. Unexpected results
exit nonzero and do not produce a verified report.

A portable result is written to `experiments/local/quickstart.json` (ignored by
Git). It records versions, case outcomes, elapsed execution time and normalized
source hashes, without local paths or captured tracebacks. An existing result is
never overwritten. For another run use a new output filename:

```powershell
.venv\Scripts\python.exe scripts/quickstart.py --output experiments/local/quickstart-2.json
```

On macOS/Linux substitute `.venv/bin/python` for the interpreter above.

## 3. Understand what you just checked

| Check | Observation | Meaning |
| --- | --- | --- |
| Single cancellation | Cleanup finishes in all three modes | Control for ordinary cancellation |
| Double cancellation | Upstream and the illustrative naive wrapper interrupt cleanup | Reproduces the proposed cleanup contract failure |
| Application containment | Cleanup finishes despite the second cancellation | Existing local protection works for this cooperative tool |
| Seven integration cases | All pass, including sibling failure, parallel/handled results, interrupt/resume, repeated cancellation, cleanup failure and concurrent scopes | Preserves the tested application behavior |
| Archived real-service evidence | 39 cases and report consistency checked | Audits saved evidence; does not execute new Gitea writes |

The sibling-error test actually executes both variants: unmodified ToolNode allows
a gated local write after the graph error; containment settles the sibling before
the error and prevents that undispatched write. This is a local event-controlled
effect. The separate archived Gitea study covers actual HTTP writes and restarts.

Repeated-cancellation behavior is a **proposed contract**, not an upstream-approved
guarantee. The naive wrapper is not another contributor's patch. Local cleanup
cannot undo a remote write, and protected cleanup can wait forever if the tool
never cooperates. Read the [standalone regression](reproducers/README.md) and
[real-service limits](research/tool-boundaries.md) before drawing broader conclusions.

## Failure diagnosis

| Symptom / diagnostic | What to do |
| --- | --- |
| `py` / `python3.13` not found | Install Python 3.13, or use the explicit path to an existing compatible interpreter. Windows `py --list` shows installed versions. |
| `No module named pip` / venv creation fails | Install your Python distribution's pip/venv component, then create the environment again. |
| Dependency download, TLS or resolver error | Check connectivity, certificate/proxy configuration and Python version. Retry in a fresh environment; do not disable TLS verification or silently unpin dependencies. |
| `DEPENDENCY` / `VERSION` | Run the installation command with the same environment's Python. Avoid a global environment containing other projects' dependencies. |
| `OUTPUT_EXISTS` | Choose a new `--output` filename. Your previous result remains intact. |
| `TIMEOUT` | A stage exceeded 60 seconds. Check CPU load and whether local security restrictions block Python's event loop. Rerun the diagnostic command below in a normal local terminal. |
| `PROCESS` / `RESULT` | Run the comparison command below to see the actual pytest traceback. Check exact versions; an unexpected pass can also indicate changed behavior, not a broken installation. |
| `INTEGRATION` | Run the seven integration tests directly using the command below. Do not treat a skipped test as a pass. |
| `EVIDENCE` | Run the audit below. Check for an incomplete checkout or modified evidence; preserve the failure rather than regenerating results to hide it. |
| `IO_OR_FORMAT` | Check output-directory permissions, available disk space and that the checkout/result files are intact. |

Direct diagnostics from the repository root (Windows PowerShell):

```powershell
$env:LANGSMITH_TRACING = 'false'
$env:LANGCHAIN_TRACING_V2 = 'false'
New-Item -ItemType Directory -Force experiments/local | Out-Null
.venv\Scripts\python.exe reproducers/compare_cancellation.py --mode upstream --output experiments/local/diagnostic-upstream.json
.venv\Scripts\python.exe -m pytest integrations/langgraph/test_settlement.py -q -o asyncio_default_fixture_loop_scope=function
.venv\Scripts\python.exe scripts/audit_tool_boundaries.py experiments/tool-boundaries-v1
.venv\Scripts\python.exe scripts/report_tool_boundaries.py --check
```

The upstream diagnostic intentionally exits **1** with one pass and one cleanup
assertion failure on the pinned baseline. Use a new output filename if it exists;
create `experiments/local` first if the quickstart did not reach report writing.
Direct pytest diagnostics may contain your machine's paths: review them before
sharing. For a useful report, include the portable quickstart JSON if available,
Python/OS versions, the command that failed and the specific error.

## Go deeper

- [Huey consumer crash recovery](integrations/huey/README.md): a separate small
  local setup that runs real queue consumers, kills them at precise boundaries,
  and compares native restart, replay and transactional recovery. It needs only
  Huey plus this package; no server or model. A one-repeat run has 17 cases.

- [Standalone test and proposed upstream contract](reproducers/README.md).
- [Complete real Gitea experiment preparation and execution](integrations/langgraph/README.md).
  This is a separate, longer local run with a server binary and real HTTP writes.
- [Recorded real-service results and limitations](reports/tool-boundaries.md).

This quickstart does not submit feedback, trigger hosted CI or contact an issue tracker.
