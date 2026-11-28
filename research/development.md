# Development record

- The first model invocation pointed at the parent cache folder rather than the
  downloaded snapshot. Tokenizer loading failed before inference. A preflight now
  requires the tokenizer, configuration and weight files in the selected directory.
- The first oracle sweep began during implementation. Source text subsequently
  changed while the parser and auditor were finalized. It is a development run,
  excluded from the reported comparison. `oracle-v2` is the frozen-source replacement.
- The single successful Qwen generation pass returned 24 fenced JSON responses,
  despite an explicit instruction to omit Markdown. The strict parser recorded
  null decisions. Original messages, text and tokens remain in `qwen-plans.json`.
- A bounded syntax adapter was added after inspecting those responses. It removes
  only an exact complete JSON fence and validates the status schema. The adapted
  record retains each strict-parser result and fingerprints its source record.
  Model generation was not repeated, and incorrect business decisions were not fixed.
- Local sweeps overlap in wall-clock time. Runtime observations therefore include
  workstation contention and should not be used to claim a latency speedup.

These changes separate parser compatibility, decision correctness and execution
reliability. The final report includes the strict-parser failure and does not count
successful state recovery as evidence that the model follows the routing rule.
