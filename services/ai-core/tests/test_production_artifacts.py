import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.backup_database import backup_database, integrity_check


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


class ProductionArtifactTests(unittest.TestCase):
    def test_nginx_is_an_explicit_public_allowlist(self) -> None:
        config = (REPOSITORY_ROOT / "deploy/production/nginx.conf").read_text("utf-8")
        for route in ("/demo", "/operations-showcase", "/api/v1/public/", "/health", "/ready"):
            self.assertIn(route, config)
        self.assertIn("location / {\n        return 404;", config)
        self.assertIn("proxy_set_header X-Real-IP $remote_addr", config)
        for private_route in ("/docs", "/metrics", "/mcp", "/operations"):
            self.assertNotIn(f"location = {private_route} {{", config)

    def test_non_public_services_bind_only_to_loopback(self) -> None:
        compose = (REPOSITORY_ROOT / "docker-compose.production.yml").read_text("utf-8")
        for port in ("8000", "3000", "9090", "9093", "9087"):
            self.assertIn(f'"127.0.0.1:{port}:{port}"', compose)
        self.assertIn('"80:80"', compose)
        self.assertNotIn('"8000:8000"', compose)

    def test_deploy_script_rolls_back_to_previous_image(self) -> None:
        script = (REPOSITORY_ROOT / "deploy/production/deploy.sh").read_text("utf-8")
        self.assertIn("PREVIOUS_IMAGE_ID", script)
        self.assertIn("docker image tag", script)
        self.assertIn("up -d --no-build", script)
        self.assertNotIn("git checkout --detach", script)

    def test_ssh_hardening_disables_password_and_root_login(self) -> None:
        config = (
            REPOSITORY_ROOT / "deploy/production/99-ecommerce-ssh-hardening.conf"
        ).read_text("utf-8")
        self.assertIn("PasswordAuthentication no", config)
        self.assertIn("PermitRootLogin no", config)
        self.assertIn("PubkeyAuthentication yes", config)

    def test_sqlite_backup_is_consistent_and_rotated(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.db"
            connection = sqlite3.connect(source)
            connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, value TEXT)")
            connection.execute("INSERT INTO sample (value) VALUES ('safe')")
            connection.commit()
            connection.close()
            destination = backup_database(source, root / "backups", keep=7)
            integrity_check(destination)
            restored = sqlite3.connect(destination)
            try:
                value = restored.execute("SELECT value FROM sample").fetchone()[0]
            finally:
                restored.close()
            self.assertEqual(value, "safe")


if __name__ == "__main__":
    unittest.main()
