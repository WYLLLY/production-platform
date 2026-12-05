import os
import tempfile
import unittest
from pathlib import Path
from uuid import UUID

from scripts.ai.setup import REQUIRED_FILES, create_secrets


class AiSetupTests(unittest.TestCase):
    def test_creates_scoped_secrets_and_epoch_without_host_service_urls(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work) / "secrets"
            self.assertTrue(create_secrets(folder))
            self.assertEqual(set(path.name for path in folder.iterdir()), REQUIRED_FILES)
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
            for path in folder.iterdir():
                self.assertEqual(path.stat().st_mode & 0o777, 0o444)
            for role in ("api", "worker", "admin", "migrator"):
                pwd = (folder / f"{role}_password").read_text()
                self.assertIn(f"atp_{role}:{pwd}@ai-db:5432/atp", (folder / f"{role}_database_url").read_text())
                self.assertEqual(len(pwd), 64)
            pwd = (folder / "redis_password").read_text()
            self.assertEqual((folder / "redis_url").read_text(), f"redis://:{pwd}@ai-redis:6379/0")
            self.assertIn("protected-mode yes", (folder / "redis.conf").read_text())
            UUID((folder / "epoch.env").read_text().strip().split("=", 1)[1])

    def test_rerun_does_not_rotate_live_credentials(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work) / "secrets"
            self.assertTrue(create_secrets(folder))
            initial = {p.name: p.read_bytes() for p in folder.iterdir()}
            self.assertFalse(create_secrets(folder))
            self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, initial)

    def test_partial_or_symlink_state_is_rejected_without_overwrite(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            partial = root / "partial"
            partial.mkdir(mode=0o700)
            marker = partial / "sentinel"
            marker.write_text("unchanged")
            with self.assertRaises(RuntimeError):
                create_secrets(partial)
            link = root / "link"
            os.symlink(partial, link, target_is_directory=True)
            with self.assertRaises(RuntimeError):
                create_secrets(link)
            self.assertEqual(marker.read_text(), "unchanged")
