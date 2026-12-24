#!/usr/bin/env python3
"""End-to-end self check: build two throwaway Qoder-shaped stores from chat-schema.sql,
run the migrator between them, and assert what actually landed.

    python3 tests/selfcheck.py

No real installation is read or written; everything happens under a temp directory.
"""

import json
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "qoder_migrate.py"
SCHEMA = (HERE / "chat-schema.sql").read_text()

FAILURES = []


def check(cond, what):
    print(f"  {'ok  ' if cond else 'FAIL'} {what}")
    if not cond:
        FAILURES.append(what)


def seed(path, side, root_dir):
    path.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path / "main.sqlite")
    con.executescript(SCHEMA)
    con.execute("insert into chat_session_search_index_state(singleton, usable) values (1, 1)")
    # a table the migrator must never look at
    con.execute("create table byok_model_credentials (profile_id text primary key, secret text)")
    con.execute("insert into byok_model_credentials values ('p1', 'hunter2')")
    ws = str(root_dir / ("proj-a" if side == "src" else "proj-b"))
    (root_dir / ("proj-a" if side == "src" else "proj-b")).mkdir(exist_ok=True)

    if side == "src":
        ws_a, ws_b = "ws-aaaa", "ws-bbbb"
        for wid, name, root in ((ws_a, "proj-a", root_dir / "proj-a"), (ws_b, "proj-b", root_dir / "proj-b")):
            con.execute("insert into workspaces (workspace_id, name, workspace_source, root_paths_json, "
                        "created_at, updated_at) values (?,?,?,?,1,1)",
                        (wid, name, "local", json.dumps([str(root)])))
        for sid, wsid, cwd, deleted in (("s-1", ws_a, str(root_dir / "proj-a"), None),
                                        ("s-2", ws_b, str(root_dir / "proj-b"), None),
                                        ("s-3", ws_a, str(root_dir / "proj-a"), 1700000000)):
            con.execute("insert into chat_sessions (session_id, workspace_id, title, cwd, model, created_at, "
                        "updated_at, deleted_at) values (?,?,?,?,?,1,1,?)",
                        (sid, wsid, f"session {sid}", cwd, "byok:some/provider%2Fmodel", deleted))
        rows = [("s-1", "m-1", 1), ("s-1", "m-2", 2), ("s-1", "m-3", 3), ("s-2", "m-4", 1), ("s-3", "m-5", 1)]
        for sid, mid, seq in rows:
            con.execute("insert into chat_session_messages (session_id, message_id, sequence, payload_json, "
                        "source, created_at, updated_at) values (?,?,?,?,?,1,1)",
                        (sid, mid, seq, json.dumps({"role": "user", "text": f"hello from {mid}"}), "host"))
            con.execute("insert into chat_session_search_segments (session_id, message_id, turn_id, sequence, "
                        "position, segment_id, text, normalized_text) values (?,?,?,?,?,?,?,?)",
                        (sid, mid, f"t-{mid}", seq, 0, f"seg-{mid}", f"hello from {mid}", f"hello from {mid}"))
        con.execute("insert into chat_attachment_assets (asset_id, file_name, mime_type, byte_length, created_at) "
                    "values ('asset-1', 'a.png', 'image/png', 10, 1)")
        con.execute("insert into chat_message_attachment_assets (session_id, message_id, attachment_id, asset_id, "
                    "created_at) values ('s-1', 'm-1', 'att-1', 'asset-1', 1)")
        con.execute("insert into turn_file_change_sets (change_set_id, session_id, turn_id, "
                    "checkpoint_user_message_id, assistant_message_id, execution_target_json, roots_json, "
                    "completion, coverage, ordinal, created_at) values "
                    "('cs-1', 's-1', 't-m-1', 'm-1', 'm-2', '{}', '[]', 'completed', 'complete', 1, 1)")
        con.execute("insert into turn_file_change_files (change_set_id, root_id, root_label, path, display_path, "
                    "operation, source_tools_json, rewind_tracked, review_available) values "
                    "('cs-1', 'r-1', 'a', 'x.py', 'x.py', 'modify', '[]', 0, 1)")
        con.execute("insert into turn_file_change_patches (change_set_id, root_id, path, format, compression, "
                    "content, compressed_bytes, uncompressed_bytes, patch_sha256) values "
                    "('cs-1', 'r-1', 'x.py', 'unified-v1', 'deflate-raw', x'616263', 3, 3, 'sha')")
        # insert-or-replace because the history trigger already bumped this row
        con.execute("insert or replace into chat_session_history_revisions (session_id, revision) "
                    "values ('s-1', 42)")
        con.execute("insert into chat_session_context_usage (session_id, snapshot_json, updated_at) "
                    "values ('s-1', '{}', 1)")
    else:
        ws_own = "ws-target"
        con.execute("insert into workspaces (workspace_id, name, workspace_source, root_paths_json, created_at, "
                    "updated_at) values (?,?,?,?,1,1)",
                    (ws_own, "proj-b", "local", json.dumps([str(root_dir / "proj-b")])))
        con.execute("insert into chat_sessions (session_id, workspace_id, title, cwd, model, created_at, updated_at) "
                    "values ('own-1', ?, 'target session', ?, 'gpt', 1, 1)", (ws_own, str(root_dir / "proj-b")))
        con.execute("insert into chat_session_messages (session_id, message_id, sequence, payload_json, source, "
                    "created_at, updated_at) values ('own-1', 'om-1', 1, '{}', 'host', 1, 1)")
        # deliberately the same row ids the source uses, to prove they get re-assigned
        for i in (1, 2):
            con.execute("insert into chat_session_search_segments (session_id, message_id, turn_id, sequence, "
                        "position, segment_id, text, normalized_text) values "
                        "('own-1', 'om-1', 't-o', ?, ?, ?, ?, ?)", (i, i, f"own-{i}", f"own {i}", f"own {i}"))
    con.commit()
    con.close()


def run(mode, workdir, *extra):
    cmd = [sys.executable, str(TOOL), mode, *extra, "--force", "--report", str(Path(workdir) / "report.json")]
    out = subprocess.run(cmd, capture_output=True, text=True)
    report = Path(workdir) / "report.json"
    return out, json.loads(report.read_text()) if out.returncode == 0 and report.exists() else {}


def main():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "cwd"
        root.mkdir()
        src = Path(td) / "src-store"
        dst = Path(td) / "dst-store"
        seed(src, "src", root)
        seed(dst, "dst", root)
        (src / "chat-attachment-assets").mkdir()
        (src / "chat-attachment-assets" / "asset-1").write_bytes(b"pretend png")

        print("dry run")
        proc, report = run("dry", td, "--from", str(src), "--to", str(dst),
                           "--workdir", str(Path(td) / "work1"))
        check(proc.returncode == 0, f"dry exits 0 ({proc.stderr.strip()[:120]})")
        check("session s-3" not in proc.stdout, "soft-deleted session not selected")
        check(report.get("mismatches") == 0, "dry reports no mismatches")
        live = sqlite3.connect(dst / "main.sqlite")
        check(live.execute("select count(*) from chat_sessions").fetchone()[0] == 1,
              "dry wrote nothing into the live target")
        live.close()

        print("apply")
        proc, report = run("apply", td, "--from", str(src), "--to", str(dst),
                           "--workdir", str(Path(td) / "work2"), "--model", "claude-x")
        check(proc.returncode == 0, f"apply exits 0 ({proc.stderr.strip()[:120]})")
        db = sqlite3.connect(dst / "main.sqlite")
        one = lambda s, *a: db.execute(s, a).fetchone()[0]

        check(one("select count(*) from chat_sessions where deleted_at is null") == 3,
              "two imported sessions plus the target's own")
        check(one("select count(*) from chat_session_messages") == 5,
              "four imported messages (the deleted session stays out) plus the target's own")
        check(one("select count(*) from chat_sessions where session_id='s-1' and model='claude-x'") == 1,
              "--model rewrote the model id")
        check(one("select count(*) from chat_sessions where session_id='s-2' and workspace_id='ws-target'") == 1,
              "workspace reused where the target already knows the path")
        check(one("select count(*) from workspaces where workspace_id='ws-aaaa'") == 1,
              "unmatched workspace copied across")

        seg_ids = [r[0] for r in db.execute(
            "select row_id from chat_session_search_segments where session_id in ('s-1','s-2')")]
        own = [r[0] for r in db.execute("select row_id from chat_session_search_segments where session_id='own-1'")]
        check(len(seg_ids) == 4, f"all imported segments present ({len(seg_ids)})")
        check(not set(seg_ids) & set(own), "imported row ids did not collide with existing ones")
        check(one("select count(*) from chat_session_search_segments s join chat_session_messages m "
                  "on m.session_id=s.session_id and m.message_id=s.message_id where s.session_id like 's-%'") == 4,
              "segment -> message foreign keys still resolve")
        check(one("select count(*) from chat_session_search_pending where row_id in "
                  "(select row_id from chat_session_search_segments where session_id in ('s-1','s-2'))") == 4,
              "imported segments queued for the app's own search indexer")
        check(one("select count(*) from chat_session_history_revisions where session_id='s-1' and revision=42") == 1,
              "source revision overwrote the trigger-computed value")
        check(one("select count(*) from chat_attachment_assets") == 1,
              "parent rows reached through a foreign key came along")
        check(one("select count(*) from chat_message_attachment_assets") == 1, "attachment link copied")
        check(one("select count(*) from turn_file_change_files") == 1, "grandchild rows followed the chain")
        check(one("select count(*) from turn_file_change_patches") == 1, "patch blobs copied")
        check(one("select count(*) from byok_model_credentials") == 1,
              "credential table untouched")
        check(db.execute("pragma integrity_check").fetchone()[0] == "ok", "integrity check ok")
        db.close()

        print("idempotency")
        proc, report = run("apply", td, "--from", str(src), "--to", str(dst),
                           "--workdir", str(Path(td) / "work3"))
        db = sqlite3.connect(dst / "main.sqlite")
        check(db.execute("select count(*) from chat_session_messages").fetchone()[0] == 5,
              "re-running adds nothing")
        check(report.get("mismatches") == 0, "second run reports no mismatches")
        db.close()

        print("backup / restore")
        backups = sorted((Path(td) / "work2").glob("backup-*"))
        check(bool(backups), "apply left a backup directory")
        r = subprocess.run([sys.executable, str(TOOL), "restore", "--from-backup", str(backups[0]),
                            "--to", str(dst), "--force"], capture_output=True, text=True)
        db = sqlite3.connect(dst / "main.sqlite")
        check(r.returncode == 0, f"restore exits 0 ({r.stderr.strip()[:120]})")
        check(db.execute("select count(*) from chat_sessions").fetchone()[0] == 1,
              "restore put the target back to its pre-merge state")
        db.close()

    print()
    if FAILURES:
        print(f"{len(FAILURES)} check(s) failed:")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
