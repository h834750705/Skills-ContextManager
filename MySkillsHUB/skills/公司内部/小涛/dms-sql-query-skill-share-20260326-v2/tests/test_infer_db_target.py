import pathlib
import sys
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

from infer_db_target import infer_target, parse_jdbc_candidates


class InferDbTargetTests(unittest.TestCase):
    def test_parse_jdbc_candidates_reads_common_properties(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            app = pathlib.Path(tmp_dir) / "application-local.properties"
            app.write_text(
                "crm.database.url=jdbc:mysql://xhdaily-mysql.hexiao.store:3306/crm?useUnicode=true\n",
                encoding="utf-8",
            )
            candidates = parse_jdbc_candidates(pathlib.Path(tmp_dir))
            self.assertEqual(len(candidates), 1)
            self.assertEqual(candidates[0].database, "crm")
            self.assertEqual(candidates[0].host, "xhdaily-mysql.hexiao.store")

    def test_infer_target_prefers_explicit_sql_database(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            app = pathlib.Path(tmp_dir) / "application-local.properties"
            app.write_text(
                "crm.database.url=jdbc:mysql://xhdaily-mysql.hexiao.store:3306/crm?useUnicode=true\n",
                encoding="utf-8",
            )
            result = infer_target(pathlib.Path(tmp_dir), sql="select * from private_domain.user")
            self.assertEqual(result["recommended_database"], "private_domain")
            self.assertEqual(result["explicit_databases"], ["private_domain"])

    def test_infer_target_uses_single_repo_database_when_unambiguous(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            app = pathlib.Path(tmp_dir) / "application-local.properties"
            app.write_text(
                "spring.datasource.url=jdbc:mysql://localhost:3306/only_db?useSSL=false\n",
                encoding="utf-8",
            )
            result = infer_target(pathlib.Path(tmp_dir))
            self.assertEqual(result["recommended_database"], "only_db")

    def test_infer_target_prefers_env_and_platform_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            daily = pathlib.Path(tmp_dir) / "application-daily_xh.properties"
            online = pathlib.Path(tmp_dir) / "application-online_tx.properties"
            daily.write_text(
                "crm.database.url=jdbc:mysql://localhost:3306/daily_db?useSSL=false\n",
                encoding="utf-8",
            )
            online.write_text(
                "crm.database.url=jdbc:mysql://localhost:3306/online_db?useSSL=false\n",
                encoding="utf-8",
            )
            result = infer_target(pathlib.Path(tmp_dir), env="daily", platform_prefix="xh")
            self.assertEqual(result["recommended_database"], "daily_db")


if __name__ == "__main__":
    unittest.main()
