"""Compare two independently applicable patches using real consumer cases."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from consumer_probe import wait_for, write_json


def run(args):
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    result = []
    script = str(Path(__file__).with_name("consumer_probe.py").resolve())
    for variant, source in (
        ("baseline", args.baseline),
        ("atomic", args.atomic),
        ("filename", args.filename),
        ("combined", args.combined),
    ):
        for scenario in ("restart_flush", "same_second"):
            if args.case_filter and args.case_filter != f"{variant}_{scenario}":
                continue
            folder = root / f"{variant}_{scenario}"
            (folder / "assets").mkdir(parents=True)
            base = [
                sys.executable,
                script,
                "--source",
                str(source.resolve()),
                "--case",
                str(folder),
                "--scenario",
                scenario,
            ]
            subprocess.run(
                [
                    sys.executable,
                    str(Path(script).with_name("process_probe.py")),
                    "--source",
                    str(source.resolve()),
                    "--case",
                    str(folder),
                    "--action",
                    "init",
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                timeout=90,
            )

            def invoke(action, base=base):
                subprocess.run(
                    base + ["--action", action], check=True, timeout=60, stdout=subprocess.DEVNULL
                )

            handles = []
            processes = []

            def start(phase, flush, base=base, folder=folder, handles=handles, processes=processes):
                command = base + ["--action", "consumer", "--phase", phase]
                if flush:
                    command.append("--flush-locks")
                handle = (folder / f"{phase}.log").open("w", encoding="utf-8")
                handles.append(handle)
                process = subprocess.Popen(command, stdout=handle, stderr=handle)
                processes.append(process)
                return process

            def finished(folder=folder):
                path = folder / "progress.json"
                if not path.exists():
                    return False
                progress = json.loads(path.read_text())
                return len(progress["completed_tasks"]) >= 2

            try:
                crash = scenario.startswith("restart")
                process = start("crash" if crash else "concurrent", True)
                wait_for(lambda folder=folder: (folder / "ready").exists(), [process])
                if crash:
                    process.kill()
                    process.wait(timeout=10)
                    assert process.returncode != 0
                    invoke("inspect")
                    before = json.loads((folder / "inspection.json").read_text())
                    assert before["lock_held"]
                    (folder / "progress.json").unlink(missing_ok=True)
                    process = start("restart", scenario == "restart_flush")
                else:
                    invoke("enqueue")
                    before = json.loads((folder / "enqueue.json").read_text())
                    assert before["lock_held"] and before["pending"] == 2
                    (folder / "release").write_text("release")
                wait_for(finished, [process])
                (folder / "stop").write_text("stop")
                assert process.wait(timeout=20) == 0
                phase = "restart" if crash else "concurrent"
                after = json.loads((folder / f"{phase}.json").read_text())
                assert after["database_integrity"] == "ok"
                assert all(t["exception"] is None for t in after["completed_tasks"])
                if crash:
                    if scenario == "restart_no_flush":
                        assert after["lock_held"] and after["latest_snapshot_id"] is None
                        assert after["pending"] == (1 if variant in ("atomic", "combined") else 0)
                    elif variant in ("baseline", "filename"):
                        assert not after["lock_held"] and after["latest_snapshot_id"] is None
                        assert after["pending"] == 0
                    else:
                        assert not after["lock_held"] and after["pending"] == 0
                        assert after["latest_snapshot_id"] == after["assets"][0]["id"]
                        assert after["assets"][0]["content_matches_asset"]
                else:
                    assert after["pending"] == 0 and not after["lock_held"]
                    assert after["latest_snapshot_id"] == after["assets"][-1]["id"]
                    assert [event["asset_id"] for event in after["events"]] == [
                        row["id"] for row in after["assets"]
                    ]
                    if variant in ("filename", "combined"):
                        assert all(row["content_matches_asset"] for row in after["assets"])
                        assert after["gzip_count"] == 2
                    else:
                        assert after["gzip_count"] == 1
                        assert not after["assets"][0]["content_matches_asset"]
                        assert after["assets"][1]["content_matches_asset"]
                result.append(
                    {
                        "case": folder.name,
                        "before": before,
                        "after": after,
                        "expectations_passed": True,
                    }
                )
                write_json(root / "results.json", {"cases": result})
                print(f"PASS {folder.name}", flush=True)
            finally:
                for process in processes:
                    if process.poll() is None:
                        process.kill()
                        process.wait(timeout=10)
                for handle in handles:
                    handle.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("baseline", "atomic", "filename", "combined", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--case-filter")
    run(parser.parse_args())
