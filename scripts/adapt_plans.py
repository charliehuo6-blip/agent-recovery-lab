"""Preserve strict-parser results, then allow one exact JSON code fence. No semantic repair."""

import argparse
import json
from pathlib import Path

from recovery_lab.experiment import write
from recovery_lab.parsing import parse_status
from recovery_lab.tasks import digest

parser = argparse.ArgumentParser()
parser.add_argument("source", type=Path)
parser.add_argument("output", type=Path)
args = parser.parse_args()
if args.output.exists():
    raise FileExistsError(args.output)
record = json.loads(args.source.read_text(encoding="utf-8"))
source_digest = digest(record)
for plan in record["plans"]:
    plan["strict_parsed_status"] = plan["parsed_status"]
    plan["parsed_status"], plan["parse_format"] = parse_status(plan["text"])
record["syntax_adapter"] = {
    "source_digest": source_digest,
    "rule": "accept a single JSON object or one exact json code fence; no status correction",
    "timing": "added after observing all 24 raw outputs used fences; no model regeneration",
}
write(args.output, record)
