# Repository Inference

## Goal

Infer likely target databases from common Java/Spring/MyBatis repositories without hard-coding one project.

## Preferred Evidence

1. Explicit `db_name.table_name` usage inside the SQL.
2. JDBC URLs in environment-matching config files first:
   - `application-daily_xh.properties`
   - `application-online_xh.properties`
   - `application-daily_tx.properties`
   - similar `gray` variants if the user picked gray
3. JDBC URLs in other common config files:
   - `application*.properties`
   - `application*.yml`
   - `application*.yaml`
   - `bootstrap*.properties`
   - `bootstrap*.yml`
   - `bootstrap*.yaml`
4. Datasource property names such as:
   - `spring.datasource.url`
   - `*.database.url`
   - `datasource.*.url`
5. Mapper XML or directory names that hint at a datasource split.

## How To Use

- Scan the repo for JDBC URLs and datasource property names.
- Ask the user which environment to use before querying, usually `daily` or `online`.
- Prefer environment-specific files that match that answer.
- If multiple platform suffixes exist, prefer `xh` or `tx` unless the user says otherwise.
- Extract database names from those URLs.
- Prefer an explicit database named in the SQL itself.
- If the database is inferred but the instance is not, ask the user for the instance or let the query script search accessible instances.
- If more than one database candidate remains, pass the candidates to the user.

## Limits

- Repository config can usually infer databases, not guaranteed Archery instance names.
- Instance resolution may require querying Archery for accessible instances and their database lists.
