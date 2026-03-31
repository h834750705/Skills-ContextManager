# SQL Safety Rules

## Allowed Statements

- `SELECT`
- `SHOW`
- `EXPLAIN`

## Forbidden Statements

- `INSERT`
- `UPDATE`
- `DELETE`
- `REPLACE`
- `MERGE`
- `ALTER`
- `DROP`
- `TRUNCATE`
- `CREATE`
- `RENAME`
- `GRANT`
- `REVOKE`
- `CALL`

## Enforcement

- Reject multi-statement input.
- Strip comments before checking the statement type.
- Apply a default limit for normal queries.
- Do not force a limit onto `EXPLAIN`.
- Try to expand simple single-table `SELECT *` queries into explicit column lists.
- If the query is too ambiguous to choose an instance or database safely, ask the user.

## Result Handling

- Summarize large result sets instead of dumping them into the answer.
- Preserve the exact SQL used in the answer so the user can audit it.
