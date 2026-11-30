"""Leave a hot rollback journal, as a crash during a spilled write does (#445)."""
from __future__ import annotations

import subprocess
import sys
import textwrap

_KILLED_WRITER = textwrap.dedent("""\
    import os, sqlite3, sys
    connection = sqlite3.connect(sys.argv[1], isolation_level=None)
    connection.execute("PRAGMA cache_size=1")  # spill pages to the file, so the journal becomes hot
    connection.execute("BEGIN IMMEDIATE")
    connection.execute("CREATE TABLE crash_leftover(x)")
    connection.executemany("INSERT INTO crash_leftover VALUES (?)", [("x" * 2000,)] * 200)
    os._exit(9)  # no rollback, no unlock: what a kill -9 or a power cut leaves
""")


def leave_hot_journal(path) -> None:
    subprocess.run([sys.executable, "-c", _KILLED_WRITER, str(path)], check=False)
    journal = path.with_name(path.name + "-journal")
    assert journal.exists() and int.from_bytes(journal.read_bytes()[8:12], "big") > 0, "the journal is not hot"
