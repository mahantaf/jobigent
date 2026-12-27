#!/usr/bin/env python3
"""The interface on a backup copy of the database (docs/architecture.md §6, Proof, the new interface: a backup copy to
run it on; issue 405).

The one way a build session runs the interface on real data. Run it with the checkout's own venv:

    .venv/bin/python ui/scripts/serve_copy.py [--from DB] [--port N]

It stops in one sentence while JOBAGENT_ANTHROPIC_API_KEY or JOBAGENT_AI_GATEWAY_API_KEY is in its environment,
checking only that the names are absent and never reading a value. It copies ~/jobagent-dev/data/pipeline.db (or the
database --from names) with the sqlite3 command's .backup into a new temporary folder, never opening the source
itself; binds 127.0.0.1 alone, on a port the system gives unless --port asks for one, and refuses 8000 (the live API)
and 8001 (the dev API); and serves create_app on the copy with this checkout's built interface, printing the address.
It starts no worker: a click that queues a job writes a row into the copy that nothing claims. It turns the API's keeper
off, so the copy isn't held in the machine's memory (issue 1853). On exit, a signal included, it deletes the temporary
folder and the copy in it.
"""

import argparse
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

KEYS = ("JOBAGENT_ANTHROPIC_API_KEY", "JOBAGENT_AI_GATEWAY_API_KEY")
HOST = "127.0.0.1"
REFUSED_PORTS = {8000: "the live API", 8001: "the dev API"}
SOURCE = Path.home() / "jobagent-dev" / "data" / "pipeline.db"
UI = Path(__file__).resolve().parents[1]
DIST = UI / "dist"
COPY_NAME = "pipeline.db"
PREFIX = "jobagent-copy-"
STOPS = (signal.SIGTERM, signal.SIGHUP)       # SIGINT is Python's KeyboardInterrupt already


def keys_named(environ) -> list[str]:
    """Which of the two keys' names are in `environ`: names only, never a value."""
    return [name for name in KEYS if name in environ]


def refusal(environ, port: int | None) -> str | None:
    """The one sentence it stops with, or None."""
    named = keys_named(environ)
    if named:
        return (f"serve_copy.py doesn't run while {' and '.join(named)} {'is' if len(named) == 1 else 'are'} in its "
                f"environment, so nothing it serves can pay for a model call: unset "
                f"{'it' if len(named) == 1 else 'them'} and run it again.")
    if port in REFUSED_PORTS:
        return f"serve_copy.py doesn't serve on port {port}, which is {REFUSED_PORTS[port]}'s: leave --port out for a free one."
    return None


def copy_database(source: Path, folder: Path, run=subprocess.run) -> Path:
    """`source` copied into `folder` by the sqlite3 command's .backup; the copy's path. Only that command opens the
    source: here it is never opened, only looked for."""
    copy = folder / COPY_NAME
    if not source.is_file():                     # sqlite3 would make an empty database there
        raise SystemExit(f"serve_copy.py found no database at {source}: name one with --from.")
    if "'" in str(copy):
        raise SystemExit(f"serve_copy.py can't quote the copy's path {copy} for sqlite3.")
    done = run(["sqlite3", str(source), f".backup '{copy}'"], capture_output=True, text=True, timeout=600)
    if done.returncode != 0 or not copy.is_file():
        said = (done.stderr or done.stdout or "").strip()
        raise SystemExit(f"serve_copy.py couldn't copy {source} with sqlite3's .backup: {said or 'no copy was made'}.")
    return copy


def bound(port: int | None) -> socket.socket:
    """A listening socket on 127.0.0.1 alone, at `port` or, with none, one the system picks."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind((HOST, port or 0))
    sock.listen(128)
    return sock


def uvicorn_serve(app, sock: socket.socket) -> None:
    import uvicorn
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="on"))
    server.run(sockets=[sock])


def stop(signum, frame):
    raise SystemExit(0)


def main(argv=None, environ=None, serve=uvicorn_serve, run=subprocess.run) -> int:
    import os
    environ = os.environ if environ is None else environ
    parser = argparse.ArgumentParser(description="Serve the interface on a backup copy of the dev database.")
    parser.add_argument("--from", dest="source", type=Path, default=SOURCE, help=f"the database to copy ({SOURCE})")
    parser.add_argument("--port", type=int, default=None, help="the port to bind on 127.0.0.1 (a free one)")
    parser.add_argument("--dist", type=Path, default=DIST, help=f"the build to serve ({DIST})")
    args = parser.parse_args(argv)
    if (said := refusal(environ, args.port)) is not None:
        print(said, file=sys.stderr)
        return 2
    folder = Path(tempfile.mkdtemp(prefix=PREFIX))
    old = {sig: signal.signal(sig, stop) for sig in STOPS}
    try:
        copy = copy_database(args.source.expanduser(), folder, run=run)
        sock = bound(args.port)
        from jobagent import api                 # after the checks: nothing of the pipeline loads before them
        app = api.create_app(copy, ui_dist=args.dist)
        app.state.keeper.on = False              # a throwaway copy isn't held in memory (§8, The keeper; issue 1853)
        host, port = sock.getsockname()[:2]
        print(f"Serving a copy of {args.source} at http://{host}:{port}/next/ (the copy: {copy}). No worker runs, so "
              f"nothing queued is claimed. Ctrl-C stops it and deletes the copy.", flush=True)
        serve(app, sock)
    except KeyboardInterrupt:
        pass
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        for sig, handler in old.items():
            signal.signal(sig, handler)
    return 0


if __name__ == "__main__":
    sys.exit(main())
