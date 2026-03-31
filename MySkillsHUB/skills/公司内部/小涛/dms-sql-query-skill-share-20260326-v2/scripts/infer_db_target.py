#!/usr/bin/env python3
"""Infer likely database targets from repository config and SQL text."""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from dataclasses import asdict, dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from archery_client import extract_explicit_databases


CONFIG_PATTERNS = (
    "application*.properties",
    "application*.yml",
    "application*.yaml",
    "bootstrap*.properties",
    "bootstrap*.yml",
    "bootstrap*.yaml",
)
JDBC_RE = re.compile(r"jdbc:[a-z0-9]+://(?P<host>[^:/?#]+)(?::(?P<port>\d+))?/(?P<db>[A-Za-z0-9_\-]+)")
PROPERTY_RE = re.compile(r"^\s*(?P<key>[A-Za-z0-9_.-]+)\s*[=:]\s*(?P<value>.+?)\s*$")


@dataclass
class JdbcCandidate:
    file: str
    line: int
    key: str
    host: str
    port: str
    database: str
    jdbc_url: str
    env: str
    platform_prefix: str
    basename: str


def iter_config_files(repo_root: pathlib.Path) -> Iterable[pathlib.Path]:
    for pattern in CONFIG_PATTERNS:
        yield from repo_root.rglob(pattern)


def parse_file_context(path: pathlib.Path) -> Tuple[str, str]:
    name = path.name
    match = re.match(
        r"^(?:application|bootstrap)(?:-(daily|online|gray|local))?(?:_([A-Za-z0-9-]+))?\.(?:properties|ya?ml)$",
        name,
        flags=re.IGNORECASE,
    )
    if not match:
        return "", ""
    env = (match.group(1) or "").lower()
    platform_prefix = (match.group(2) or "").lower()
    return env, platform_prefix


def parse_jdbc_candidates(repo_root: pathlib.Path) -> List[JdbcCandidate]:
    candidates: List[JdbcCandidate] = []
    for path in iter_config_files(repo_root):
        env, platform_prefix = parse_file_context(path)
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for index, line in enumerate(lines, start=1):
            property_match = PROPERTY_RE.match(line)
            if not property_match:
                continue
            key = property_match.group("key")
            value = property_match.group("value").strip()
            jdbc_match = JDBC_RE.search(value)
            if not jdbc_match:
                continue
            candidates.append(
                JdbcCandidate(
                    file=str(path),
                    line=index,
                    key=key,
                    host=jdbc_match.group("host"),
                    port=jdbc_match.group("port") or "",
                    database=jdbc_match.group("db"),
                    jdbc_url=value,
                    env=env,
                    platform_prefix=platform_prefix,
                    basename=path.name,
                )
            )
    return candidates


def rank_candidate(item: JdbcCandidate, env: str = "", platform_prefix: str = "") -> Tuple[int, int, str, int]:
    env_score = 0
    prefix_score = 0
    if env:
        env_score = 2 if item.env == env else 0
    if platform_prefix:
        prefix_score = 2 if item.platform_prefix == platform_prefix else 0
    elif item.platform_prefix in {"xh", "tx"}:
        prefix_score = 1
    return (-env_score, -prefix_score, item.file, item.line)


def sort_candidates(
    candidates: List[JdbcCandidate], env: str = "", platform_prefix: str = ""
) -> List[JdbcCandidate]:
    return sorted(candidates, key=lambda item: rank_candidate(item, env, platform_prefix))


def infer_target(
    repo_root: pathlib.Path,
    sql: str = "",
    datasource_hint: str = "",
    env: str = "",
    platform_prefix: str = "",
) -> Dict[str, object]:
    candidates = sort_candidates(
        parse_jdbc_candidates(repo_root),
        env=env.lower(),
        platform_prefix=platform_prefix.lower(),
    )
    explicit_databases = extract_explicit_databases(sql) if sql else []

    recommended_database = ""
    reasons: List[str] = []
    if len(explicit_databases) == 1:
        recommended_database = explicit_databases[0]
        reasons.append("SQL contains exactly one explicit database qualifier.")
    elif datasource_hint:
        lowered = datasource_hint.lower()
        hinted = [item for item in candidates if lowered in item.key.lower() or lowered in item.file.lower()]
        if len({item.database for item in hinted}) == 1 and hinted:
            recommended_database = hinted[0].database
            reasons.append("Datasource hint matched exactly one database candidate.")

    if not recommended_database:
        preferred = candidates
        if env:
            env_filtered = [item for item in candidates if item.env == env.lower()]
            if env_filtered:
                preferred = env_filtered
                reasons.append(f"Prioritized JDBC candidates from the {env.lower()} environment.")
        if platform_prefix:
            prefix_filtered = [
                item for item in preferred if item.platform_prefix == platform_prefix.lower()
            ]
            if prefix_filtered:
                preferred = prefix_filtered
                reasons.append(
                    f"Prioritized JDBC candidates using the {platform_prefix.lower()} platform prefix."
                )
        unique_databases = sorted({item.database for item in preferred})
        if len(unique_databases) == 1:
            recommended_database = unique_databases[0]
            reasons.append("Repository config exposes exactly one JDBC database candidate.")

    return {
        "repo_root": str(repo_root),
        "env": env.lower(),
        "platform_prefix": platform_prefix.lower(),
        "explicit_databases": explicit_databases,
        "recommended_database": recommended_database,
        "reasons": reasons,
        "jdbc_candidates": [asdict(item) for item in candidates],
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Infer likely database targets from repository config.")
    parser.add_argument("--repo", required=True, help="Repository root to scan.")
    parser.add_argument("--sql", default="", help="Optional SQL text for explicit db.table inference.")
    parser.add_argument("--sql-file", default="", help="Optional SQL file.")
    parser.add_argument("--datasource-hint", default="", help="Optional datasource name hint.")
    parser.add_argument("--env", default="", choices=["", "daily", "online", "gray", "local"])
    parser.add_argument("--platform-prefix", default="")
    args = parser.parse_args(argv)

    repo_root = pathlib.Path(args.repo).expanduser().resolve()
    if not repo_root.exists():
        print(json.dumps({"status": "error", "msg": f"Repository path does not exist: {repo_root}"}, ensure_ascii=False, indent=2))
        return 1

    sql = args.sql
    if args.sql_file:
        sql = pathlib.Path(args.sql_file).read_text(encoding="utf-8")

    result = infer_target(
        repo_root=repo_root,
        sql=sql,
        datasource_hint=args.datasource_hint,
        env=args.env,
        platform_prefix=args.platform_prefix,
    )
    print(json.dumps({"status": "ok", "data": result}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
