# dms-sql-query

A shareable Codex skill for turning repository logic into safe read-only Archery or DMS SQL queries.

## What It Does

- Asks the user whether the target environment is `daily` or `online`
- Infers likely databases from Java, Spring, and MyBatis repository config
- Resolves Archery instances and databases
- Runs `EXPLAIN` before normal `SELECT` queries to detect obvious risk
- Executes read-only SQL through Archery
- Rejects write SQL and multi-statement input
- Applies a default `limit` automatically for normal queries
- Caps query row limits at `5000`

## Install

1. Copy the `dms-sql-query` folder into `~/.codex/skills/`
2. Restart Codex if it is already running
3. Optional: export credentials before use

```bash
export DMS_USERNAME='your_account'
export DMS_PASSWORD='your_password'
export DMS_BASE_URL='https://dms.webuyops.com/sqlquery'
```

If `DMS_USERNAME` or `DMS_PASSWORD` is missing, Codex should ask the user to provide them for the current run.

## Trigger Examples

- `帮我查一下主播线索昨天创建的数据`
- `去 DMS 查下这个 SQL`
- `根据代码逻辑生成 SQL 并查结果`
- `排查这个问题时如果需要请直接查库`

## Behavior Rules

- Read-only only: `SELECT`, `SHOW`, `EXPLAIN`
- Every new query task should confirm `daily` or `online`
- Prefer environment-matching config such as `application-daily_xh.properties`
- Prefer `xh` or `tx` platform prefixes when present
- If database can be inferred but instance cannot, ask the user for the instance
- If login fails, tell the user the account or password is incorrect or expired
- For `SELECT`, run `EXPLAIN` first and warn on full scan, no index, filesort, temporary table, or large row scans
- Medium and high `EXPLAIN` risks stop execution by default; use `--allow-risk` to continue
- Query row limits should not exceed `5000`

## Included Scripts

- `scripts/login_archery.py`
- `scripts/infer_db_target.py`
- `scripts/run_archery_query.py`

## Example Commands

```bash
python3 ~/.codex/skills/dms-sql-query/scripts/run_archery_query.py \
  --instance-name awsxh-sgp-daily-mysql \
  --db-name crm \
  --sql "select id, gmt_create from crm_anchor_leads order by id desc limit 100"
```

```bash
python3 ~/.codex/skills/dms-sql-query/scripts/run_archery_query.py \
  --instance-name awsxh-sgp-daily-mysql \
  --db-name crm \
  --sql "select * from crm_anchor_leads limit 6000"
```

The second example will be capped to `5000`. If `EXPLAIN` reports medium or high risk, the command returns a warning until `--allow-risk` is added.

## Notes

- This package does not include any account or password.
- The current implementation supports normal login and verify-only 2FA.
- First-time 2FA setup is not automated.
