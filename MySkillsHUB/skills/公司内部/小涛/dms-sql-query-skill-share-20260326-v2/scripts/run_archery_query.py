#!/usr/bin/env python3
"""Run safe read-only queries against Archery DMS."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Dict, Optional, Sequence

from archery_client import (
    ArcheryError,
    DEFAULT_BASE_URL,
    determine_limit_num,
    extract_explicit_databases,
    list_accessible_instances,
    list_instance_databases,
    login,
    preflight_query,
    pretty_print,
    run_query,
    validate_readonly_sql,
)


def _read_sql(args: argparse.Namespace) -> str:
    if args.sql:
        return args.sql
    if args.sql_file:
        with open(args.sql_file, "r", encoding="utf-8") as handle:
            return handle.read()
    raise ArcheryError("Provide --sql or --sql-file.")


def _infer_instance_name(session, db_name: str) -> str:
    matches = []
    instances = list_accessible_instances(session, tag_codes=["can_read"])
    for instance in instances:
        instance_name = str(instance["instance_name"])
        try:
            databases = list_instance_databases(session, instance_name)
        except ArcheryError:
            continue
        if db_name in databases:
            matches.append(instance_name)
    if not matches:
        raise ArcheryError(f"Could not find an accessible Archery instance containing database '{db_name}'.")
    if len(matches) > 1:
        raise ArcheryError(
            f"More than one instance contains database '{db_name}': {', '.join(matches)}. Specify --instance-name explicitly."
        )
    return matches[0]


def execute_query(
    sql: str,
    base_url: str = DEFAULT_BASE_URL,
    instance_name: str = "",
    db_name: str = "",
    default_limit: int = 100,
    otp: str = "",
    twofa_type: str = "totp",
    phone: str = "",
    auto_expand_star: bool = True,
    allow_risk: bool = False,
) -> Dict[str, object]:
    validate_readonly_sql(sql)
    explicit_databases = extract_explicit_databases(sql)
    if not db_name and len(explicit_databases) == 1:
        db_name = explicit_databases[0]
    if not db_name:
        raise ArcheryError("Database name is required. Pass --db-name or use explicit db.table references in the SQL.")

    session = login(
        base_url=base_url,
        otp=otp or None,
        twofa_type=twofa_type,
        phone=phone,
    )
    if not instance_name:
        instance_name = _infer_instance_name(session, db_name)

    preflight = preflight_query(
        session=session,
        sql=sql,
        instance_name=instance_name,
        db_name=db_name,
        auto_expand_star=auto_expand_star,
    )
    final_sql = str(preflight["sql"])
    explain_result = preflight.get("explain_result", {})
    risk_level = str(explain_result.get("risk_level") or "low")
    if risk_level in {"medium", "high"} and not allow_risk:
        return {
            "status": "warning",
            "instance_name": instance_name,
            "db_name": db_name,
            "explicit_databases": explicit_databases,
            "final_sql": final_sql,
            "warnings": preflight.get("warnings", []),
            "explain_sql": preflight.get("explain_sql", ""),
            "explain_result": explain_result,
            "msg": "EXPLAIN detected query risk. Review warnings and rerun with --allow-risk if you still want to execute it.",
        }
    limit_num = determine_limit_num(final_sql, default_limit)
    response = run_query(session, instance_name=instance_name, db_name=db_name, sql=final_sql, limit_num=limit_num)
    return {
        "status": "ok" if response.get("status") == 0 else "error",
        "instance_name": instance_name,
        "db_name": db_name,
        "limit_num": limit_num,
        "explicit_databases": explicit_databases,
        "final_sql": final_sql,
        "warnings": preflight.get("warnings", []),
        "explain_sql": preflight.get("explain_sql", ""),
        "explain_result": explain_result,
        "response": response,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run a safe read-only Archery query.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--instance-name", default="")
    parser.add_argument("--db-name", default="")
    parser.add_argument("--sql", default="")
    parser.add_argument("--sql-file", default="")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--otp", default="")
    parser.add_argument("--twofa-type", default="totp", choices=["totp", "sms"])
    parser.add_argument("--phone", default="")
    parser.add_argument("--no-expand-star", action="store_true")
    parser.add_argument("--allow-risk", action="store_true")
    args = parser.parse_args(argv)

    try:
        sql = _read_sql(args)
        result = execute_query(
            sql=sql,
            base_url=args.base_url,
            instance_name=args.instance_name,
            db_name=args.db_name,
            default_limit=args.limit,
            otp=args.otp,
            twofa_type=args.twofa_type,
            phone=args.phone,
            auto_expand_star=not args.no_expand_star,
            allow_risk=args.allow_risk,
        )
    except ArcheryError as exc:
        pretty_print({"status": "error", "msg": str(exc)})
        return 1
    pretty_print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
