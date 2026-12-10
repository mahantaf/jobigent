"""
Rename the example recordings after an edit to a prompt, the example candidate or an example board.

A recording answers exactly one filled prompt: its file name is a hash of the model and of every character the
model would have read. Edit the prompt, the ledger, the candidate block or a posting, and the name no longer
matches, so the replayed run stops and names the file it wanted. That is the point of replay, and it is also a
chore when the edit was meant. Each example recording carries a `for` line, the address of the posting it
answers. This tool runs the recorded pipeline on a scratch database and, each time a recording is missing,
renames the one whose `for` matches to the name now wanted.

It changes file names only. Whether a hand-written reply still makes sense after your edit is for you to read.

    python tools/rekey_recordings.py            # rename what needs it
    python tools/rekey_recordings.py --check    # exit 1 if anything would be renamed or is missing
"""

import json
import sys
import tempfile
from pathlib import Path

from jobagent import cli, db, jobs, llm

current = {"url": None}                              # the posting the running job is about
renamed, missing = [], []


def main(argv: list[str]) -> int:
    check = argv == ["--check"]
    if argv and not check:
        raise SystemExit(__doc__)
    cli.use_recordings()
    real = llm.recording_path

    def wanted(root, prompt_name, model, filled, effort=None):
        path = real(root, prompt_name, model, filled, effort)
        if path.is_file():
            return path
        for other in sorted(path.parent.glob("*.json")):
            if json.loads(other.read_text(encoding="utf-8")).get("for") == current["url"]:
                renamed.append((other.name, path.name, current["url"]))
                if check:
                    return other                     # read it under its old name, so the run goes on
                other.rename(path)
                return path
        missing.append((prompt_name, current["url"]))
        return path

    llm.recording_path = wanted
    with tempfile.TemporaryDirectory() as scratch:
        conn = db.connect(Path(scratch) / "rekey.db")
        db.migrate(conn)
        jobs.enqueue_poll(conn)
        while (job := jobs.claim(conn)) is not None:
            posting_id = job["payload"].get("posting_id")
            current["url"] = db.get(conn, "posting", posting_id)["url"] if posting_id else None
            jobs.run_job(conn, job)
        conn.close()
    for old, new, url in renamed:
        print(f"{'would rename' if check else 'renamed'} {old} to {new}  ({url})")
    for prompt_name, url in missing:
        print(f"no {prompt_name} recording is for {url}")
    if not renamed and not missing:
        print("every recording is named for the prompt it answers")
    return 1 if missing or (check and renamed) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
