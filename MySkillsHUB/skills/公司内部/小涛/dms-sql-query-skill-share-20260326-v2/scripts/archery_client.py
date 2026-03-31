#!/usr/bin/env python3
"""Archery DMS client helpers using only the Python standard library."""

from __future__ import annotations

import argparse
import getpass
import http.cookiejar
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple


DEFAULT_BASE_URL = os.environ.get("DMS_BASE_URL", "https://dms.webuyops.com/sqlquery")
MAX_QUERY_LIMIT = 5000
EXPLAIN_ROWS_WARNING_THRESHOLD = 10000
READONLY_PREFIXES = ("select", "show", "explain")
FORBIDDEN_PREFIXES = (
    "insert",
    "update",
    "delete",
    "replace",
    "merge",
    "alter",
    "drop",
    "truncate",
    "create",
    "rename",
    "grant",
    "revoke",
    "call",
)


class ArcheryError(RuntimeError):
    """Raised when Archery login or query actions fail."""


@dataclass
class ArcherySession:
    base_url: str
    opener: urllib.request.OpenerDirector
    cookie_jar: http.cookiejar.CookieJar


def normalize_base_url(base_url: str) -> str:
    return base_url.rstrip("/")


def origin_base_url(base_url: str) -> str:
    parsed = urllib.parse.urlparse(normalize_base_url(base_url))
    return f"{parsed.scheme}://{parsed.netloc}"


def join_url(base_url: str, path: str) -> str:
    return f"{normalize_base_url(base_url)}{path}"


def build_opener() -> Tuple[urllib.request.OpenerDirector, http.cookiejar.CookieJar]:
    cookie_jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(cookie_jar)
    )
    opener.addheaders = [("User-Agent", "codex-dms-sql-query/1.0")]
    return opener, cookie_jar


def _cookie_value(cookie_jar: http.cookiejar.CookieJar, name: str) -> Optional[str]:
    for cookie in cookie_jar:
        if cookie.name == name:
            return cookie.value
    return None


def _set_cookie(
    cookie_jar: http.cookiejar.CookieJar,
    base_url: str,
    name: str,
    value: str,
) -> None:
    parsed = urllib.parse.urlparse(base_url)
    cookie = http.cookiejar.Cookie(
        version=0,
        name=name,
        value=value,
        port=None,
        port_specified=False,
        domain=parsed.hostname or "",
        domain_specified=bool(parsed.hostname),
        domain_initial_dot=False,
        path=parsed.path or "/",
        path_specified=True,
        secure=(parsed.scheme == "https"),
        expires=None,
        discard=True,
        comment=None,
        comment_url=None,
        rest={},
        rfc2109=False,
    )
    cookie_jar.set_cookie(cookie)


def request_text(
    session: ArcherySession,
    method: str,
    path: str,
    data: Optional[Dict[str, object]] = None,
    headers: Optional[Dict[str, str]] = None,
) -> str:
    encoded = None
    request_headers = dict(headers or {})
    if data is not None:
        encoded = urllib.parse.urlencode(data, doseq=True).encode("utf-8")
        request_headers.setdefault(
            "Content-Type", "application/x-www-form-urlencoded; charset=utf-8"
        )
    request = urllib.request.Request(
        join_url(session.base_url, path),
        data=encoded,
        headers=request_headers,
        method=method.upper(),
    )
    with session.opener.open(request, timeout=30) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, errors="replace")


def request_json(
    session: ArcherySession,
    method: str,
    path: str,
    data: Optional[Dict[str, object]] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Dict[str, object]:
    body = request_text(session, method, path, data=data, headers=headers)
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise ArcheryError(f"Archery returned non-JSON response for {path}: {exc}") from exc


def fetch_login_page(session: ArcherySession) -> Tuple[Optional[str], Optional[str]]:
    html = request_text(session, "GET", "/login/")
    csrf_cookie = _cookie_value(session.cookie_jar, "csrftoken")
    token_match = re.search(
        r'name="csrfmiddlewaretoken"\s+value="([^"]+)"', html, re.IGNORECASE
    )
    csrf_form_token = token_match.group(1) if token_match else None
    return csrf_cookie, csrf_form_token


def fetch_twofa_page(session: ArcherySession) -> Dict[str, object]:
    html = request_text(session, "GET", "/login/2fa/")
    verify_mode = ""
    if "启用两步验证" in html or "'verify_config'" in html:
        verify_mode = "verify_config"
    elif "OTP验证码" in html or "'verify_only'" in html:
        verify_mode = "verify_only"

    username_match = re.search(r"engineer:\s*'([^']+)'", html)
    phone_match = re.search(r'<input id="phone" value="([^"]*)"', html)
    auth_type_matches = re.findall(r'value="(totp|sms)"', html)
    auth_types = sorted(set(auth_type_matches))
    return {
        "verify_mode": verify_mode,
        "username": username_match.group(1) if username_match else "",
        "phone": phone_match.group(1) if phone_match else "",
        "auth_types": auth_types,
        "html": html,
    }


def complete_twofa_verify_only(
    session: ArcherySession,
    username: str,
    otp: str,
    auth_type: str = "totp",
    phone: str = "",
) -> None:
    csrf_cookie = _cookie_value(session.cookie_jar, "csrftoken")
    headers = {"Referer": join_url(session.base_url, "/login/2fa/")}
    if csrf_cookie:
        headers["X-CSRFToken"] = csrf_cookie
    payload: Dict[str, object] = {
        "engineer": username,
        "auth_type": auth_type,
        "otp": otp,
    }
    if phone:
        payload["phone"] = phone
    response = request_json(
        session,
        "POST",
        "/api/v1/user/2fa/verify/",
        data=payload,
        headers=headers,
    )
    if response.get("status") != 0:
        raise ArcheryError(str(response.get("msg") or "2FA verification failed."))
    session_id = _cookie_value(session.cookie_jar, "sessionid")
    if not session_id:
        raise ArcheryError("2FA verification succeeded but no logged-in session cookie was issued.")


def login(
    username: Optional[str] = None,
    password: Optional[str] = None,
    base_url: str = DEFAULT_BASE_URL,
    otp: Optional[str] = None,
    otp_callback: Optional[Callable[[Dict[str, object]], str]] = None,
    twofa_type: str = "totp",
    phone: str = "",
) -> ArcherySession:
    def _login_once(target_base_url: str) -> ArcherySession:
        opener, cookie_jar = build_opener()
        session = ArcherySession(base_url=normalize_base_url(target_base_url), opener=opener, cookie_jar=cookie_jar)
        csrf_cookie, csrf_form_token = fetch_login_page(session)
        headers = {"Referer": join_url(session.base_url, "/login/")}
        if csrf_cookie:
            headers["X-CSRFToken"] = csrf_cookie
        payload = {"username": username, "password": password}
        if csrf_form_token:
            payload["csrfmiddlewaretoken"] = csrf_form_token

        response = request_json(session, "POST", "/authenticate/", data=payload, headers=headers)
        if response.get("status") != 0:
            raise ArcheryError(
                response.get("msg")
                or "DMS login failed. The account or password is incorrect or expired."
            )
        if response.get("data"):
            _set_cookie(cookie_jar, session.base_url, "sessionid", str(response["data"]))
            twofa_context = fetch_twofa_page(session)
            verify_mode = str(twofa_context.get("verify_mode") or "")
            if verify_mode == "verify_config":
                raise ArcheryError("Archery requires 2FA setup for this account. The script only supports verify-only 2FA login at the moment.")
            if verify_mode != "verify_only":
                raise ArcheryError("Archery requires 2FA, but the verification mode could not be determined.")
            if not otp:
                if otp_callback is not None:
                    otp_value = otp_callback(twofa_context)
                elif sys.stdin.isatty():
                    otp_value = getpass.getpass("Enter Archery 2FA code: ").strip()
                else:
                    otp_value = ""
            else:
                otp_value = otp
            if not otp_value:
                raise ArcheryError("Archery requires a 2FA code for this account.")
            phone_value = phone
            if twofa_type == "sms" and not phone_value:
                phone_value = str(twofa_context.get("phone") or "")
            complete_twofa_verify_only(
                session,
                username=username,
                otp=str(otp_value),
                auth_type=twofa_type,
                phone=phone_value,
            )
        session_id = _cookie_value(cookie_jar, "sessionid")
        if not session_id:
            raise ArcheryError("DMS login did not produce a sessionid cookie.")
        return session

    username = username or os.environ.get("DMS_USERNAME")
    password = password or os.environ.get("DMS_PASSWORD")
    if not username or not password:
        raise ArcheryError(
            "DMS credentials are missing. Provide DMS_USERNAME and DMS_PASSWORD or pass them explicitly."
        )
    try:
        return _login_once(base_url)
    except ArcheryError as exc:
        root_base = origin_base_url(base_url)
        if root_base != normalize_base_url(base_url) and "non-JSON response" in str(exc):
            return _login_once(root_base)
        raise


def list_accessible_instances(session: ArcherySession, tag_codes: Optional[Sequence[str]] = None) -> List[Dict[str, object]]:
    payload: Dict[str, object] = {}
    if tag_codes:
        payload["tag_codes[]"] = list(tag_codes)
    query = ""
    if payload:
        query = "?" + urllib.parse.urlencode(payload, doseq=True)
    response = request_json(session, "GET", f"/group/user_all_instances/{query}")
    if response.get("status") != 0:
        raise ArcheryError(str(response.get("msg") or "Failed to list accessible instances."))
    data = response.get("data") or []
    if not isinstance(data, list):
        raise ArcheryError("Unexpected Archery instance response format.")
    return data


def list_instance_databases(session: ArcherySession, instance_name: str) -> List[str]:
    query = urllib.parse.urlencode(
        {"instance_name": instance_name, "resource_type": "database"}, doseq=True
    )
    response = request_json(session, "GET", f"/instance/instance_resource/?{query}")
    if response.get("status") != 0:
        raise ArcheryError(str(response.get("msg") or f"Failed to list databases for {instance_name}."))
    data = response.get("data") or []
    if not isinstance(data, list):
        raise ArcheryError("Unexpected Archery database response format.")
    return [str(item) for item in data]


def list_table_columns(
    session: ArcherySession,
    instance_name: str,
    db_name: str,
    table_name: str,
    schema_name: str = "",
) -> List[str]:
    query = urllib.parse.urlencode(
        {
            "instance_name": instance_name,
            "db_name": db_name,
            "schema_name": schema_name,
            "tb_name": table_name,
            "resource_type": "column",
        },
        doseq=True,
    )
    response = request_json(session, "GET", f"/instance/instance_resource/?{query}")
    if response.get("status") != 0:
        raise ArcheryError(
            str(response.get("msg") or f"Failed to list columns for {db_name}.{table_name}.")
        )
    data = response.get("data") or []
    if not isinstance(data, list):
        raise ArcheryError("Unexpected Archery column response format.")
    result: List[str] = []
    for item in data:
        if isinstance(item, str):
            result.append(item)
        elif isinstance(item, (list, tuple)) and item:
            result.append(str(item[0]))
    return result


def run_query(
    session: ArcherySession,
    instance_name: str,
    db_name: str,
    sql: str,
    limit_num: int,
    schema_name: str = "",
    table_name: str = "",
) -> Dict[str, object]:
    headers: Dict[str, str] = {}
    csrf_cookie = _cookie_value(session.cookie_jar, "csrftoken")
    if csrf_cookie:
        headers["X-CSRFToken"] = csrf_cookie
    payload = {
        "instance_name": instance_name,
        "db_name": db_name,
        "schema_name": schema_name,
        "tb_name": table_name,
        "sql_content": sql,
        "limit_num": limit_num,
    }
    return request_json(session, "POST", "/query/", data=payload, headers=headers)


def strip_sql_comments(sql: str) -> str:
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    sql = re.sub(r"(?m)^\s*--.*?$", " ", sql)
    sql = re.sub(r"(?m)^\s*#.*?$", " ", sql)
    return sql


def normalize_sql_for_checks(sql: str) -> str:
    stripped = strip_sql_comments(sql).strip()
    return re.sub(r"\s+", " ", stripped)


def split_sql_statements(sql: str) -> List[str]:
    normalized = normalize_sql_for_checks(sql)
    trimmed = normalized.rstrip(";").strip()
    if not trimmed:
        return []
    return [part.strip() for part in re.split(r";+", trimmed) if part.strip()]


def validate_readonly_sql(sql: str) -> None:
    statements = split_sql_statements(sql)
    if not statements:
        raise ArcheryError("SQL is empty after removing comments.")
    if len(statements) != 1:
        raise ArcheryError("Only single-statement read-only SQL is allowed.")
    statement = statements[0].lower()
    if statement.startswith(FORBIDDEN_PREFIXES):
        raise ArcheryError("Write or DDL statements are not allowed by this skill.")
    if not statement.startswith(READONLY_PREFIXES):
        raise ArcheryError("Only SELECT, SHOW, and EXPLAIN statements are allowed.")


def determine_limit_num(sql: str, default_limit: int) -> int:
    statement = split_sql_statements(sql)[0].lower()
    if statement.startswith("explain"):
        return 0
    explicit_limit = extract_sql_limit_count(statement)
    target_limit = explicit_limit if explicit_limit is not None else default_limit
    return min(max(target_limit, 1), MAX_QUERY_LIMIT)


def extract_sql_limit_count(sql: str) -> Optional[int]:
    statement = split_sql_statements(sql)[0]
    patterns = (
        re.compile(r"(?is)\blimit\s+\d+\s*,\s*(?P<count>\d+)\s*;?\s*$"),
        re.compile(r"(?is)\blimit\s+(?P<count>\d+)\s+offset\s+\d+\s*;?\s*$"),
        re.compile(r"(?is)\blimit\s+(?P<count>\d+)\s*;?\s*$"),
    )
    for pattern in patterns:
        match = pattern.search(statement)
        if match:
            return int(match.group("count"))
    return None


def apply_max_limit_to_sql(sql: str, max_limit: int = MAX_QUERY_LIMIT) -> Tuple[str, List[str]]:
    statement = split_sql_statements(sql)[0]
    warnings: List[str] = []
    patterns = (
        re.compile(r"(?is)\blimit\s+(?P<offset>\d+)\s*,\s*(?P<count>\d+)\s*;?\s*$"),
        re.compile(r"(?is)\blimit\s+(?P<count>\d+)\s+offset\s+(?P<offset>\d+)\s*;?\s*$"),
        re.compile(r"(?is)\blimit\s+(?P<count>\d+)\s*;?\s*$"),
    )
    for pattern in patterns:
        match = pattern.search(statement)
        if not match:
            continue
        count = int(match.group("count"))
        if count <= max_limit:
            return statement, warnings
        offset = match.groupdict().get("offset")
        if "," in match.group(0):
            replacement = f"limit {offset}, {max_limit}"
        elif offset is not None and "offset" in match.group(0).lower():
            replacement = f"limit {max_limit} offset {offset}"
        else:
            replacement = f"limit {max_limit}"
        warnings.append(f"SQL limit exceeded the maximum allowed rows and was capped to {max_limit}.")
        return pattern.sub(replacement, statement), warnings
    return statement, warnings


def detect_simple_star_query(sql: str) -> Optional[Dict[str, str]]:
    statement = normalize_sql_for_checks(sql)
    if not statement.lower().startswith("select * from "):
        return None
    if " join " in statement.lower():
        return None
    match = re.match(
        r"(?is)^select\s+\*\s+from\s+((?:`?[A-Za-z0-9_]+`?\.)?`?[A-Za-z0-9_]+`?)(?:\s+[A-Za-z0-9_`]+)?(?:\s+where|\s+group|\s+order|\s+limit|\s*$)",
        statement,
    )
    if not match:
        return None
    identifier = match.group(1).replace("`", "")
    if "." in identifier:
        db_name, table_name = identifier.split(".", 1)
    else:
        db_name, table_name = "", identifier
    return {"db_name": db_name, "table_name": table_name}


def expand_simple_star_query(
    sql: str,
    columns: Sequence[str],
) -> str:
    if not columns:
        raise ArcheryError("Cannot expand SELECT * because the table has no returned columns.")
    quoted = ", ".join(f"`{column}`" for column in columns)
    return re.sub(r"(?is)^(\s*select)\s+\*", rf"\1 {quoted}", sql, count=1)


def _column_index_map(column_list: Sequence[object]) -> Dict[str, int]:
    result: Dict[str, int] = {}
    for index, item in enumerate(column_list):
        result[str(item).lower()] = index
    return result


def analyze_explain_rows(
    column_list: Sequence[object],
    rows: Sequence[Sequence[object]],
    rows_warning_threshold: int = EXPLAIN_ROWS_WARNING_THRESHOLD,
) -> Dict[str, object]:
    warnings: List[str] = []
    risk_level = "low"
    if not column_list or not rows:
        return {"risk_level": risk_level, "warnings": warnings}

    index_map = _column_index_map(column_list)

    def _value(row: Sequence[object], name: str) -> object:
        position = index_map.get(name.lower())
        if position is None or position >= len(row):
            return None
        return row[position]

    for row in rows:
        table_name = str(_value(row, "table") or "unknown_table")
        access_type = str(_value(row, "type") or "")
        possible_keys = _value(row, "possible_keys")
        chosen_key = _value(row, "key")
        extra = str(_value(row, "Extra") or _value(row, "extra") or "")
        scanned_rows_raw = _value(row, "rows")

        try:
            scanned_rows = int(scanned_rows_raw) if scanned_rows_raw is not None else 0
        except (TypeError, ValueError):
            scanned_rows = 0

        no_table_used = table_name == "unknown_table" and "no tables used" in extra.lower()
        if no_table_used:
            continue

        if access_type.upper() == "ALL":
            warnings.append(f"EXPLAIN warning: table `{table_name}` is doing a full table scan (`type=ALL`).")
            risk_level = "high"
        elif access_type.upper() == "INDEX":
            warnings.append(f"EXPLAIN warning: table `{table_name}` is scanning the full index (`type=INDEX`).")
            risk_level = "medium" if risk_level == "low" else risk_level

        if chosen_key in (None, "", "NULL") and possible_keys in (None, "", "NULL"):
            warnings.append(f"EXPLAIN warning: table `{table_name}` has no usable index for this query.")
            risk_level = "high"
        elif chosen_key in (None, "", "NULL"):
            warnings.append(f"EXPLAIN warning: table `{table_name}` did not choose an index.")
            risk_level = "medium" if risk_level == "low" else risk_level

        if scanned_rows >= rows_warning_threshold:
            warnings.append(
                f"EXPLAIN warning: table `{table_name}` may scan about {scanned_rows} rows, which can be slow."
            )
            risk_level = "high" if scanned_rows >= rows_warning_threshold * 10 else ("medium" if risk_level == "low" else risk_level)

        lowered_extra = extra.lower()
        if "using filesort" in lowered_extra:
            warnings.append(f"EXPLAIN warning: table `{table_name}` shows `Using filesort`.")
            risk_level = "medium" if risk_level == "low" else risk_level
        if "using temporary" in lowered_extra:
            warnings.append(f"EXPLAIN warning: table `{table_name}` shows `Using temporary`.")
            risk_level = "medium" if risk_level == "low" else risk_level

    return {"risk_level": risk_level, "warnings": warnings}


def build_explain_sql(sql: str) -> str:
    statement = split_sql_statements(sql)[0].rstrip(";").strip()
    return f"EXPLAIN {statement}"


def preflight_query(
    session: Optional[ArcherySession],
    sql: str,
    instance_name: str,
    db_name: str,
    schema_name: str = "",
    auto_expand_star: bool = True,
) -> Dict[str, object]:
    validate_readonly_sql(sql)
    warnings: List[str] = []
    adjusted_sql = sql
    star_info = detect_simple_star_query(sql)
    if star_info:
        target_db = star_info["db_name"] or db_name
        if auto_expand_star and session and instance_name and target_db and star_info["table_name"]:
            try:
                columns = list_table_columns(
                    session,
                    instance_name=instance_name,
                    db_name=target_db,
                    table_name=star_info["table_name"],
                    schema_name=schema_name,
                )
                if columns:
                    adjusted_sql = expand_simple_star_query(sql, columns)
                    warnings.append("Expanded SELECT * to explicit columns to reduce Archery disable_star risk.")
            except ArcheryError as exc:
                warnings.append(f"Could not expand SELECT * automatically: {exc}")
        else:
            warnings.append("Query contains SELECT *. Archery may reject it when disable_star is enabled.")
    adjusted_sql, limit_warnings = apply_max_limit_to_sql(adjusted_sql, MAX_QUERY_LIMIT)
    warnings.extend(limit_warnings)
    explain_sql = ""
    explain_result: Dict[str, object] = {"risk_level": "low", "warnings": []}
    normalized = split_sql_statements(adjusted_sql)[0].lower()
    if session and instance_name and db_name and normalized.startswith("select"):
        try:
            explain_sql = build_explain_sql(adjusted_sql)
            explain_response = run_query(
                session,
                instance_name=instance_name,
                db_name=db_name,
                sql=explain_sql,
                limit_num=determine_limit_num(explain_sql, MAX_QUERY_LIMIT),
                schema_name=schema_name,
            )
            explain_data = explain_response.get("data") if isinstance(explain_response, dict) else {}
            column_list = explain_data.get("column_list") if isinstance(explain_data, dict) else []
            rows = explain_data.get("rows") if isinstance(explain_data, dict) else []
            explain_result = analyze_explain_rows(column_list or [], rows or [])
            warnings.extend(str(item) for item in explain_result.get("warnings", []))
        except ArcheryError as exc:
            warnings.append(f"EXPLAIN precheck failed: {exc}")
    return {
        "sql": adjusted_sql,
        "warnings": warnings,
        "explain_sql": explain_sql,
        "explain_result": explain_result,
        "explicit_databases": extract_explicit_databases(adjusted_sql),
    }


def extract_explicit_databases(sql: str) -> List[str]:
    statement = normalize_sql_for_checks(sql)
    patterns = (
        r"(?:from|join|into|update|table)\s+`?([A-Za-z0-9_]+)`?\s*\.\s*`?[A-Za-z0-9_]+`?",
        r"show\s+create\s+table\s+`?([A-Za-z0-9_]+)`?\s*\.\s*`?[A-Za-z0-9_]+`?",
    )
    matches: List[str] = []
    for pattern in patterns:
        matches.extend(re.findall(pattern, statement, flags=re.IGNORECASE))
    result: List[str] = []
    for match in matches:
        if match.lower() not in {"information_schema", "mysql", "performance_schema", "sys"}:
            result.append(match)
    return sorted(set(result))


def pretty_print(data: Dict[str, object]) -> None:
    json.dump(data, sys.stdout, ensure_ascii=False, indent=2, sort_keys=True)
    sys.stdout.write("\n")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Archery login using local DMS credentials.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--otp", default="")
    parser.add_argument("--twofa-type", default="totp", choices=["totp", "sms"])
    parser.add_argument("--phone", default="")
    args = parser.parse_args(argv)
    try:
        session = login(
            base_url=args.base_url,
            otp=args.otp or None,
            twofa_type=args.twofa_type,
            phone=args.phone,
        )
        instances = list_accessible_instances(session, tag_codes=["can_read"])
    except ArcheryError as exc:
        pretty_print({"status": "error", "msg": str(exc)})
        return 1
    pretty_print(
        {
            "status": "ok",
            "base_url": normalize_base_url(args.base_url),
            "instance_count": len(instances),
            "instance_names": [item.get("instance_name") for item in instances[:10]],
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
