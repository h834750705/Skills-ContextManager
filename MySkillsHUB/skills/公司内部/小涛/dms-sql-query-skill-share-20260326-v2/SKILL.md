---
name: dms-sql-query
description: Use when the user asks to query SQL results from a DMS platform, or when code investigation needs database evidence and the repository uses Java/Spring/MyBatis style datasource configuration.
---

# DMS SQL Query

## Overview

Use this skill to turn repository logic into a safe read-only DMS query workflow.

Keep reasoning in the session. Use the bundled scripts only for deterministic steps such as Archery login, instance lookup, database lookup, and query execution.

## When To Use

- The user explicitly asks to "查询 sql 结果", "去 DMS 查", or similar.
- The user asks for business data such as "查主播线索", "查昨天创建的数据", or "帮我看库里有没有".
- You are debugging or verifying behavior and need database evidence.
- The repo appears to use Spring, MyBatis, mapper XML, or JDBC datasource config.

Do not use this skill for write operations. This skill is read-only by design.

## Workflow

1. Confirm the request actually needs database evidence.
2. Ask the user which environment to use before querying:
   - usually `daily` or `online`
   - if relevant, also accept `gray`
   - do this for each new query task unless the user already answered in the current thread
3. Check `DMS_USERNAME` and `DMS_PASSWORD` in the local environment.
4. If either is missing, tell the user to provide the account and password for this run.
5. If login fails, tell the user the DMS account or password is incorrect or expired.
6. Read [archery-login-and-query.md](./references/archery-login-and-query.md) before calling the scripts.
7. Read [sql-safety-rules.md](./references/sql-safety-rules.md) before generating or executing SQL.
8. Read [repository-inference.md](./references/repository-inference.md) when you need to infer a likely database from code or config.
9. Inspect the repository with `rg` and file reads to understand:
   - mapper XML conditions
   - query object fields
   - service-layer filters
   - datasource config and JDBC URLs
10. When searching config files, prefer environment-matching files first, for example:
   - `application-daily_xh.properties`
   - `application-online_xh.properties`
   - `application-daily_tx.properties`
11. If the project uses platform prefixes, prefer `xh` or `tx` variants before other suffixes unless the user says otherwise.
12. For `daily`, prefer files whose JDBC host looks like a daily host, for example `xhdaily-*` or `awsxh-daily-*`.
13. Generate the SQL in-session.
14. Default to a read-only summary query first, such as `count(*)`, then run a bounded detail query with explicit columns if needed.
15. For `SELECT`, run `EXPLAIN` first when possible.
16. If `EXPLAIN` shows full table scan, no usable index, `Using filesort`, `Using temporary`, or very high scanned rows, warn the user first and only continue after confirmation.
17. Use `scripts/infer_db_target.py` when you want help extracting likely databases from repository config or from explicit `db.table` qualifiers in SQL.
18. Use `scripts/run_archery_query.py` to execute the final SQL.
19. If the instance cannot be inferred, ask the user to provide the instance directly.
20. If the database is still ambiguous after inference, ask the user which one to use.
21. Return:
   - the conclusion first
   - the SQL second
   - the result summary third
   - any inference assumptions explicitly marked

## Interaction Rules

- Ask `daily` or `online` first for each new query task.
- If there is no account or password, ask the user to provide them.
- If the provided account or password is wrong or expired, say so directly and stop.
- Do not hard-code a single project such as `crm-hyk`; infer from repo and SQL.
- If the user gives `库.表`, prefer that database directly.
- If the result set is large, summarize it instead of dumping everything.
- Normal query row limits should not exceed `5000`.
- If `EXPLAIN` reports medium or high risk, warn first and only continue after explicit confirmation.

## Script Usage

- Login check:
  - `python3 ~/.codex/skills/dms-sql-query/scripts/login_archery.py`
  - `python3 ~/.codex/skills/dms-sql-query/scripts/login_archery.py --otp 123456`
- Repository inference:
  - `python3 ~/.codex/skills/dms-sql-query/scripts/infer_db_target.py --repo /path/to/repo --env daily --sql "select ..."`
  - `python3 ~/.codex/skills/dms-sql-query/scripts/infer_db_target.py --repo /path/to/repo --env online --platform-prefix xh --sql "select ..."`
- Query execution:
  - `python3 ~/.codex/skills/dms-sql-query/scripts/run_archery_query.py --sql "select ..."`
  - `python3 ~/.codex/skills/dms-sql-query/scripts/run_archery_query.py --sql-file /tmp/query.sql --db-name crm`
  - `python3 ~/.codex/skills/dms-sql-query/scripts/run_archery_query.py --sql "select * from crm.user" --db-name crm --otp 123456`
  - `python3 ~/.codex/skills/dms-sql-query/scripts/run_archery_query.py --sql "select * from crm.user limit 6000" --db-name crm`
  - `python3 ~/.codex/skills/dms-sql-query/scripts/run_archery_query.py --sql "select * from crm_anchor_leads where ..." --db-name crm --allow-risk`

## Guardrails

- Only `SELECT`, `SHOW`, and `EXPLAIN` are allowed.
- Multi-statement SQL is rejected.
- Default query limit is applied automatically unless the query is `EXPLAIN`.
- Query row limits are capped at `5000`.
- Simple terminal `LIMIT` clauses above `5000` are rewritten down to `5000`.
- For `SELECT`, the script runs `EXPLAIN` first and returns medium or high risk warnings before executing unless `--allow-risk` is set.
- For simple single-table `SELECT *`, the script tries to expand `*` to explicit columns.
- If the query references an explicit `db.table`, prefer that database name.
- The entry URL may be `https://dms.webuyops.com/sqlquery/`, but the deployment may actually require root endpoints under `https://dms.webuyops.com`. Let the script handle fallback.
- If the user asks for a write query, refuse and explain that this skill is read-only.
- The script can complete verify-only Archery 2FA when you provide an OTP. It does not support first-time 2FA setup.
