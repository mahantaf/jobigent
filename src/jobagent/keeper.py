"""
The keeper: the API holds its database file in the server's memory, so a page's first read never waits for the disk.
Implements docs/architecture.md §8 (The keeper; issue 1815) and §5 (The time budget, the warm pass; issue 1818).

Linux only, and only in the live checkout's API (`wanted`). `mincore` says which pages of the file the kernel holds, and
`pread` brings back the 1 MB pieces with any page gone. Nothing is copied here: the kernel's own copy of the file is the
only one. After its first pass the thread asks each read a console page opens with once (`warm`).

SQLite's locks: a process that closes any descriptor of a file loses every POSIX lock it holds on that file, SQLite's
own among them, and another process could then delete the -wal under a connection open here. So the database is opened
once and that descriptor is never closed (`_held`). SQLite takes no lock on the -wal, so that one is opened each pass.
"""

import asyncio
import ctypes
import datetime as dt
import mmap
import os
import sys
import threading
import time
from typing import Callable, NamedTuple

import httpx

from jobagent import db, page_reads

PIECE = 1 << 20                                      # what one read brings back; a whole number of pages
PASS_SECONDS = 15
BACK_OFF_SECONDS = 300
SHORT_PASSES = 3                                     # passes in a row that each read a quarter of the file: memory is short
LOG_BYTES = 8_000_000                                # a pass that read back this much logs its line
SAID_SECONDS = 24 * 3600                             # `keeper off` and `keeper failed`, once a day each
MEMINFO = "/proc/meminfo"
LIVE = "jobagent"                                    # the live checkout's folder, as cli.INSTANCES names it (§8)
MB = 1_000_000
WARM_HEADER = "x-jobagent-warm"                      # on the warm pass's requests: the slow log leaves them out (§5)

_MASK = bytes(b & 1 for b in range(256))             # mincore defines each byte's lowest bit alone
_descriptors: dict[tuple[int, int], int] = {}        # (device, inode) to the one descriptor of each database opened here


class Pass(NamedTuple):
    read: int                                        # bytes read back
    resident: int                                    # the percent in memory before the pass, 100 only for all of it
    size: int                                        # bytes, the database and its -wal
    off: bool                                        # over the limit: nothing was read


def residency(fd: int, size: int) -> bytes:
    """One byte a page of the file's first `size` bytes: 1 in memory, 0 not. Reads none of the file."""
    libc = ctypes.CDLL(None, use_errno=True)
    libc.mmap.restype = ctypes.c_void_p
    libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
    libc.mincore.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p]
    libc.munmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t]

    def failed(what: str) -> OSError:
        return OSError(ctypes.get_errno(), f"{what}: {os.strerror(ctypes.get_errno())}")

    address = libc.mmap(None, size, mmap.PROT_READ, mmap.MAP_SHARED, fd, 0)
    if address == ctypes.c_void_p(-1).value:
        raise failed("mmap")
    try:
        pages = ctypes.create_string_buffer(-(-size // mmap.PAGESIZE))
        if libc.mincore(address, size, pages) != 0:
            raise failed("mincore")
    finally:
        libc.munmap(address, size)
    return pages.raw.translate(_MASK)


def missing(fd: int, size: int) -> tuple[list[int], float]:
    """(the offsets of the file's 1 MB pieces with any page out of memory, the share of its pages in memory, 0 to 1)."""
    if size == 0:                                    # an empty file can't be mapped, and lacks nothing
        return [], 1.0
    pages = residency(fd, size)
    a_piece = PIECE // mmap.PAGESIZE
    return ([i * mmap.PAGESIZE for i in range(0, len(pages), a_piece) if 0 in pages[i:i + a_piece]],
            pages.count(1) / len(pages))


def _held(path) -> int:
    """The database's one descriptor, opened at the first pass and never closed (the module's docstring). A file put in
    the path's place, as a restore does, is another inode and gets its own; the old one stays open too."""
    at = os.stat(path)
    fd = _descriptors.get((at.st_dev, at.st_ino))
    if fd is None:
        fd = os.open(path, os.O_RDONLY)
        at = os.fstat(fd)
        _descriptors[at.st_dev, at.st_ino] = fd
    return fd


def keep(path, *, limit: float = float("inf"), stopped: Callable[[], bool] = lambda: False) -> Pass:
    """One pass over the database at `path` and its -wal: each piece with a page out of memory read back, or none when
    the two are `limit` bytes or more together. `stopped` is asked before each read, so a stop waits for one at most."""
    fds = [_held(path)]
    wal = None
    try:
        try:
            wal = os.open(f"{path}-wal", os.O_RDONLY)
            fds.append(wal)
        except FileNotFoundError:                    # no connection is open, or none has written
            pass
        sizes = [os.fstat(fd).st_size for fd in fds]
        size = sum(sizes)
        found = [missing(fd, n) for fd, n in zip(fds, sizes)]
        resident = int(100 * sum(share * n for (_, share), n in zip(found, sizes)) / size) if size else 100
        if any(pieces for pieces, _ in found):
            resident = min(resident, 99)
        read = 0
        if size < limit:
            for fd, (pieces, _) in zip(fds, found):
                for offset in pieces:
                    if stopped():
                        break
                    read += len(os.pread(fd, PIECE, offset))
        return Pass(read, resident, size, size >= limit)
    finally:
        if wal is not None:
            os.close(wal)


def memory() -> int:
    """The machine's memory in bytes, MemTotal."""
    with open(MEMINFO, encoding="ascii") as f:
        for line in f:
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) * 1024
    raise OSError(f"no MemTotal in {MEMINFO}")


def wanted() -> bool:
    """Does create_app's lifespan start the keeper here? On Linux, in the live checkout alone, told by its folder's name:
    dev's API beside it would hold its own file too, and the two could take most of the memory (issue 1853). Never inside
    a test, whose scratch databases need none: pytest sets PYTEST_CURRENT_TEST around each test, and a server a test
    starts inherits it. A test that wants the keeper replaces this."""
    return sys.platform == "linux" and db.ROOT.name == LIVE and "PYTEST_CURRENT_TEST" not in os.environ


def warm(app, log: Callable[[str], None], *, stopped: Callable[[], bool] = lambda: False) -> None:
    """Ask `app` each of page_reads.at_start() once, one after another, in this process, so the first visit after a start
    finds Python's imports done and db.read_kept filled. `log` takes one line's words for each that fails, which is
    skipped; `stopped` is asked before each."""
    async def ask() -> None:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1", headers={WARM_HEADER: "1"}) as client:
            for read in page_reads.at_start():
                if stopped():
                    return
                try:
                    status = (await client.get(read.url)).status_code
                except Exception as e:               # whatever it was, the thread must live to hold the file
                    log(f"warm failed GET {read.route} {type(e).__name__}")
                    continue
                if status != 200:
                    log(f"warm failed GET {read.route} status={status}")
    asyncio.run(ask())


class Keeper:
    """The keeper's thread. `path` gives the database's path, asked each pass; `log` takes one line. `resident` is the
    last pass's percent of the file in memory, None before the first. `app`, when given, gets the warm pass. With `on`
    False, as serve_copy.py sets it for its throwaway copy, `start` does nothing (issue 1853)."""

    def __init__(self, path: Callable[[], object], log: Callable[[str], None], app=None):
        self.path, self.log, self.app = path, log, app
        self.on = True
        self.resident: int | None = None
        self._short = 0                              # passes in a row that each read a quarter of the file
        self._said: dict[str, float] = {}            # a daily line's first word to when it was last logged
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if not self.on:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="keeper", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """End the thread, waiting for the read it is in; a disk that hangs holds the API's stop 5 s at most."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _run(self) -> None:
        wait = self.once()                           # the file first: the warm pass then reads memory, not the disk
        if self.app is not None:
            warm(self.app, self._line, stopped=self._stop.is_set)
        while not self._stop.wait(wait):
            wait = self.once()

    def once(self) -> int:
        """One pass and its lines; the seconds to wait before the next. An OSError ends the pass, nothing else."""
        try:
            total = memory()
            done = keep(self.path(), limit=total / 2, stopped=self._stop.is_set)
        except OSError as e:
            self._daily("failed", f"failed {e.strerror or e}")
            return PASS_SECONDS
        self.resident = done.resident
        if done.off:
            self._daily("off", f"off file={done.size // MB}MB memory={total // MB}MB")
        if done.read >= LOG_BYTES:
            self._line(f"read={done.read // MB}MB resident={done.resident}% file={done.size // MB}MB")
        self._short = self._short + 1 if done.read and done.read >= done.size / 4 else 0
        if self._short == SHORT_PASSES:              # once a stretch: it ends at a pass that reads less
            self._line("backing off")
        return BACK_OFF_SECONDS if self._short >= SHORT_PASSES else PASS_SECONDS

    def _daily(self, kind: str, words: str) -> None:
        now = time.monotonic()
        if kind not in self._said or now - self._said[kind] >= SAID_SECONDS:
            self._said[kind] = now
            self._line(words)

    def _line(self, words: str) -> None:
        self.log(f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ} keeper {words}")
