#!/usr/bin/env python3
"""Dump the conversation part of a Qoder Desktop schema as DDL on stdout.

Used to refresh tests/chat-schema.sql when Qoder changes its tables, and handy when a
merge reports "column lists differ" and you want to see what the two builds diverged on.

    python3 tests/extract-schema.py ~/Library/Application\\ Support/com.qoder.app.stable/main.sqlite
"""

import sys
from pathlib import Path

import sqlite3

PREFIXES = ("chat_", "turn_file_")
EXTRA = {"workspaces"}
# sqlite_master lists an fts5 virtual table's shadow tables as ordinary tables;
# recreating both the virtual table and its shadows fails with "already exists".
SHADOW_SUFFIXES = ("_data", "_idx", "_docsize", "_config", "_content", "_segments")


def is_shadow(name):
    return name.startswith("chat_session_search_fts") and name.endswith(SHADOW_SUFFIXES)


# a trigger reads through this view, so recreating the schema without it fails
VIEW_KEEP = {"chat_session_runtime_context_candidate_source"}


def main(argv):
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    path = Path(argv[0]).expanduser()
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    rows = con.execute("select name, tbl_name, type, sql from sqlite_master "
                       "where sql is not null order by type, name").fetchall()
    keep = {name for name, _t, typ, _s in rows
            if typ == "table" and not is_shadow(name)
            and (name.startswith(PREFIXES) or name in EXTRA)}
    # order matters: tables and views before the indexes and triggers that use them.
    # The view is needed because triggers read through it.
    for typ in ("table", "view", "index", "trigger"):
        for name, tbl, kind, sql in rows:
            if kind != typ:
                continue
            if typ in ("table", "view"):
                if name in keep or (typ == "view" and name in VIEW_KEEP):
                    print(sql.rstrip() + ";")
            elif tbl in keep:
                print(sql.rstrip() + ";")
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
