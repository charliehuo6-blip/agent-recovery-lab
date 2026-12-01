"""Run the matrix with a disposable PostgreSQL cluster, without a system service."""

import argparse
import os
import secrets
import socket
import subprocess
import sys
from pathlib import Path


def run(args):
    folder = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    binary = args.postgres_bin.resolve()
    suffix = ".exe" if os.name == "nt" else ""
    initdb, pg_ctl = (binary / (name + suffix) for name in ("initdb", "pg_ctl"))
    assert initdb.is_file() and pg_ctl.is_file(), "PostgreSQL bin directory is required"
    data = folder / "database"
    password_file = folder / "init-password.txt"
    password = secrets.token_urlsafe(32)
    password_file.write_text(password, encoding="utf-8")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    environment = dict(
        os.environ,
        PGHOST="127.0.0.1",
        PGPORT=str(port),
        PGUSER="review",
        PGPASSWORD=password,
        ARL_SINGLEFILE=str(args.singlefile.resolve()),
        ARL_BROWSER=str(args.browser.resolve()),
        NO_PROXY="127.0.0.1,localhost",
    )
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

    def command(items, **options):
        timeout = options.pop("timeout", None)
        check = options.pop("check", False)
        argv = [str(x) for x in items]
        process = subprocess.Popen(
            argv, env=environment, creationflags=flags, start_new_session=True, **options
        )
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            # initdb can spawn a child that outlives a timeout on its parent.
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                    timeout=20,
                )
            else:
                os.killpg(process.pid, 9)
            process.wait(timeout=20)
            raise
        result = subprocess.CompletedProcess(argv, process.returncode, stdout, stderr)
        if check:
            result.check_returncode()
        return result

    try:
        with (folder / "init.log").open("w", encoding="utf-8") as log:
            command(
                [
                    initdb,
                    "-D",
                    data,
                    "-U",
                    "review",
                    "-E",
                    "UTF8",
                    "--locale=C",
                    "--auth-host=scram-sha-256",
                    "--auth-local=trust",
                    "--pwfile",
                    password_file,
                ],
                stdout=log,
                stderr=log,
                check=True,
                timeout=90,
            )
    finally:
        password_file.unlink(missing_ok=True)
    try:
        # A file avoids inheriting a captured Windows pipe into the server process.
        with (folder / "startup.log").open("w", encoding="utf-8") as log:
            command(
                [
                    pg_ctl,
                    "-D",
                    data,
                    "-l",
                    folder / "server.log",
                    "-o",
                    f"-h 127.0.0.1 -p {port}",
                    "-w",
                    "start",
                ],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                check=True,
                timeout=90,
            )
        matrix = [
            sys.executable,
            Path(__file__).with_name("matrix.py"),
            "--output",
            folder / "cases",
        ]
        for name in ("combined", "checked"):
            matrix.extend([f"--{name}", getattr(args, name).resolve()])
        matrix.extend(["--repeats", str(args.repeats)])
        if args.case_filter:
            matrix.extend(["--case-filter", args.case_filter])
        with (folder / "matrix.log").open("w", encoding="utf-8") as log:
            command(matrix, stdout=log, stderr=log, check=True, timeout=7200)
    finally:
        with (folder / "shutdown.log").open("w", encoding="utf-8") as log:
            status = command([pg_ctl, "-D", data, "status"], stdout=log, stderr=log, timeout=15)
            if status.returncode == 0:
                command(
                    [pg_ctl, "-D", data, "-m", "fast", "-w", "stop"],
                    stdout=log,
                    stderr=log,
                    check=True,
                    timeout=90,
                )
            assert (
                command(
                    [pg_ctl, "-D", data, "status"], stdout=log, stderr=log, timeout=15
                ).returncode
                == 3
            )
        print("Temporary PostgreSQL server stopped.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in (
        "postgres-bin",
        "combined",
        "checked",
        "output",
        "singlefile",
        "browser",
    ):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--case-filter")
    parser.add_argument("--repeats", type=int, default=2)
    run(parser.parse_args())
