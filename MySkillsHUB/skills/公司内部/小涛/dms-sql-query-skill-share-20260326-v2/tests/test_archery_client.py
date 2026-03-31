import pathlib
import sys
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

from archery_client import (
    analyze_explain_rows,
    apply_max_limit_to_sql,
    detect_simple_star_query,
    determine_limit_num,
    expand_simple_star_query,
    extract_explicit_databases,
    split_sql_statements,
    validate_readonly_sql,
)


class ArcheryClientTests(unittest.TestCase):
    def test_validate_readonly_sql_accepts_select(self) -> None:
        validate_readonly_sql("select * from user limit 1")

    def test_validate_readonly_sql_rejects_update(self) -> None:
        with self.assertRaisesRegex(Exception, "not allowed"):
            validate_readonly_sql("update user set name = 'x'")

    def test_validate_readonly_sql_rejects_multi_statement(self) -> None:
        with self.assertRaisesRegex(Exception, "single-statement"):
            validate_readonly_sql("select 1; select 2;")

    def test_determine_limit_num_uses_zero_for_explain(self) -> None:
        self.assertEqual(determine_limit_num("explain select * from t", 100), 0)

    def test_determine_limit_num_caps_at_five_thousand(self) -> None:
        self.assertEqual(determine_limit_num("select * from t", 6000), 5000)

    def test_determine_limit_num_respects_sql_limit_when_higher_than_default(self) -> None:
        self.assertEqual(determine_limit_num("select * from t limit 3000", 100), 3000)

    def test_extract_explicit_databases_deduplicates(self) -> None:
        sql = "select * from crm.user u join crm.order o on u.id = o.user_id"
        self.assertEqual(extract_explicit_databases(sql), ["crm"])

    def test_split_sql_statements_ignores_comments(self) -> None:
        sql = """
        -- heading
        select *
        from user
        # tail
        """
        self.assertEqual(split_sql_statements(sql), ["select * from user"])

    def test_detect_simple_star_query_for_single_table(self) -> None:
        result = detect_simple_star_query("select * from private_domain.user where id = 1")
        self.assertEqual(result, {"db_name": "private_domain", "table_name": "user"})

    def test_expand_simple_star_query_rewrites_select_list(self) -> None:
        sql = "select * from private_domain.user where id = 1"
        expanded = expand_simple_star_query(sql, ["id", "name"])
        self.assertTrue(expanded.startswith("select `id`, `name` from private_domain.user"))

    def test_apply_max_limit_to_sql_caps_simple_limit(self) -> None:
        adjusted_sql, warnings = apply_max_limit_to_sql("select * from user limit 8000", 5000)
        self.assertEqual(adjusted_sql, "select * from user limit 5000")
        self.assertTrue(any("5000" in item for item in warnings))

    def test_apply_max_limit_to_sql_caps_offset_limit(self) -> None:
        adjusted_sql, warnings = apply_max_limit_to_sql("select * from user limit 10, 8000", 5000)
        self.assertEqual(adjusted_sql, "select * from user limit 10, 5000")
        self.assertTrue(any("5000" in item for item in warnings))

    def test_analyze_explain_rows_warns_on_full_scan_without_index(self) -> None:
        result = analyze_explain_rows(
            column_list=["id", "table", "type", "possible_keys", "key", "rows", "Extra"],
            rows=[[1, "crm_anchor_leads", "ALL", None, None, 350000, "Using where"]],
        )
        self.assertEqual(result["risk_level"], "high")
        self.assertTrue(any("full table scan" in item.lower() for item in result["warnings"]))
        self.assertTrue(any("no usable index" in item.lower() for item in result["warnings"]))
        self.assertTrue(any("350000" in item for item in result["warnings"]))

    def test_analyze_explain_rows_skips_constant_select_without_table(self) -> None:
        result = analyze_explain_rows(
            column_list=["id", "select_type", "table", "type", "possible_keys", "key", "rows", "Extra"],
            rows=[[1, "SIMPLE", None, None, None, None, None, "No tables used"]],
        )
        self.assertEqual(result["risk_level"], "low")
        self.assertEqual(result["warnings"], [])


if __name__ == "__main__":
    unittest.main()
