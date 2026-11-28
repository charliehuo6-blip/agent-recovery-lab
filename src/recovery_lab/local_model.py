"""Generate frozen task decisions using an already-downloaded local model, offline."""

import argparse
import hashlib
import json
import os
import time
from pathlib import Path

from .experiment import write
from .tasks import bank, digest

SYSTEM = (
    'You route support tickets. Return exactly one JSON object with key "status". '
    'The value must be "closed" if resolved AND customer_confirmed are both true; '
    'otherwise it must be "escalated". No explanation or markdown.'
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    for required in ("config.json", "tokenizer.json", "model.safetensors"):
        if not (args.model / required).is_file():
            raise ValueError(f"model directory must contain {required}; use the snapshot directory")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch
    import transformers
    from transformers import AutoModelForCausalLM, AutoTokenizer

    if not torch.cuda.is_available():
        raise RuntimeError("recorded local-model protocol requires CUDA")
    torch.manual_seed(42)
    torch.set_num_threads(4)
    tokenizer = AutoTokenizer.from_pretrained(args.model, local_files_only=True)
    model = AutoModelForCausalLM.from_pretrained(
        args.model,
        local_files_only=True,
        dtype=torch.bfloat16,
        device_map="cuda",
        attn_implementation="sdpa",
    ).eval()
    tasks = bank()
    plans = []
    torch.cuda.reset_peak_memory_stats()
    for task in tasks:
        messages = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps(task, sort_keys=True)},
        ]
        prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        encoded = tokenizer(prompt, return_tensors="pt").to("cuda")
        torch.cuda.synchronize()
        started = time.perf_counter()
        with torch.inference_mode():
            result = model.generate(
                **encoded, do_sample=False, max_new_tokens=64, pad_token_id=tokenizer.eos_token_id
            )
        torch.cuda.synchronize()
        elapsed = (time.perf_counter() - started) * 1000
        ids = result[0, encoded.input_ids.shape[1] :].tolist()
        text = tokenizer.decode(ids, skip_special_tokens=True)
        try:
            parsed = json.loads(text)
            status = parsed.get("status") if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            status = None
        plans.append(
            {
                "id": task["id"],
                "messages": messages,
                "prompt": prompt,
                "input_token_ids": encoded.input_ids[0].tolist(),
                "output_token_ids": ids,
                "text": text,
                "parsed_status": status,
                "generation_ms": elapsed,
            }
        )
        print(task["id"], repr(text), flush=True)
    hashes = {}
    for path in sorted(args.model.iterdir()):
        if path.suffix in (".safetensors", ".json") and path.name != "download_manifest.json":
            with path.open("rb") as stream:
                hashes[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    record = {
        "model": "Qwen/Qwen2.5-1.5B-Instruct",
        "model_files_sha256": hashes,
        "task_digest": digest(tasks),
        "seed": 42,
        "do_sample": False,
        "max_new_tokens": 64,
        "torch": torch.__version__,
        "transformers": transformers.__version__,
        "cuda": torch.version.cuda,
        "device": torch.cuda.get_device_name(),
        "dtype": "bfloat16",
        "attention": "sdpa",
        "peak_allocated_bytes": torch.cuda.max_memory_allocated(),
        "plans": plans,
        "scope": (
            "one frozen decision per task, reused across strategies; not adaptive model recovery"
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write(args.output, record)


if __name__ == "__main__":
    main()
