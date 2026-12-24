#!/usr/bin/env python3
"""qoder-migrate — move chat history, transcripts, attachments and memory between two
Qoder Desktop installs (e.g. Qoder CN -> Qoder international, or the other way round).

Modes
  detect  list the installs found on this machine                       (read only)
  dry     merge into a private copy of the target database              (default, read only)
  apply   merge into the live target database        (target app must be fully closed)
  restore put a previously backed up target database back
  memory  merge only the memory directories

Stdlib only. Needs SQLite >= 3.45 to open the target database because
chat_session_search_fts is declared with `contentless_delete=1`.
"""

import argparse
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

MIN_SQLITE = (3, 45)

# product key -> (bundle id prefix, dot-home directory, macOS app bundle names)
PRODUCTS = {
    "qoder": ("com.qoder.app", ".qoder", ("Qoder",)),
    "qoder-cn": ("com.qodercn.app", ".qoder-cn", ("Qoder CN", "QoderCN", "qoder-cn")),
}

# Only conversation tables are read. Everything else (credentials, accounts, BYOK keys,
# marketplace, device pairing, app settings) is out of scope by construction.
ALLOW_PREFIX = ("chat_", "turn_file_")
DENY_TABLES = {
    "chat_session_search_fts", "chat_session_search_fts_config", "chat_session_search_fts_data",
    "chat_session_search_fts_docsize", "chat_session_search_fts_idx", "chat_session_search_index_state",
    "chat_session_search_pending", "chat_session_search_unindexed",
}
# chat_session_history_insert bumps `revision` once per inserted message row, so the
# source value has to win over the trigger-computed one.
REPLACE_FROM_SOURCE = {"chat_session_history_revisions"}

SESSION_COL = "session_id"
ROOT_TABLE = "chat_sessions"
WORKSPACE_TABLE = "workspaces"
MSG_TABLE = "chat_session_messages"
SEGMENT_TABLE = "chat_session_search_segments"
PENDING_TABLE = "chat_session_search_pending"
FTS_TABLE = "chat_session_search_fts"
INDEX_STATE_TABLE = "chat_session_search_index_state"
ASSET_DIR_NAME = "chat-attachment-assets"


def die(msg, code=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def q(con, sql, args=()):
    return con.execute(sql, args).fetchall()


def columns(con, table):
    return [r[1] for r in q(con, f"pragma table_info({table})")]


def column_type(con, table, col):
    for r in q(con, f"pragma table_info({table})"):
        if r[1] == col:
            return (r[2] or "").upper()
    return None


def pk_columns(con, table):
    return [r[1] for r in q(con, f"pragma table_info({table})") if r[5]]


def table_names(con):
    return {r[0] for r in q(con, "select name from sqlite_master where type='table'")}


def fks(con, table):
    """[(child_column, parent_table, parent_column_or_None)]"""
    return [(r[3], r[2], r[4]) for r in q(con, f"pragma foreign_key_list({table})")]


def open_ro(path):
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def snapshot(src, dest):
    """Online backup, so the source app may keep running while we read from it."""
    s, d = open_ro(src), sqlite3.connect(dest)
    try:
        with d:
            s.backup(d)
    finally:
        s.close()
        d.close()


# --------------------------------------------------------------------------- installs


class Install:
    """One Qoder Desktop installation: its App Support store and its dot-home."""

    def __init__(self, spec, label):
        self.label = label
        self.key = spec
        p = Path(spec).expanduser()
        if p.is_dir() and (p / "main.sqlite").exists():
            self.app_support = p
            self.home = self._guess_home(p)
            self.exe = self._guess_exe(p.name)
        elif spec in PRODUCTS:
            bundle, home, names = PRODUCTS[spec]
            self.app_support = self._find_app_support(bundle)
            self.home = Path.home() / home
            self.exe = self._find_exe(names)
        else:
            die(f"--{label} {spec}: not a product key ({', '.join(PRODUCTS)}) and no "
                f"main.sqlite inside that directory")
        self.db = self.app_support / "main.sqlite"
        if not self.db.exists():
            die(f"--{label} {self.app_support}: no main.sqlite")
        self.projects = self.home / "projects" if self.home else None
        self.assets = self.app_support / ASSET_DIR_NAME

    @staticmethod
    def _find_app_support(bundle_prefix):
        sysname = platform.system()
        if sysname == "Darwin":
            base = Path.home() / "Library/Application Support"
        elif sysname == "Windows":
            base = Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming"))
        else:
            base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        for cand in sorted(base.glob(f"{bundle_prefix}*")):
            if (cand / "main.sqlite").exists():
                return cand
        die(f"no App Support directory holding main.sqlite for {bundle_prefix}* under {base}; "
            f"pass the directory itself with --from/--to")

    @staticmethod
    def _find_exe(names):
        if platform.system() != "Darwin":
            return None
        for name in names:
            cand = Path("/Applications") / f"{name}.app" / "Contents/MacOS" / name
            if cand.exists():
                return str(cand)
        return None

    @staticmethod
    def _match_product(dir_name):
        name = dir_name.lower().replace(".", "").replace("-", "")
        for key, (bundle, _home, _names) in sorted(PRODUCTS.items(), key=lambda kv: -len(kv[1][0])):
            if bundle.replace(".", "").replace("-", "") in name:
                return key
        return None

    def _guess_home(self, app_support):
        key = self._match_product(app_support.name)
        return Path.home() / PRODUCTS[key][1] if key else None

    def _guess_exe(self, dir_name):
        key = self._match_product(dir_name) or ("qoder-cn" if "cn" in dir_name.lower() else "qoder")
        return self._find_exe(PRODUCTS[key][2])

    def running_pids(self):
        """Electron writes SingletonLock as <host>-<pid>; also scan the process table."""
        pids = set()
        lock = self.app_support / "SingletonLock"
        if lock.exists():
            try:
                target = os.readlink(lock) if lock.is_symlink() else lock.read_text(errors="ignore").strip()
            except OSError:
                target = ""
            m = re.search(r"-(\d+)$", target)
            if m:
                try:
                    os.kill(int(m.group(1)), 0)
                    pids.add(int(m.group(1)))
                except OSError:
                    pass
        if self.exe:
            out = subprocess.run(["pgrep", "-f", self.exe], capture_output=True, text=True).stdout.split()
            pids.update(int(p) for p in out if p.isdigit())
        return sorted(pids)

    def __str__(self):
        return f"{self.key} @{self.app_support}"


# --------------------------------------------------------------------------- merge plan


class Plan:
    """Which conversation tables belong to the imported sessions, and in what order.

    Derived at runtime from the schema, so a Qoder version that adds a table keeps
    working. A table joins the closure because
      root     it is chat_sessions
      session  it has a session_id column
      child    a foreign key of it points at something already in the closure
      parent   something already in the closure has a foreign key pointing at it
    """

    def __init__(self, con, session_ids, include=(), exclude=()):
        self.con = con
        self.ids = list(session_ids)
        self.ph = ", ".join("?" * len(self.ids))
        present = table_names(con)
        allowed = {t for t in present
                   if t.startswith(ALLOW_PREFIX) and t not in DENY_TABLES and t not in set(exclude)}
        allowed.update(t for t in include if t in present)
        self.justify = {ROOT_TABLE: ("root", None)}
        stack = [ROOT_TABLE]
        while stack:
            t = stack.pop()
            for c in sorted(allowed):
                if c not in self.justify and any(p == t for _cc, p, _pc in fks(con, c)):
                    self.justify[c] = ("child", t)
                    stack.append(c)
            for _cc, parent, _pc in fks(con, t):
                if parent in allowed and parent not in self.justify:
                    self.justify[parent] = ("parent", t)
                    stack.append(parent)
        for t in sorted(allowed):
            if t not in self.justify and SESSION_COL in columns(con, t):
                self.justify[t] = ("session", None)
        self.tables = self._order()
        self.pk_reassign = self._pk_reassign(exclude)

    def _order(self):
        deps = {t: set() for t in self.justify}
        for t, (kind, ref) in self.justify.items():
            if kind in ("child", "parent"):
                deps[t].add(ref)
        out, done = [], set()

        def visit(t, guard):
            if t in done or t in guard:
                return
            for d in sorted(deps[t]):
                visit(d, guard | {t})
            done.add(t)
            out.append(t)

        for t in sorted(deps, key=lambda x: (x != ROOT_TABLE, x)):
            visit(t, set())
        return out

    def _pk_reassign(self, exclude):
        """A single-column INTEGER primary key is SQLite's rowid: positional, not
        meaningful. Carrying it over collides with rows the target already owns, so
        assign fresh ones and fix up children that stored the old value."""
        out = {}
        for t in self.justify:
            if t in exclude:
                continue
            pk = pk_columns(self.con, t)
            if len(pk) == 1 and column_type(self.con, t, pk[0]) == "INTEGER":
                out[t] = pk[0]
        return out

    def selector(self, table, seen=()):
        """SQL predicate restricting `table` to rows of the imported sessions."""
        if table in seen or table not in self.justify:
            return None, ()
        kind, ref = self.justify[table]
        if kind in ("root", "session"):
            return f"{SESSION_COL} in ({self.ph})", tuple(self.ids)
        if kind == "child":
            parent = ref
            child_col = parent_col = None
            for cc, p, pc in fks(self.con, table):
                if p == parent:
                    child_col, parent_col = cc, pc
                    break
            if child_col is None:
                return None, ()
            return self._subquery(table, parent, child_col, parent_col, seen)
        child = ref
        child_col = parent_col = None
        for cc, p, pc in fks(self.con, child):
            if p == table:
                child_col, parent_col = cc, pc
                break
        if child_col is None:
            return None, ()
        return self._subquery(table, child, child_col, parent_col, seen)

    def _subquery(self, table, other, table_col, other_col, seen):
        osel, oargs = self.selector(other, seen + (table,))
        if osel is None:
            return None, ()
        ocol = other_col or (pk_columns(self.con, other) or [None])[0]
        if ocol is None:
            return None, ()
        return (f"{table_col} in (select {ocol} from {other} where {osel})", oargs)


# --------------------------------------------------------------------------- copying


def copy_table(src, dst, table, plan, rowid_maps, mode="insert"):
    cols = columns(src, table)
    if cols != columns(dst, table):
        return None, {}, f"column lists differ ({len(cols)} vs {len(columns(dst, table))})"
    sel, args = plan.selector(table)
    if sel is None:
        return 0, {}, "no selector"
    pk_col = plan.pk_reassign.get(table)
    fetch = [c for c in cols if c != pk_col]
    idx = [cols.index(c) for c in fetch]
    rows = [list(r[i] for i in idx) for r in q(src, f"select * from {table} where {sel}", args)]
    if not rows:
        return 0, {}, None
    # translate foreign keys that pointed at row ids we are about to re-assign
    for cc, parent, _pc in fks(src, table):
        mapping = rowid_maps.get(parent)
        if not mapping or cc not in fetch:
            continue
        pos = fetch.index(cc)
        for row in rows:
            if row[pos] in mapping:
                row[pos] = mapping[row[pos]]
    verb = "insert or replace into" if mode == "replace" else "insert or ignore into"
    sql = f"{verb} {table} ({', '.join(fetch)}) values ({', '.join('?' * len(fetch))})"
    mapping = {}
    if pk_col:
        cur = dst.cursor()
        for row in rows:
            cur.execute(sql, row)
            if cur.lastrowid:
                mapping[row[cols.index(pk_col)]] = cur.lastrowid
    else:
        dst.executemany(sql, [tuple(r) for r in rows])
    return len(rows), mapping, None


def index_strategy(dst):
    """Prefer the app's own incremental indexer: inserting segments fires a trigger
    that queues them for re-indexing, which keeps the fts index internally consistent."""
    names = table_names(dst)
    if PENDING_TABLE not in names:
        return "manual"
    for tbl, sql in q(dst, "select tbl_name, sql from sqlite_master where type='trigger'"):
        if str(tbl).startswith(ALLOW_PREFIX) and PENDING_TABLE in (sql or ""):
            return "trigger"
    return "manual"


def fill_fts(dst, plan):
    if SEGMENT_TABLE not in plan.justify or FTS_TABLE not in table_names(dst):
        return 0
    sel, args = plan.selector(SEGMENT_TABLE)
    if sel is None:
        return 0
    rows = q(dst, f"select row_id, normalized_text from {SEGMENT_TABLE} where {sel}", args)
    try:
        dst.executemany(f"insert or ignore into {FTS_TABLE}(rowid, normalized_text) values (?,?)", rows)
        return len(rows)
    except sqlite3.Error as e:
        print(f"      fts fill failed ({e}); history search may miss the imported rows")
        return 0


# --------------------------------------------------------------------------- workspaces


def map_workspaces(src, dst, sessions, how):
    mapping = {}
    targets = {}
    if WORKSPACE_TABLE in table_names(dst) and how != "skip":
        for wid, roots in q(dst, f"select workspace_id, root_paths_json from {WORKSPACE_TABLE} "
                                 f"where deleted_at is null"):
            try:
                targets[wid] = json.loads(roots or "[]")
            except json.JSONDecodeError:
                targets[wid] = []
    cols = columns(src, WORKSPACE_TABLE)
    for _sid, cwd, ws, _title in sessions:
        if ws in mapping:
            continue
        match = [w for w, roots in targets.items() if cwd in roots] if how == "remap" else []
        if match:
            mapping[ws] = match[0]
            continue
        if how == "skip":
            mapping[ws] = ws
            continue
        rows = q(src, f"select * from {WORKSPACE_TABLE} where workspace_id = ?", (ws,))
        if not rows:
            mapping[ws] = ws
            continue
        dst.executemany(f"insert or ignore into {WORKSPACE_TABLE} ({', '.join(cols)}) "
                        f"values ({', '.join('?' * len(cols))})", rows)
        mapping[ws] = ws
    return mapping


# --------------------------------------------------------------------------- files


def copy_transcripts(src_projects, dst_projects, session_ids, dry=False):
    """Per-session SDK transcripts: <id>.jsonl plus its <id>/ state directory."""
    if not src_projects or not src_projects.is_dir() or dst_projects is None:
        return 0, 0
    copied = skipped = 0
    for slug in sorted(p for p in src_projects.iterdir() if p.is_dir()):
        out = dst_projects / slug.name
        if not dry:
            out.mkdir(parents=True, exist_ok=True)
        for sid in session_ids:
            for cand in (slug / f"{sid}.jsonl", slug / sid):
                if not cand.exists():
                    continue
                target = out / cand.name
                if target.exists():
                    skipped += 1
                elif dry:
                    copied += 1
                elif cand.is_dir():
                    shutil.copytree(cand, target)
                    copied += 1
                else:
                    shutil.copy2(cand, target)
                    copied += 1
    return copied, skipped


def copy_tree(src_dir, dst_dir, dry=False):
    if not src_dir or not src_dir.is_dir():
        return 0, 0
    if not dry:
        dst_dir.mkdir(parents=True, exist_ok=True)
    copied = skipped = 0
    for f in src_dir.rglob("*"):
        if not f.is_file():
            continue
        target = dst_dir / f.relative_to(src_dir)
        if target.exists():
            skipped += 1
            continue
        if not dry:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, target)
        copied += 1
    return copied, skipped


def merge_memory(src_home, dst_home, dry=False):
    """Copy memory topic files that the target does not have, then append the index
    lines referencing them. Existing files are never overwritten."""
    if not src_home or not src_home.is_dir():
        return []
    moved = []
    pairs = [(src_home / "memory", dst_home / "memory")]
    if (src_home / "projects").is_dir():
        for slug in sorted(p for p in (src_home / "projects").iterdir() if p.is_dir()):
            if (slug / "memory").is_dir():
                pairs.append((slug / "memory", dst_home / "projects" / slug.name / "memory"))
    for src_dir, dst_dir in pairs:
        if not src_dir.is_dir():
            continue
        if not dry:
            dst_dir.mkdir(parents=True, exist_ok=True)
        new_files = set()
        for f in sorted(src_dir.rglob("*.md")):
            if f.name == "MEMORY.md":
                continue
            rel = f.relative_to(src_dir).as_posix()
            target = dst_dir / rel
            new_files.add(rel)
            if not target.exists():
                if not dry:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, target)
                moved.append(str(target))
        index, dest_index = src_dir / "MEMORY.md", dst_dir / "MEMORY.md"
        if not index.exists() or not new_files:
            continue
        existing = dest_index.read_text(errors="ignore").splitlines() if dest_index.exists() else []
        keep = [ln for ln in index.read_text(errors="ignore").splitlines()
                if ln.strip() and ln not in existing
                and any(f"({n})" in ln or f"`{n}`" in ln or f"/{n}" in ln for n in new_files)]
        if keep:
            if not dry:
                with dest_index.open("a") as fh:
                    if existing and not dest_index.read_text(errors="ignore").endswith("\n"):
                        fh.write("\n")
                    fh.write("\n".join(keep) + "\n")
            moved.append(f"{dest_index} (+{len(keep)} index lines)")
    return moved


# --------------------------------------------------------------------------- the merge


def collect_sessions(src, args):
    where = [f"{SESSION_COL} is not null", "cwd is not null", "cwd <> ''"]
    if not args.include_deleted:
        where.append("deleted_at is null")
    extra = []
    if args.session:
        ids = [s.strip() for s in args.session.split(",") if s.strip()]
        where.append(f"{SESSION_COL} in ({', '.join('?' * len(ids))})")
        extra += ids
    if args.title_match:
        where.append("title like ?")
        extra.append(f"%{args.title_match}%")
    cols = columns(src, ROOT_TABLE)
    ci = {c: i for i, c in enumerate(cols)}
    rows = q(src, f"select * from {ROOT_TABLE} where {' and '.join(where)} order by updated_at", tuple(extra))
    keep, dropped = [], []
    for r in rows:
        cwd = r[ci["cwd"]] or ""
        if not Path(cwd).exists() and not args.keep_missing_cwd:
            dropped.append((r[ci["title"]] or "(untitled)", cwd))
            continue
        keep.append((r[ci[SESSION_COL]], cwd, r[ci["workspace_id"]], r[ci["title"]] or "(untitled)"))
    if args.limit:
        keep = keep[: args.limit]
    return keep, dropped, cols, ci


def do_merge(args):
    src = Install(args.from_, "from")
    dst = Install(args.to, "to")
    if src.app_support.resolve() == dst.app_support.resolve():
        die("--from and --to point at the same store")
    if (src.home is None or dst.home is None) and (args.with_memory or not args.no_transcripts):
        if args.with_memory:
            die("cannot resolve the dot-home (~/.qoder...) of one of the installs; needed for --with-memory")
        print("note: dot-home unresolved for one install, skipping transcript artifacts")
        args.no_transcripts = True
    ts = time.strftime("%Y%m%d-%H%M%S")
    work = Path(args.workdir).expanduser()
    work.mkdir(parents=True, exist_ok=True)

    print(f"source: {src}\n        home {src.home}\ntarget: {dst}\n        home {dst.home}")
    if args.mode == "apply":
        pids = dst.running_pids()
        if pids and not args.force:
            die(f"the target app is still running (pids {pids}). Quit it completely first; "
                f"--force would let the running process overwrite this merge on exit.")
        for p in src.running_pids():
            print(f"note: source app is running (pid {p}); reading it via an online backup")

    snap = work / f"source-{ts}.sqlite"
    print(f"[1] snapshot source database -> {snap.name}")
    snapshot(src.db, snap)

    if args.mode == "dry":
        target = work / f"target-{ts}.sqlite"
        print(f"[2] dry run: copied target database -> {target.name} (nothing real touched)")
        snapshot(dst.db, target)
    else:
        backup = work / f"backup-{ts}"
        backup.mkdir(parents=True, exist_ok=True)
        for suffix in ("", "-shm", "-wal"):
            f = Path(f"{dst.db}{suffix}")
            if f.exists():
                shutil.copy2(f, backup / f.name)
        print(f"[2] target database backed up -> {backup}")
        target = dst.db

    srccon, dstcon = open_ro(snap), sqlite3.connect(target)
    report = {"mode": args.mode, "source": str(src.app_support), "target": str(target),
              "timestamp": ts, "tables": {}, "sessions": [], "warnings": []}
    with dstcon:
        sessions, dropped, cols, ci = collect_sessions(srccon, args)
        for t, c in dropped:
            print(f"      skipped (working directory gone) {t} -> {c}")
            report["warnings"].append(f"skipped session {t}: cwd {c} does not exist")
        if not sessions:
            die("no sessions matched")
        print(f"[3] sessions to migrate: {len(sessions)}")
        ids = [s[0] for s in sessions]
        plan = Plan(srccon, ids, include=set(args.include_table or ()), exclude=set(args.exclude_table or ()))
        print(f"[4] closure: {len(plan.tables)} tables, "
              f"{len(plan.pk_reassign)} row-id columns re-assigned")
        if args.verbose:
            print("      " + ", ".join(plan.tables))

        ws_map = map_workspaces(srccon, dstcon, sessions, args.workspaces)
        for k, v in sorted(ws_map.items()):
            print(f"      workspace {k[:8]} -> {v[:8]}{' (reused target workspace)' if v != k else ''}")

        # sessions first: every child table has a foreign key onto chat_sessions and the
        # target validates nothing only because foreign_keys is off by default
        srows = []
        for sid, cwd, ws, title in sessions:
            row = list(q(srccon, f"select * from {ROOT_TABLE} where {SESSION_COL}=?", (sid,))[0])
            row[ci["workspace_id"]] = ws_map.get(ws, ws)
            if args.model:
                row[ci["model"]] = args.model
            srows.append(tuple(row))
        n = copy_rows(dstcon, ROOT_TABLE, cols, srows)
        print(f"[5] {ROOT_TABLE}: {n}")
        report["tables"][ROOT_TABLE] = n

        print("[6] rows")
        rowid_maps = {}
        for table in plan.tables:
            if table == ROOT_TABLE or table in REPLACE_FROM_SOURCE:
                continue  # handled below, once every message row exists
            count, mapping, warn = copy_table(srccon, dstcon, table, plan, rowid_maps)
            if mapping:
                rowid_maps[table] = mapping
            if warn:
                print(f"      SKIP {table}: {warn}")
                report["warnings"].append(f"{table}: {warn}")
            elif count:
                extra = " (row ids re-assigned)" if table in plan.pk_reassign else ""
                print(f"      {table}: {count}{extra}")
                report["tables"][table] = count
        for table in sorted(REPLACE_FROM_SOURCE & set(plan.justify)):
            count, _m, _w = copy_table(srccon, dstcon, table, plan, rowid_maps, mode="replace")
            if count:
                print(f"      {table}: {count} (source value wins over trigger-computed)")

        if index_strategy(dstcon) == "trigger":
            pending = dstcon.execute(f"select count(*) from {PENDING_TABLE}").fetchone()[0]
            usable, pc = dstcon.execute(f"select usable, pending_count from {INDEX_STATE_TABLE}").fetchone()
            print(f"[7] search: {pending} segments queued for the app's indexer "
                  f"(state usable={usable} pending_count={pc})")
            report["search"] = {"strategy": "trigger", "queued": pending}
        else:
            count = fill_fts(dstcon, plan)
            print(f"[7] search: wrote {count} rows straight into the fts index "
                  f"(no indexer trigger in this build)")
            report["search"] = {"strategy": "manual", "rows": count}

    print("[8] files")
    files_dry = args.mode == "dry" and not args.also_copy_files
    verb = "would copy" if files_dry else "copied"
    if args.no_transcripts and args.no_assets and not args.with_memory:
        print("      all file copies disabled (--no-transcripts --no-assets)")
    if not args.no_transcripts:
        copied, skipped = copy_transcripts(src.projects, dst.projects, ids, dry=files_dry)
        print(f"      transcripts: {copied} {verb}, {skipped} already present")
        report["transcripts"] = {"planned" if files_dry else "copied": copied, "skipped": skipped}
    if not args.no_assets:
        copied, skipped = copy_tree(src.assets, dst.assets, dry=files_dry)
        print(f"      attachment files: {copied} {verb}, {skipped} already present")
        report["attachments"] = {"planned" if files_dry else "copied": copied, "skipped": skipped}
    if args.with_memory:
        moved = merge_memory(src.home, dst.home, dry=files_dry)
        print(f"      memory: {len(moved)} {'planned ' if files_dry else ''}files/updates")
        for m in moved[:50]:
            print(f"        {m}")
        report["memory"] = moved

    print("[9] verify")
    print(f"      integrity: {dstcon.execute('pragma integrity_check').fetchone()[0]}")
    mismatches = 0
    for sid, cwd, ws, title in sessions:
        want = srccon.execute(f"select count(*) from {MSG_TABLE} where {SESSION_COL}=?", (sid,)).fetchone()[0]
        got = dstcon.execute(f"select count(*) from {MSG_TABLE} where {SESSION_COL}=?", (sid,)).fetchone()[0]
        segs = dstcon.execute(f"select count(*) from {SEGMENT_TABLE} where {SESSION_COL}=?", (sid,)).fetchone()[0]
        ws_row = dstcon.execute(f"select workspace_id from {ROOT_TABLE} where {SESSION_COL}=?", (sid,)).fetchone()
        flag = ""
        if want != got:
            mismatches += 1
            flag = "  <-- MISMATCH"
        print(f"      {title[:30]:32s} messages={got:5d}/{want:<5d} segments={segs:5d} "
              f"workspace={ws_row[0][:8] if ws_row else 'MISSING'}{flag}")
        report["sessions"].append({"session_id": sid, "title": title, "cwd": cwd, "messages": got,
                                   "source_messages": want, "segments": segs})
    report["mismatches"] = mismatches
    print(f"      message-count mismatches: {mismatches}")
    dstcon.close()
    srccon.close()
    if args.report:
        Path(args.report).expanduser().write_text(json.dumps(report, indent=2, ensure_ascii=False))
        print(f"      json report -> {args.report}")
    print(f"\ndone ({args.mode}). target database: {target}")
    if args.mode == "dry":
        print("the live databases were not touched and no files were written (see --also-copy-files).")
    return report


def copy_rows(con, table, cols, rows):
    ph = ", ".join("?" * len(cols))
    cur = con.executemany(f"insert or ignore into {table} ({', '.join(cols)}) values ({ph})", rows)
    return cur.rowcount if cur.rowcount and cur.rowcount > 0 else len(rows)


def do_detect(args):
    ok = sqlite3.sqlite_version_info >= MIN_SQLITE
    print(f"python {sys.version.split()[0]}  sqlite {sqlite3.sqlite_version}  "
          f"{'ok' if ok else 'TOO OLD: reopen this with a newer python'}")
    print(f"platform {platform.system()}")
    for key in PRODUCTS:
        try:
            inst = Install(key, key)
        except SystemExit:
            print(f"{key:10s} not installed (or main.sqlite missing)")
            continue
        con = open_ro(inst.db)
        live = con.execute(f"select count(*) from {ROOT_TABLE} where deleted_at is null").fetchone()[0]
        msgs = con.execute(f"select count(*) from {MSG_TABLE}").fetchone()[0]
        con.close()
        print(f"{key:10s} store {inst.app_support}")
        print(f"{'':10s} home {inst.home}")
        print(f"{'':10s} live sessions {live}, messages {msgs}, running pids {inst.running_pids() or 'none'}")
    return 0


def do_restore(args):
    src = Path(args.from_backup).expanduser()
    if not src.is_dir():
        die(f"no backup directory {src}")
    dst = Install(args.to, "to")
    pids = dst.running_pids()
    if pids and not args.force:
        die(f"the target app is still running (pids {pids}). Quit it first.")
    names = {f.name for f in src.iterdir() if f.name.startswith("main.sqlite")}
    if "main.sqlite" not in names:
        die(f"{src} has no main.sqlite")
    for suffix in ("", "-shm", "-wal"):
        name = f"main.sqlite{suffix}"
        target = dst.app_support / name
        if name in names:
            shutil.copy2(src / name, target)
            print(f"restored {name} -> {dst.app_support}")
        elif target.exists():
            target.unlink()
            print(f"removed stale {name} (not part of the backup)")


def build_parser():
    p = argparse.ArgumentParser(prog="qoder-migrate", description=__doc__.splitlines()[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="examples:\n"
                                       "  qoder_migrate.py detect\n"
                                       "  qoder_migrate.py dry   --from qoder-cn --to qoder\n"
                                       "  qoder_migrate.py apply --from qoder-cn --to qoder --with-memory\n"
                                       "  qoder_migrate.py restore --from-backup ~/qoder-migrate-work/backup-... --to qoder\n"
                                       "\nOnly mode apply writes to a live store, and it refuses to run while the target\n"
                                       "app is still open. dry reports the file copies it would make instead of\n"
                                       "making them; pass --also-copy-files to perform them early.")
    p.add_argument("mode", nargs="?", default="dry",
                   choices=["detect", "dry", "apply", "restore", "memory"])
    p.add_argument("--from", dest="from_", default="qoder-cn", metavar="INSTALL",
                   help="source: product key or a directory holding main.sqlite (default qoder-cn)")
    p.add_argument("--to", dest="to", default="qoder", metavar="INSTALL",
                   help="target: product key or directory (default qoder)")
    p.add_argument("--workdir", default=str(Path.home() / "qoder-migrate-work"),
                   help="where snapshots and backups go (default ~/qoder-migrate-work)")
    p.add_argument("--session", help="only these session ids, comma separated")
    p.add_argument("--title-match", metavar="TEXT", help="only sessions whose title contains TEXT")
    p.add_argument("--limit", type=int, help="cap the number of sessions")
    p.add_argument("--include-deleted", action="store_true", help="also bring back soft-deleted sessions")
    p.add_argument("--keep-missing-cwd", action="store_true",
                   help="import sessions whose working directory no longer exists")
    p.add_argument("--model", help="rewrite the model id of imported sessions "
                                   "(BYOK ids usually do not exist in the other product)")
    p.add_argument("--workspaces", choices=["remap", "copy", "skip"], default="remap",
                   help="remap: reuse a target workspace that already knows the path (default)")
    p.add_argument("--include-table", action="append", metavar="TABLE",
                   help="force a table into the closure (repeatable)")
    p.add_argument("--exclude-table", action="append", metavar="TABLE",
                   help="keep a table out of the closure, and keep its row id (repeatable)")
    p.add_argument("--no-transcripts", action="store_true", help="skip ~/.<product>/projects artifacts")
    p.add_argument("--no-assets", action="store_true", help=f"skip {ASSET_DIR_NAME} files")
    p.add_argument("--with-memory", action="store_true", help="also merge the memory directories")
    p.add_argument("--also-copy-files", action="store_true",
                   help="in dry mode, really perform the additive file copies instead of only counting them")
    p.add_argument("--report", metavar="FILE", help="write a JSON report")
    p.add_argument("--from-backup", metavar="DIR", help="restore: backup directory made by apply")
    p.add_argument("--force", action="store_true", help="ignore the running-app guard")
    p.add_argument("-v", "--verbose", action="store_true", help="print the table closure")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    if sqlite3.sqlite_version_info < MIN_SQLITE and not args.force:
        die(f"this interpreter's SQLite is {sqlite3.sqlite_version}; the target schema needs "
            f"{MIN_SQLITE[0]}.{MIN_SQLITE[1]}+. Re-run with a newer python "
            f"(python3 -c 'import sqlite3;print(sqlite3.sqlite_version)')")
    if args.mode == "detect":
        return do_detect(args)
    if args.mode == "restore":
        return do_restore(args)
    if args.mode == "memory":
        src, dst = Install(args.from_, "from"), Install(args.to, "to")
        moved = merge_memory(src.home, dst.home)
        print(f"{len(moved)} memory files/updates")
        for m in moved:
            print(f"  {m}")
        return 0
    if args.mode == "apply":
        print("!! writing the live target database (a backup is taken first)")
    do_merge(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
