"""Rehearse logical restore of a synthetic Payment wallet, without touching staging."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import selectors
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO
from uuid import UUID, uuid4

SOURCE_SERVICE = "payment-db"
SOURCE_ROLE = "postgres"
SOURCE_DATABASE = "payment_ledger"
RESTORE_ROLE = "restore_lab"
RESTORE_DATABASE = "restore_proof"
SOCKET = "/var/run/postgresql"
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
COMMAND_TIMEOUT = 60
READY_TIMEOUT = 40
LOCAL_CONTEXT = "colima-production-platform"
AUDIT_CONTEXT = re.compile(r"colima-audit-fix-[a-z0-9]{1,16}")
AUDIT_PROJECT = "will-production-platform-audit"
DEFAULT_ENV_FILE = Path(".local/platform.env")
PROJECT = re.compile(r"will-production-platform(?:-[a-z0-9]{1,16})?")
CONTAINER_ID = re.compile(r"[a-f0-9]{64}")
IMAGE_ID = re.compile(r"sha256:[a-f0-9]{64}")


class RecoveryError(RuntimeError):
    """The recovery proof did not complete successfully."""


@dataclass(frozen=True)
class Scope:
    context: str
    project: str
    files: tuple[Path, ...]
    env_file: Path

    @property
    def compose(self) -> list[str]:
        return [
            "compose",
            "--project-name",
            self.project,
            "--env-file",
            str(self.env_file),
            *(arg for path in self.files for arg in ("--file", str(path))),
        ]


def docker_prefix(
    context: str,
    project: str,
    files: list[Path],
    *,
    env_file: Path = DEFAULT_ENV_FILE,
) -> Scope:
    """Refuse other user projects and Docker contexts before any operation."""
    hosted_ci = (
        sys.platform.startswith("linux") and os.getenv("GITHUB_ACTIONS") == "true"
    )
    isolated_audit = AUDIT_CONTEXT.fullmatch(context) and project == AUDIT_PROJECT
    if context != LOCAL_CONTEXT and not isolated_audit and not (context == "default" and hosted_ci):
        raise RecoveryError("RECOVERY_CONTEXT_NOT_ALLOWED")
    if PROJECT.fullmatch(project) is None or not files:
        raise RecoveryError("RECOVERY_PROJECT_NOT_ALLOWED")
    return Scope(context, project, tuple(files), env_file)


class Docker:
    """Bound a synthetic drill's Docker calls and avoid echoing raw output."""

    def __init__(self, scope: Scope) -> None:
        self.prefix = ["docker", "--context", scope.context]
        self.env = {
            key: value
            for key, value in os.environ.items()
            if key not in {"DOCKER_HOST", "DOCKER_CONTEXT"}
        }

    def run(
        self,
        args: list[str],
        *,
        timeout: float = COMMAND_TIMEOUT,
        stdin: BinaryIO | None = None,
        failure_code: str = "RECOVERY_DOCKER_COMMAND_FAILED",
    ) -> str:
        try:
            completed = subprocess.run(
                [*self.prefix, *args],
                stdin=stdin if stdin is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=timeout,
                check=True,
                text=True,
                env=self.env,
            )
        except (OSError, UnicodeError, subprocess.SubprocessError) as exc:
            raise RecoveryError(failure_code) from exc
        return completed.stdout.strip()

    def archive(self, args: list[str], output: Path) -> tuple[int, str]:
        """Stream a bounded archive; do not retain dump content in memory or logs."""
        written = 0
        digest = hashlib.sha256()
        deadline = time.monotonic() + COMMAND_TIMEOUT
        try:
            with (
                output.open("xb") as target,
                subprocess.Popen(
                    [*self.prefix, *args],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    env=self.env,
                ) as child,
                selectors.DefaultSelector() as selector,
            ):
                assert child.stdout is not None
                selector.register(child.stdout, selectors.EVENT_READ)
                try:
                    while True:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0 or not selector.select(remaining):
                            raise RecoveryError("RECOVERY_DUMP_TIMEOUT")
                        block = os.read(
                            child.stdout.fileno(),
                            min(64 * 1024, MAX_ARCHIVE_BYTES - written + 1),
                        )
                        if not block:
                            break
                        written += len(block)
                        if written > MAX_ARCHIVE_BYTES:
                            raise RecoveryError("RECOVERY_DUMP_TOO_LARGE")
                        digest.update(block)
                        target.write(block)
                    if child.wait(timeout=max(0.01, deadline - time.monotonic())) != 0:
                        raise RecoveryError("RECOVERY_DUMP_FAILED")
                finally:
                    if child.poll() is None:
                        child.kill()
        except (OSError, subprocess.SubprocessError) as exc:
            raise RecoveryError("RECOVERY_DUMP_FAILED") from exc
        if not written:
            raise RecoveryError("RECOVERY_DUMP_EMPTY")
        return written, digest.hexdigest()


def snapshot(text: str, expected_id: UUID) -> dict:
    """Accept only the expected synthetic wallet and both durable ledger balances."""
    try:
        data = json.loads(text)
        if not isinstance(data, dict) or set(data) != {
            "wallet_id",
            "owner_id",
            "currency",
            "accounts",
        }:
            raise ValueError
        if (
            data["wallet_id"] != str(expected_id)
            or str(UUID(data["owner_id"])) != data["owner_id"]
        ):
            raise ValueError
        accounts = data["accounts"]
        if data["currency"] not in {"EUR", "USD", "JPY"} or set(accounts) != {
            "available",
            "reserved",
        }:
            raise ValueError
        if not all(type(value) is int and value >= 0 for value in accounts.values()):
            raise ValueError
    except (ValueError, TypeError, AttributeError) as exc:
        raise RecoveryError("RECOVERY_INVALID_WALLET_PROOF") from exc
    return data


def wallet_command(container: str, role: str, database: str, wallet: UUID) -> list[str]:
    # wallet is a parsed UUID; table names, location and query are fixed.
    sql = f"""
      SELECT jsonb_build_object(
        'wallet_id', w.id, 'owner_id', w.user_id, 'currency', w.currency,
        'accounts', (SELECT jsonb_object_agg(a.account_kind, a.balance_minor)
                     FROM payment.ledger_accounts a WHERE a.wallet_id = w.id))
      FROM payment.wallets w WHERE w.id = '{wallet}'::uuid
    """
    return [
        "exec",
        container,
        "psql",
        "-XAt",
        "--no-password",
        "--host",
        SOCKET,
        "--username",
        role,
        "--dbname",
        database,
        "--set",
        "ON_ERROR_STOP=1",
        "--command",
        sql,
    ]


def wait_ready(docker: Docker, container: str) -> None:
    deadline = time.monotonic() + READY_TIMEOUT
    while time.monotonic() < deadline:
        try:
            # Final postmaster listens on loopback; the temporary initdb server
            # opens only its Unix socket. Network is isolated from other services.
            docker.run(
                [
                    "exec",
                    container,
                    "pg_isready",
                    "--host",
                    "127.0.0.1",
                    "--username",
                    RESTORE_ROLE,
                    "--dbname",
                    RESTORE_DATABASE,
                ],
                timeout=max(0.01, min(5, deadline - time.monotonic())),
            )
            return
        except RecoveryError:
            time.sleep(0.25)
    raise RecoveryError("RECOVERY_TARGET_NOT_READY")


def run_recovery(scope: Scope, wallet: UUID) -> dict:
    docker = Docker(scope)
    expected_endpoint = (
        f"unix://{Path.home()}/.colima/{scope.context.removeprefix('colima-')}/docker.sock"
        if scope.context != "default"
        else "unix:///var/run/docker.sock"
    )
    endpoint = docker.run(
        [
            "context",
            "inspect",
            scope.context,
            "--format",
            "{{.Endpoints.docker.Host}}",
        ]
    )
    if endpoint != expected_endpoint:
        raise RecoveryError("RECOVERY_DOCKER_ENDPOINT_NOT_LOCAL")
    source = docker.run([*scope.compose, "ps", "-q", SOURCE_SERVICE])
    if CONTAINER_ID.fullmatch(source) is None:
        raise RecoveryError("RECOVERY_SOURCE_CONTAINER_NOT_UNIQUE")
    identity = docker.run(
        [
            "container",
            "inspect",
            "--format",
            (
                '{{index .Config.Labels "com.docker.compose.project"}} '
                '{{index .Config.Labels "com.docker.compose.service"}} {{.Image}}'
            ),
            source,
        ]
    ).split()
    if (
        len(identity) != 3
        or identity[:2] != [scope.project, SOURCE_SERVICE]
        or IMAGE_ID.fullmatch(identity[2]) is None
    ):
        raise RecoveryError("RECOVERY_SOURCE_SCOPE_MISMATCH")
    image = identity[2]
    source_query = wallet_command(source, SOURCE_ROLE, SOURCE_DATABASE, wallet)
    before = snapshot(docker.run(source_query), wallet)

    with tempfile.TemporaryDirectory(prefix="production-recovery-") as directory:
        archive = Path(directory) / "payment.dump"
        dump_started = time.monotonic()
        size, digest = docker.archive(
            [
                "exec",
                source,
                "pg_dump",
                "--format",
                "custom",
                "--no-password",
                "--host",
                SOCKET,
                "--username",
                SOURCE_ROLE,
                "--dbname",
                SOURCE_DATABASE,
            ],
            archive,
        )
        dump_seconds = time.monotonic() - dump_started
        after = snapshot(docker.run(source_query), wallet)
        if before != after:
            raise RecoveryError("RECOVERY_SOURCE_CHANGED")

        started = time.monotonic()
        restore = docker.run(
            [
                "run",
                "--detach",
                "--pull",
                "never",
                "--network",
                "none",
                "--name",
                f"will-platform-restore-{uuid4().hex}",
                "--label",
                f"com.will-production-platform.recovery={scope.project}",
                "--tmpfs",
                "/var/lib/postgresql/data:rw,size=536870912",
                "--memory",
                "768m",
                "--pids-limit",
                "128",
                "--cpus",
                "1",
                "--env",
                f"POSTGRES_USER={RESTORE_ROLE}",
                "--env",
                f"POSTGRES_DB={RESTORE_DATABASE}",
                "--env",
                "POSTGRES_HOST_AUTH_METHOD=trust",
                image,
            ]
        )
        if CONTAINER_ID.fullmatch(restore) is None or restore == source:
            raise RecoveryError("RECOVERY_TARGET_ID_NOT_SAFE")
        try:
            wait_ready(docker, restore)
            restore_started = time.monotonic()
            with archive.open("rb") as source_file:
                docker.run(
                    [
                        "exec",
                        "-i",
                        restore,
                        "pg_restore",
                        "--single-transaction",
                        "--exit-on-error",
                        "--no-owner",
                        "--no-privileges",
                        "--no-password",
                        "--host",
                        SOCKET,
                        "--username",
                        RESTORE_ROLE,
                        "--dbname",
                        RESTORE_DATABASE,
                    ],
                    stdin=source_file,
                    failure_code="RECOVERY_RESTORE_FAILED",
                )
            restore_seconds = time.monotonic() - restore_started
            actual = snapshot(
                docker.run(
                    wallet_command(
                        restore,
                        RESTORE_ROLE,
                        RESTORE_DATABASE,
                        wallet,
                    )
                ),
                wallet,
            )
            if actual != before:
                raise RecoveryError("RECOVERY_SNAPSHOT_MISMATCH")
            verified_seconds = time.monotonic() - started
        finally:
            # Only the ID returned by this invocation's fresh docker run may be removed.
            docker.run(
                ["container", "rm", "--force", "--volumes", restore],
                failure_code="RECOVERY_TARGET_CLEANUP_FAILED",
            )

    return {
        "status": "verified",
        "observed_at": datetime.now(UTC).isoformat(),
        "source_project": scope.project,
        "source_service": SOURCE_SERVICE,
        "source_database": SOURCE_DATABASE,
        "restore_database": RESTORE_DATABASE,
        "restore_isolation": "fresh PostgreSQL container, network none, ephemeral data",
        "database_image_id": image,
        "archive": {"bytes": size, "sha256": digest, "retained": False},
        "seconds": {
            "backup": round(dump_seconds, 3),
            "pg_restore": round(restore_seconds, 3),
            "provision_restore_verify": round(verified_seconds, 3),
        },
        "verified_wallet": actual,
        "limitations": [
            "Checked one synthetic wallet and two balances, not all application rows.",
            "Database roles, privileges and application recovery were not restored or measured.",
            "Single local observation, not an RTO or RPO guarantee.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", default=LOCAL_CONTEXT)
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    parser.add_argument("--compose-file", type=Path, action="append", required=True)
    parser.add_argument("--wallet-id", type=UUID, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        scope = docker_prefix(
            args.context, args.project, args.compose_file, env_file=args.env_file
        )
        if (
            args.output.exists()
            or args.output.is_symlink()
            or not args.output.parent.is_dir()
        ):
            raise RecoveryError(
                "RECOVERY_OUTPUT_REQUIRES_NEW_FILE_IN_EXISTING_DIRECTORY"
            )
        proof = run_recovery(scope, args.wallet_id)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        with os.fdopen(
            os.open(args.output, flags, 0o600), "w", encoding="utf-8"
        ) as file:
            file.write(json.dumps(proof, indent=2) + "\n")
        print("Payment wallet restore verified; synthetic evidence saved.")
    except (RecoveryError, OSError) as exc:
        print(
            str(exc) if isinstance(exc, RecoveryError) else "RECOVERY_OUTPUT_FAILED",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
