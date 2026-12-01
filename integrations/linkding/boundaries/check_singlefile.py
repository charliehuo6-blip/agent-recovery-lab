"""Exercise subprocess exit handling without a database or browser download."""

import argparse
import importlib.util
import json
import shlex
import sys
import tempfile
from pathlib import Path

from django.conf import settings


def run(args):
    settings.configure(
        LD_SINGLEFILE_PATH=sys.executable,
        LD_SINGLEFILE_UBLOCK_OPTIONS="",
        LD_SINGLEFILE_OPTIONS="",
        LD_SINGLEFILE_TIMEOUT_SEC=5,
    )
    spec = importlib.util.spec_from_file_location(
        "snapshot_service", args.source / "bookmarks/services/singlefile.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rows = []
    with tempfile.TemporaryDirectory() as temporary:
        for name, existing, writes, code in (
            ("success", False, True, 0),
            ("missing_output", False, False, 0),
            ("failed_no_output", False, False, 9),
            ("failed_stale_output", True, False, 9),
            ("zero_exit_stale_output", True, False, 0),
            ("failed_new_output", False, True, 9),
        ):
            output = Path(temporary) / (name + ".html")
            if existing:
                output.write_text("previous capture")
            program = "import sys; from pathlib import Path; "
            if writes:
                program += "Path(sys.argv[-1]).write_text('current capture'); "
            program += f"sys.exit({code})"
            settings.LD_SINGLEFILE_OPTIONS = shlex.join(["-c", program])
            accepted = True
            try:
                module.create_snapshot("http://localhost/unused", str(output))
            except module.SingleFileError:
                accepted = False
            expected = name == "success" or (
                not args.checked
                and name in ("failed_stale_output", "failed_new_output", "zero_exit_stale_output")
            )
            assert accepted == expected, name
            rows.append(dict(case=name, exit_code=code, accepted=accepted, expected=expected))
    print(json.dumps({"checked": args.checked, "cases": rows}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--checked", action="store_true")
    run(parser.parse_args())
