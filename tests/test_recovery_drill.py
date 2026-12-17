"""Deterministic contract tests for the local-only recovery proof."""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import UUID

from scripts.recovery.drill import (
    Docker,
    RecoveryError,
    docker_prefix,
    run_recovery,
    snapshot,
)

WALLET = UUID("b08fa61a-9716-41ac-9f4f-2bc8e6633a82")
OWNER = UUID("e419bcee-cedd-4c7b-8b5a-8c43c0675ee7")
SOURCE = "c" * 64
RESTORE = "b" * 64
IMAGE = "sha256:" + "a" * 64
ENDPOINT = f"unix://{Path.home()}/.colima/production-platform/docker.sock"
DATA = {
    "wallet_id": str(WALLET),
    "owner_id": str(OWNER),
    "currency": "EUR",
    "accounts": {"available": 0, "reserved": 0},
}


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.compose = docker_prefix(
            "colima-production-platform",
            "will-production-platform",
            [Path("compose.payment.yaml"), Path("compose.yaml")],
        )

    @staticmethod
    def fake_archive(_command, path):
        path.write_bytes(b"synthetic-dump-fixture")
        return (1024, "0" * 64)

    def test_archive_has_deterministic_hash_and_byte_count(self):
        docker = Docker(self.compose)
        docker.prefix = [sys.executable]
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "backup"
            data = b"synthetic-dump-fixture"
            size, digest = docker.archive(
                ["-c", f"import sys; sys.stdout.buffer.write({data!r})"], archive
            )
            self.assertEqual(
                (size, digest), (len(data), hashlib.sha256(data).hexdigest())
            )
            self.assertEqual(archive.read_bytes(), data)

    def test_archive_cannot_exceed_its_output_budget(self):
        docker = Docker(self.compose)
        docker.prefix = [sys.executable]
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "backup"
            with (
                patch("scripts.recovery.drill.MAX_ARCHIVE_BYTES", 8),
                self.assertRaisesRegex(RecoveryError, "RECOVERY_DUMP_TOO_LARGE"),
            ):
                docker.archive(["-c", "print('x' * 1024)"], archive)
            self.assertLessEqual(archive.stat().st_size, 8)

    def test_compose_uses_the_explicit_environment_then_files(self):
        scope = docker_prefix(
            "colima-production-platform",
            "will-production-platform",
            [Path("compose.payment.yaml"), Path("compose.yaml")],
            env_file=Path(".local/custom.env"),
        )
        self.assertEqual(
            scope.compose,
            [
                "compose",
                "--project-name",
                "will-production-platform",
                "--env-file",
                ".local/custom.env",
                "--file",
                "compose.payment.yaml",
                "--file",
                "compose.yaml",
            ],
        )
        self.assertEqual(self.compose.env_file, Path(".local/platform.env"))

    def test_unknown_scope_is_refused_before_any_docker_call(self):
        with self.assertRaises(RecoveryError):
            docker_prefix(
                "colima-apiqa", "will-production-platform", [Path("compose.yaml")]
            )
        with self.assertRaises(RecoveryError):
            docker_prefix(
                "colima-production-platform",
                "another-user-project",
                [Path("compose.yaml")],
            )
        with self.assertRaises(RecoveryError):
            docker_prefix("colima-production-platform", "will-production-platform", [])

    def test_snapshot_rejects_missing_or_incomplete_ledger_state(self):
        with self.assertRaises(RecoveryError):
            snapshot("null", WALLET)
        with self.assertRaises(RecoveryError):
            snapshot(json.dumps({**DATA, "accounts": {"available": 0}}), WALLET)
        self.assertEqual(snapshot(json.dumps(DATA), WALLET), DATA)

    def test_verified_restore_is_ephemeral_and_networkless(self):
        docker = Mock()
        docker.run.side_effect = [
            ENDPOINT,
            SOURCE,
            f"will-production-platform payment-db {IMAGE}",
            json.dumps(DATA),
            json.dumps(DATA),
            RESTORE,
            "",  # pg_isready
            "",  # pg_restore
            json.dumps(DATA),
            RESTORE,  # container rm
        ]
        docker.archive.side_effect = self.fake_archive
        with patch("scripts.recovery.drill.Docker", return_value=docker):
            receipt = run_recovery(self.compose, WALLET)
        self.assertEqual(receipt["status"], "verified")
        self.assertEqual(receipt["archive"]["bytes"], 1024)
        self.assertEqual(receipt["verified_wallet"], DATA)
        commands = [call.args[0] for call in docker.run.call_args_list]
        creation = commands[5]
        self.assertIn("none", creation)
        self.assertIn("--network", creation)
        self.assertIn("--pull", creation)
        self.assertIn("never", creation)
        self.assertIn(IMAGE, creation)
        self.assertNotIn("-p", creation)
        self.assertIn("--force", commands[-1])
        self.assertIn(RESTORE, commands[-1])
        self.assertNotIn(SOURCE, commands[-1])

    def test_nonlocal_docker_endpoint_is_refused_before_any_container_action(self):
        docker = Mock()
        docker.run.return_value = "ssh://example.invalid"
        with (
            patch("scripts.recovery.drill.Docker", return_value=docker),
            self.assertRaisesRegex(RecoveryError, "RECOVERY_DOCKER_ENDPOINT_NOT_LOCAL"),
        ):
            run_recovery(self.compose, WALLET)
        self.assertEqual(docker.run.call_count, 1)
        self.assertIn("inspect", docker.run.call_args.args[0])
        docker.archive.assert_not_called()

    def test_scope_mismatch_stops_before_dump_or_restore(self):
        docker = Mock()
        docker.run.side_effect = [ENDPOINT, SOURCE, f"other-project payment-db {IMAGE}"]
        with (
            patch("scripts.recovery.drill.Docker", return_value=docker),
            self.assertRaisesRegex(RecoveryError, "RECOVERY_SOURCE_SCOPE_MISMATCH"),
        ):
            run_recovery(self.compose, WALLET)
        docker.archive.assert_not_called()

    def test_mismatch_refuses_success_and_still_cleans_own_container(self):
        docker = Mock()
        docker.run.side_effect = [
            ENDPOINT,
            SOURCE,
            f"will-production-platform payment-db {IMAGE}",
            json.dumps(DATA),
            json.dumps(DATA),
            RESTORE,
            "",
            "",
            json.dumps({**DATA, "currency": "USD"}),
            RESTORE,
        ]
        docker.archive.side_effect = self.fake_archive
        with (
            patch("scripts.recovery.drill.Docker", return_value=docker),
            self.assertRaisesRegex(RecoveryError, "RECOVERY_SNAPSHOT_MISMATCH"),
        ):
            run_recovery(self.compose, WALLET)
        self.assertIn(RESTORE, docker.run.call_args.args[0])
        self.assertIn("--force", docker.run.call_args.args[0])

    def test_source_disagreement_stops_before_restore(self):
        docker = Mock()
        docker.run.side_effect = [
            ENDPOINT,
            SOURCE,
            f"will-production-platform payment-db {IMAGE}",
            json.dumps(DATA),
            json.dumps({**DATA, "currency": "USD"}),
        ]
        docker.archive.side_effect = self.fake_archive
        with (
            patch("scripts.recovery.drill.Docker", return_value=docker),
            self.assertRaisesRegex(RecoveryError, "RECOVERY_SOURCE_CHANGED"),
        ):
            run_recovery(self.compose, WALLET)
        self.assertEqual(docker.run.call_count, 5)


class IsolatedAuditScopeTest(unittest.TestCase):
    def test_isolated_context_requires_explicit_audit_project(self):
        scope = docker_prefix(
            "colima-audit-fix-1216", "will-production-platform-audit", [Path("compose.yaml")]
        )
        self.assertEqual(scope.project, "will-production-platform-audit")
        with self.assertRaises(RecoveryError):
            docker_prefix(
                "colima-audit-fix-1216", "will-production-platform", [Path("compose.yaml")]
            )
