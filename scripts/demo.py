"""A CPU-only demonstration of lost acknowledgements using real worker processes."""

import json

from recovery_lab.experiment import run_case
from recovery_lab.tasks import bank, expected

task = bank()[0]
for strategy in ("retry", "checkpoint", "verified"):
    result = run_case(task, expected(task), strategy, "crash_after_commit")
    print(
        json.dumps(
            {
                "strategy": strategy,
                "worker_exit_codes": [a["exit_code"] for a in result["attempts"]],
                "side_effects": len(result["evidence"]["audit"]),
                "success": result["grade"]["success"],
                "events": [e["kind"] for e in result["evidence"]["trace"]],
            },
            indent=2,
        )
    )
