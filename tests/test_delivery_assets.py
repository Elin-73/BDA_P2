import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class DeliveryAssetTests(unittest.TestCase):
    def test_postgres_role_script_has_least_privilege_roles(self):
        script = (ROOT / "sql" / "postgres_roles.sql").read_text(
            encoding="utf-8"
        )
        self.assertIn("CREATE ROLE bda_p2_app", script)
        self.assertIn("CREATE ROLE bda_p2_readonly", script)
        self.assertIn("GRANT SELECT, INSERT, UPDATE, DELETE", script)
        self.assertIn("TO bda_p2_app", script)
        self.assertIn("GRANT SELECT ON TABLE", script)
        self.assertIn("REVOKE ALL ON SCHEMA public FROM PUBLIC", script)

    def test_backup_scripts_exist_and_use_native_tools(self):
        postgres_backup = (
            ROOT / "scripts" / "backup_postgres.ps1"
        ).read_text(encoding="utf-8")
        postgres_restore = (
            ROOT / "scripts" / "restore_postgres.ps1"
        ).read_text(encoding="utf-8")
        memgraph_backup = (
            ROOT / "scripts" / "backup_memgraph.ps1"
        ).read_text(encoding="utf-8")
        memgraph_restore = (
            ROOT / "scripts" / "restore_memgraph.ps1"
        ).read_text(encoding="utf-8")

        self.assertIn("pg_dump", postgres_backup)
        self.assertIn("pg_restore", postgres_restore)
        self.assertIn("docker run", memgraph_backup)
        self.assertIn("find /target -mindepth 1 -delete", memgraph_restore)

    def test_gitignore_excludes_backup_artifacts(self):
        gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("backups/", gitignore)
        self.assertIn("*.backup", gitignore)
        self.assertIn("*.dump", gitignore)


if __name__ == "__main__":
    unittest.main()
