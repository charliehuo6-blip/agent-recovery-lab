# Recorded results

Generated from raw records by `scripts/render_report.py`.

## Model decisions and syntax

- Strict JSON parser accepted **0/24** original responses.
- Bounded compatibility parser rejected **0/24** responses.
- Adapted decisions were semantically correct on **18/24** tasks.
- The compatibility rule was added after observing the outputs. No model regeneration
  or semantic correction was performed. These are separate parser conditions.
- Hardware: NVIDIA GeForce RTX 3060 Laptop GPU; peak allocated CUDA memory: 2.894 GiB.
- Torch 2.11.0+cu128, Transformers 5.24.1, CUDA 12.8.
- Frozen greedy decisions are reused for execution comparisons. This is not adaptive
  model recovery, a training experiment or an estimate of general routing competence.

## Oracle control

Success requires correct state, exactly one side effect,
preserved concurrent update and worker acknowledgement.

| Condition | Retry | Checkpoint | Verified |
|---|---:|---:|---:|
| none | 24/24 | 24/24 | 24/24 |
| timeout_before_commit | 24/24 | 24/24 | 24/24 |
| timeout_after_commit | 0/24 | 0/24 | 24/24 |
| crash_after_commit | 0/24 | 0/24 | 24/24 |
| crash_after_checkpoint | 0/24 | 24/24 | 24/24 |
| stale_read | 0/24 | 0/24 | 24/24 |

| Executor | Overall success | Extra side effects | Lost owner updates |
|---|---:|---:|---:|
| retry | 48/144 | 72 | 24 |
| checkpoint | 72/144 | 48 | 24 |
| verified | 144/144 | 0 | 0 |

| Condition | Retry calls | Checkpoint calls | Verified calls |
|---|---:|---:|---:|
| none | 2.0 | 2.0 | 3.0 |
| timeout_before_commit | 4.0 | 3.0 | 5.0 |
| timeout_after_commit | 4.0 | 3.0 | 4.0 |
| crash_after_commit | 4.0 | 3.0 | 4.0 |
| crash_after_checkpoint | 4.0 | 2.0 | 3.0 |
| stale_read | 2.0 | 2.0 | 6.0 |

Raw records: [oracle-v2](../experiments/oracle-v2/episodes.jsonl). Wall times are recorded but not interpreted as isolated performance measurements.

## Frozen Qwen decisions with syntax adapter

Success requires correct state, exactly one side effect,
preserved concurrent update and worker acknowledgement.

| Condition | Retry | Checkpoint | Verified |
|---|---:|---:|---:|
| none | 18/24 | 18/24 | 18/24 |
| timeout_before_commit | 18/24 | 18/24 | 18/24 |
| timeout_after_commit | 0/24 | 0/24 | 18/24 |
| crash_after_commit | 0/24 | 0/24 | 18/24 |
| crash_after_checkpoint | 0/24 | 18/24 | 18/24 |
| stale_read | 0/24 | 0/24 | 18/24 |

| Executor | Overall success | Extra side effects | Lost owner updates |
|---|---:|---:|---:|
| retry | 36/144 | 72 | 24 |
| checkpoint | 54/144 | 48 | 24 |
| verified | 108/144 | 0 | 0 |

| Condition | Retry calls | Checkpoint calls | Verified calls |
|---|---:|---:|---:|
| none | 2.0 | 2.0 | 3.0 |
| timeout_before_commit | 4.0 | 3.0 | 5.0 |
| timeout_after_commit | 4.0 | 3.0 | 4.0 |
| crash_after_commit | 4.0 | 3.0 | 4.0 |
| crash_after_checkpoint | 4.0 | 2.0 | 3.0 |
| stale_read | 2.0 | 2.0 | 6.0 |

Raw records: [qwen-v1](../experiments/qwen-v1/episodes.jsonl). Wall times are recorded but not interpreted as isolated performance measurements.

## What changed, and what did not

A pending client checkpoint cannot distinguish an uncommitted operation from a committed
operation whose reply was lost. The verified executor reconciles a transactional server
receipt, while version checks prevent stale full-record updates. Completion checkpoints
alone help only when they were durably written before the crash.

Recovery does not fix a wrong decision: a reliably executed incorrect closure remains
a failure. The model's raw format failure is also real; the adapted experiment must not
be presented as the original strict pipeline succeeding.

The fixtures intentionally target these mechanisms. Repeated tasks share the same failure
topology, so these counts are not independent evidence of production reliability. No
statistical significance or universal exactly-once claim follows from this result.

See [protocol](../research/protocol.md), [design](../research/design.md) and
[reproduction](../research/reproduction.md) for assumptions and limits.
