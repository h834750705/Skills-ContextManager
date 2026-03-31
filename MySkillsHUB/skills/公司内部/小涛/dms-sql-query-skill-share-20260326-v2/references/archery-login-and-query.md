# Archery Login And Query

## Platform

- Entry URL often shown to users: `https://dms.webuyops.com/sqlquery/`
- Runtime API root for this deployment: `https://dms.webuyops.com`
- Product: Archery `v1.9.1`

## Endpoints

- Login page: `/login/`
- Login action: `/authenticate/`
- Accessible instances: `/group/user_all_instances/`
- Instance resources: `/instance/instance_resource/`
- Query execution: `/query/`

## Login Behavior

1. Fetch `/login/` to obtain CSRF cookie and hidden token.
2. `POST /authenticate/` with:
   - `username`
   - `password`
3. Send `X-CSRFToken` and `Referer`.
4. Successful login returns JSON with `status == 0`.
5. If `data` is not null, Archery expects 2FA. Stop and tell the user interactive 2FA is required.
6. For `verify_only` 2FA, the script can:
   - set the temporary `sessionid` cookie from the returned session key
   - load `/login/2fa/`
   - submit OTP to `/api/v1/user/2fa/verify/`
7. First-time `verify_config` 2FA setup is not automated in this skill.

## Query Behavior

`POST /query/` parameters:

- `instance_name`
- `db_name`
- `schema_name` optional
- `tb_name` optional
- `sql_content`
- `limit_num`

## Instance Discovery

Get accessible instances from:

- `GET /group/user_all_instances/?tag_codes[]=can_read`

Response items include:

- `id`
- `type`
- `db_type`
- `instance_name`

## Database Discovery

Get databases for an instance from:

- `GET /instance/instance_resource/?instance_name=<name>&resource_type=database`

Get columns for simple `SELECT *` expansion from:

- `GET /instance/instance_resource/?instance_name=<name>&db_name=<db>&tb_name=<table>&resource_type=column`

If the database name is known but the instance is not, loop over accessible instances and keep the ones whose database list contains the target database.

## OpenAPI Note

Archery ships `/api/*` endpoints and JWT auth, but the API is gated by `api_user_whitelist` and is not guaranteed to be available for normal users. The skill therefore keeps page-backed endpoints as the default path.

## Environment Practice

- Ask the user whether the query should target `daily` or `online` before starting.
- Use the repository config for that environment to infer the likely database.
- If the instance cannot be inferred from repository config or prior knowledge, ask the user to provide it.
