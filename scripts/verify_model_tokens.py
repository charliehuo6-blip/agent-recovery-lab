"""Optional offline tokenizer/model-file verification; no generation or network."""

import argparse
import hashlib
import json
import os
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--model", type=Path, required=True)
parser.add_argument("--record", type=Path, default=Path("experiments/qwen-plans.json"))
parser.add_argument("--output", type=Path)
args = parser.parse_args()
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
from transformers import AutoTokenizer  # noqa: E402

record = json.loads(args.record.read_text(encoding="utf-8"))
for name, expected in record["model_files_sha256"].items():
    with (args.model / name).open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == expected, name
tokenizer = AutoTokenizer.from_pretrained(args.model, local_files_only=True)
for plan in record["plans"]:
    prompt = tokenizer.apply_chat_template(
        plan["messages"], tokenize=False, add_generation_prompt=True
    )
    assert prompt == plan["prompt"]
    assert tokenizer(prompt)["input_ids"] == plan["input_token_ids"]
    assert tokenizer.decode(plan["output_token_ids"], skip_special_tokens=True) == plan["text"]
result = {
    "plans_checked": len(record["plans"]),
    "files_hashed": len(record["model_files_sha256"]),
    "input_tokens_match": True,
    "output_tokens_match": True,
    "scope": "tokenization and file identity; not independent proof of model generation",
}
text = json.dumps(result, indent=2) + "\n"
if args.output:
    args.output.write_text(text, encoding="utf-8")
print(text)
