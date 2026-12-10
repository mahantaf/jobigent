"""
Boards answered from files instead of the network.

WRITTEN FOR THE PUBLIC REPOSITORY; the working system has no such module. Its
tests give each reader an httpx.MockTransport by hand, and its live run asks
the real boards. This is the same mock transport, built from a folder, so the
pipeline can be run end to end on recorded board replies with no network: the
readers, the poll and everything after them run unchanged.

The folder holds one file a board, `<ats>/<slug>.json`, its content the body
that board's API would return. A request for any other address gets a 404,
which is what a wrong slug gets from a real board.
"""

from pathlib import Path

import httpx

from jobagent import ats


def transport(folder: str | Path) -> httpx.MockTransport:
    """An httpx transport that answers each board address `folder` holds a file for, and 404 for every other."""
    folder = Path(folder)
    bodies = {}
    for name, adapter in ats.ADAPTERS.items():
        for path in sorted((folder / name).glob("*.json")):
            bodies[adapter.BOARD.format(slug=path.stem)] = path.read_bytes()

    def answer(request: httpx.Request) -> httpx.Response:
        body = bodies.get(str(request.url))
        if body is None:
            return httpx.Response(404, json={"status": 404})
        return httpx.Response(200, content=body, headers={"content-type": "application/json"})
    return httpx.MockTransport(answer)
