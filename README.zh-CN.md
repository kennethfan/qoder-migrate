# qoder-migrate

[English](README.md) | 简体中文

在两个 **Qoder Desktop** 安装之间搬运会话历史 —— 比如从 `Qoder CN` 搬到国际版 `Qoder`，或者反过来。

Qoder 每个产品都独立维护账户与数据存储，两者之间没有导入通道：内置导入器只支持 Qoder IDE、QoderWork、Codex、Cursor 和 Kiro，从不支持另一个 Qoder Desktop 安装。本工具直接把一个安装里的会话合并进另一个安装的 SQLite 存储，因此这些会话会出现在目标应用的侧栏里，连同消息、文件改动历史、附件与搜索索引。

```
python3 qoder_migrate.py detect
python3 qoder_migrate.py dry   --from qoder-cn --to qoder
python3 qoder_migrate.py apply --from qoder-cn --to qoder --with-memory
```

## 环境要求

* Python 3.9+，且 **SQLite >= 3.45** —— 用 `python3 -c "import sqlite3;print(sqlite3.sqlite_version)"` 确认。
  较旧的系统自带版本（例如 macOS 的 `/usr/bin/python3`）无法解析目标库 schema 中的
  `contentless_delete=1`；请改用 Homebrew / pyenv / python.org 安装的解释器。
* 无第三方依赖。
* `apply` 时**目标**应用必须完全退出；源端可以保持运行。

## 工作原理

1. 源端 `main.sqlite` 通过 SQLite 在线备份 API 读取，因此即使该应用开着，快照也是一致的。
2. 表集合按运行时 schema 推导，而不是写死一份清单：`chat_sessions`、所有带 `session_id` 列的
   `chat_*` / `turn_file_*` 表、所有外键指向该集合的表，以及这些行所引用的父表
   （附件资产、change set 等）。只有会话相关表会被读取 —— 凭据、BYOK 密钥、账号、
   应用市场状态和设置从结构上就不在读取范围内。
3. 行按父表先于子表的顺序插入，使用 `insert or ignore`，因此重复执行是幂等的。
4. **row id 会被重新分配。** 单列 `INTEGER PRIMARY KEY` 就是 SQLite 的 rowid：它是位置性的、
   不携带语义，而且必然与目标库已有的行冲突。导入的搜索分段会拿到新 rowid，任何保存了旧值的
   子表列都会在插入时被换算成新值。
5. **搜索索引留给应用自己做。** 插入分段会触发 Qoder 自己的触发器，把该分段排进增量索引队列，
   下次启动时三元组 FTS 索引会自动重建。如果某个版本没有这个触发器，工具会自己写入索引行。
6. `workspaces` 按根路径匹配：如果目标端已有指向该目录的 workspace，会话会挂到它上面，
   而不是再建一条重复记录。
7. 文件跟着数据走：`~/.qoder*/projects/<slug>/` 下的 SDK transcript，以及
   `…/chat-attachment-assets/` 下的附件 blob，两处复制都不覆盖已有文件。
8. `--with-memory` 合并记忆目录（全局与按项目）：复制目标端缺少的主题文件，并把索引它们的那几行
   追加到 `MEMORY.md`。

## 安全模型

* 默认是 `dry`（演练），只往 `--workdir` 写快照；线上数据库和文件一概不动（演练会列出它*将要*
  复制的文件 —— 想提前复制可加 `--also-copy-files`）。
* `apply` 在目标应用运行中会拒绝执行，并且先把 `main.sqlite`、`main.sqlite-shm` 和
  `main.sqlite-wal` 复制到 `<workdir>/backup-<时间戳>/`。
* 回滚：`python3 qoder_migrate.py restore --from-backup <那个目录> --to qoder`
  （同时会删掉不属于这份恢复数据的陈旧 `-wal`）。
* 任何一次运行的输出都可以用 `--report run.json` 存成 JSON，包含逐会话消息数（与源端比对）
  以及所有被跳过的表。

## 运行前须知

* **模型 id 跨产品基本对不上。** 指向 `byok:magpie/some-provider%2Fmodel` 的会话引用的是另一个
  应用里配置的 BYOK 条目。导入的会话保留原 id；打开时重新选模型即可，也可以在导入时用
  `--model <id>` 统一改写。
* **旧消息正文里仍会出现源端路径**（`~/.qoder-cn/...`、那台机器上的绝对路径）。看历史没问题，
  但在导入会话里*新发*一轮时，运行的工作目录仍是当时记录的那个。
* **保留源端安装。** 附件资产和 transcript 是复制过来的，但如果在 `apply` 之前就删掉了源端，
  漏掉的部分无法补跑。
* 工作目录已不存在的会话会带提示跳过；加 `--keep-missing-cwd` 可以强行导入。
* 软删除的会话保持删除状态（加 `--include-deleted` 才带过来）。
* 这是单机同用户的工具：在一张盘的存储之间搬行。它不是备份格式；如果 Qoder 升级改了列名，
  工具会对该表报一条 `column lists differ` 警告并跳过，而不是去猜。

## 参数

| 参数 | 含义 |
| --- | --- |
| `--from` / `--to` | 产品键（`qoder`、`qoder-cn`）或包含 `main.sqlite` 的目录 |
| `--workdir` | 快照与备份的存放目录（默认 `~/qoder-migrate-work`） |
| `--session` / `--title-match` / `--limit` | 选择要搬运哪些会话 |
| `--include-deleted` / `--keep-missing-cwd` | 解除上述两条默认排除 |
| `--model` | 改写导入会话的模型 id |
| `--workspaces remap\|copy\|skip` | 会话如何挂到目标 workspace（默认 `remap`） |
| `--include-table` / `--exclude-table` | 调整参与的表集合 |
| `--no-transcripts` / `--no-assets` / `--with-memory` / `--also-copy-files` | 文件处理 |
| `--report FILE` | JSON 报告 |
| `--force` | 忽略「目标应用正在运行」的保护（此时打开着的应用会覆盖合并结果） |

## 测试

`tests/selfcheck.py` 用 `tests/chat-schema.sql`（只有 DDL、没有任何人的历史）搭出两个临时安装，
并断言整套契约：表集合内容、rowid 重分配不冲突、workspace 复用、索引队列、凭据类表不受影响、
幂等性，以及备份与恢复。

```
python3 tests/selfcheck.py
```

`tests/extract-schema.py <main.sqlite>` 打印某个安装的会话相关 DDL —— Qoder 升级后用它刷新
fixture，或者在某个表被跳过时用它看两个版本到底在哪列上分了叉。

## 许可

MIT
