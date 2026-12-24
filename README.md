# qoder-migrate

English | [简体中文](README.zh-CN.md)

Move chat history between two **Qoder Desktop** installs — for example from
`Qoder CN` to the international `Qoder`, or back.

Qoder keeps a separate account and data store per product, and there is no import path
between them: the built-in importer targets Qoder IDE, QoderWork, Codex, Cursor and Kiro,
never another Qoder Desktop installation. This tool merges one installation's
conversations into another's SQLite store directly, so the sessions show up in the target
app's sidebar, with their messages, file-change history, attachments and search index.

```
python3 qoder_migrate.py detect
python3 qoder_migrate.py dry   --from qoder-cn --to qoder
python3 qoder_migrate.py apply --from qoder-cn --to qoder --with-memory
```

## Requirements

* Python 3.9+ with **SQLite >= 3.45** — check with
  `python3 -c "import sqlite3;print(sqlite3.sqlite_version)"`. Older system builds
  (e.g. macOS' `/usr/bin/python3`) cannot parse `contentless_delete=1` in the target
  schema; use a Homebrew/pyenv/python.org interpreter.
* No third-party packages.
* The **target** app must be fully quit for `apply`. The source may stay running.

## How it works

1. The source `main.sqlite` is read through an online backup, so the snapshot is
   consistent even while that app is open.
2. A table closure is derived from the schema at runtime, not from a hard-coded list:
   `chat_sessions`, every `chat_*` / `turn_file_*` table that carries a `session_id`,
   everything with a foreign key into that set, and the parents those rows reference
   (attachment assets, change sets, …). Only conversation tables are ever read —
   credentials, BYOK keys, accounts, marketplace state and app settings are out of scope
   by construction.
3. Rows are inserted parents-first, `insert or ignore`, so a re-run is a no-op.
4. **Row ids are re-assigned.** A single-column `INTEGER PRIMARY KEY` is SQLite's rowid:
   positional, not meaningful, and guaranteed to collide with rows the target already
   owns. Imported search segments get fresh rowids and any child column that stored the
   old value is translated at insert time.
5. **Search stays the app's job.** Inserting a segment fires Qoder's own trigger, which
   queues it for the incremental indexer, so the trigram FTS index rebuilds itself on the
   next launch. If a build has no such trigger the tool writes the index rows itself.
6. `workspaces` are matched by root path: if the target already has a workspace for that
   directory, its sessions are attached to it instead of creating a duplicate entry.
7. Files follow the rows: the SDK transcripts under `~/.qoder*/projects/<slug>/`, and the
   attachment blobs under `…/chat-attachment-assets/`. Both copies never overwrite.
8. `--with-memory` merges the memory directories (global and per-project), copying topic
   files the target lacks and appending the `MEMORY.md` index lines that reference them.

## Safety model

* `dry` is the default and only ever writes under `--workdir`; the live databases and
  files stay untouched (it reports the file copies it *would* make — add
  `--also-copy-files` to perform them early).
* `apply` refuses to run while the target app is open, and copies `main.sqlite`,
  `main.sqlite-shm` and `main.sqlite-wal` to `<workdir>/backup-<timestamp>/` first.
* Undo with: `python3 qoder_migrate.py restore --from-backup <that dir> --to qoder`
  (it also removes a stale `-wal` that does not belong to the restored database).
* Everything printed on a run can be captured as JSON with `--report run.json`, including
  per-session message counts compared against the source and any skipped table.

## What you should know before you run it

* **Model ids rarely survive a product switch.** A session pointing at
  `byok:magpie/some-provider%2Fmodel` refers to a bring-your-own-key entry configured in
  the other app. Imported sessions keep the id; reselect a model when you open one, or
  normalise them on the way in with `--model <id>`.
* **Old message text still names the source paths** (`~/.qoder-cn/...`, absolute file
  paths from that machine). History renders fine; a *new* turn in an imported session runs
  in the recorded working directory.
* **Keep the source installation around.** Attachment assets and transcripts are copied,
  but if you delete the source before `apply` you cannot re-run a missed piece.
* Sessions whose working directory no longer exists are skipped with a message; pass
  `--keep-missing-cwd` to import them anyway.
* Soft-deleted sessions stay deleted (`--include-deleted` to bring them back).
* This is a single-machine, same-user tool: it moves rows between two stores on one disk.
  It is not a backup format, and a Qoder upgrade that renames a column will make the tool
  skip that table with a `column lists differ` warning rather than guess.

## Flags

| Flag | Meaning |
| --- | --- |
| `--from` / `--to` | product key (`qoder`, `qoder-cn`) or a directory holding `main.sqlite` |
| `--workdir` | where snapshots and backups go (default `~/qoder-migrate-work`) |
| `--session` / `--title-match` / `--limit` | select which sessions to move |
| `--include-deleted` / `--keep-missing-cwd` | relax the two default exclusions |
| `--model` | rewrite the model id of imported sessions |
| `--workspaces remap\|copy\|skip` | how to attach sessions to target workspaces (default `remap`) |
| `--include-table` / `--exclude-table` | adjust the table closure |
| `--no-transcripts` / `--no-assets` / `--with-memory` / `--also-copy-files` | file handling |
| `--report FILE` | JSON report |
| `--force` | ignore the running-app guard (expect the open app to overwrite the merge) |

## Tests

`tests/selfcheck.py` builds two throwaway installs from `tests/chat-schema.sql` (rowless
DDL, no one's history) and asserts the whole contract: closure contents, rowid
re-assignment without collisions, workspace remap, the indexer queue, credential tables
left alone, idempotency, and backup + restore.

```
python3 tests/selfcheck.py
```

`tests/extract-schema.py <main.sqlite>` prints the conversation DDL of an installation —
use it to refresh the fixture after a Qoder upgrade, or to see what two builds diverged on
when a table is skipped.

## Documentation in other languages

[简体中文](README.zh-CN.md)

## Licence

MIT
