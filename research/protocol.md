# v0.1 protocol

## Question and scope

When a tool has committed a mutation but the caller lacks an acknowledgement,
does recovery repeat the side effect? When a read is stale, does recovery overwrite
a concurrent change? This experiment studies execution of a frozen one-step plan,
not an LLM learning how to recover or a long-horizon autonomous agent.

## Paired design

- 24 explicit synthetic support tasks: six topics crossed with four Boolean input
  combinations. Close only when both resolution and customer confirmation are true.
- Three executors: retry from scratch; durable client checkpoint; durable client
  checkpoint plus transactional server receipt and optimistic version check.
- Six conditions: clean control, timeout before commit, timeout after commit,
  process crash after commit, process crash after client checkpoint, stale read.
- One injected fault per episode, at a named deterministic boundary; at most three
  attempts. Each attempt runs in a fresh Python subprocess. Crash exits bypass
  Python cleanup with `os._exit(86)`. Timeouts are injected outcomes, not real network
  delays. SQLite provides the local tool service. No external systems are modified.
- 432 episodes per run. Run once with rule-based oracle plans to isolate execution,
  then with 24 locally generated Qwen decisions frozen across all paired conditions.
  Model generation is greedy, seed 42, maximum 64 output tokens, no training.

The verified executor is a bundle of mechanisms. Contrasts do not isolate a single
algorithm. A checkpoint helps after it records completion but cannot atomically
commit together with a remote tool. The service must cooperate to deduplicate writes.
One idempotency key identifies one logical operation and must survive worker restarts.

## Measurements

Primary success requires all four: worker acknowledges completion, semantically
correct ticket status, exactly one audit side effect, and preservation of the
concurrent owner update. Process success alone is insufficient. A wrong model plan
is a semantic failure even if execution is exactly once.

Secondary: duplicate side effects, lost updates, tool-call count, restart count and
wall time. Wall time includes Python startup and excludes frozen-plan generation.
Record generation latency and peak allocated CUDA memory separately. Strategy
order rotates by task. Timing is a workstation observation, not a deployment SLA.

## Evidence and exclusions

Publish input tasks, model messages and token IDs, raw tool event traces, final
database snapshots, child exit codes, source fingerprints and reconstructed grades.
SQLite files and model weights remain local. Paths in records use repository-relative
locations. Only synthetic records are used. An independent event-folding auditor
reconstructs final state and side-effect counts without calling the runner's grader.

No claim of a novel recovery algorithm, production readiness, distributed exactly-once
delivery, power-loss durability, general LLM competence or user adoption is intended.
These fixtures deliberately expose known failure modes. Repeated task content does
not make each fault outcome statistically independent; report counts, not significance.
Untested: real network partitions, multi-resource transactions, malicious tools,
receipt expiry, concurrent conflicting writers under load, and adaptive model replanning.
