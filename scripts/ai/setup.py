"""Generate disposable, staging-only credentials for isolated Compose services."""

import os
import secrets
from pathlib import Path
from uuid import uuid4

ROLES = ("api", "worker", "admin", "migrator")
REQUIRED_FILES = {
    "epoch.env", "postgres_password", "redis_password", "redis_url", "redis.conf",
    *(f"{role}_password" for role in ROLES),
    *(f"{role}_database_url" for role in ROLES),
}


def _verify_existing(folder: Path) -> None:
    if folder.is_symlink() or not folder.is_dir() or folder.stat().st_mode & 0o077:
        raise RuntimeError("AI secrets directory is not a private local directory.")
    for name in REQUIRED_FILES:
        path = folder / name
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o777 != 0o444:
            raise RuntimeError("AI setup is incomplete; preserve it and inspect before retrying.")


def create_secrets(folder: Path) -> bool:
    """Return whether a new setup was created. Never replace existing credentials."""
    folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        _verify_existing(folder)
        return False

    values = {"epoch.env": f"EXECUTION_EPOCH={uuid4()}\n"}
    values["postgres_password"] = secrets.token_hex(32)
    for role in ROLES:
        password = secrets.token_hex(32)
        values[f"{role}_password"] = password
        values[f"{role}_database_url"] = (
            f"postgresql+psycopg://atp_{role}:{password}@ai-db:5432/atp"
        )
    redis = secrets.token_hex(32)
    values["redis_password"] = redis
    values["redis_url"] = f"redis://:{redis}@ai-redis:6379/0"
    values["redis.conf"] = (
        f"requirepass {redis}\nbind 0.0.0.0\nprotected-mode yes\n"
        'save ""\nappendonly no\nmaxmemory 64mb\nmaxmemory-policy allkeys-lru\n'
    )
    for name, value in values.items():
        path = folder / name
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(value)
        # Compose mounts the file itself for the authorized non-root recipient.
        # The host directory remains mode 0700, as in the upstream local setup.
        path.chmod(0o444)
    return True


def main() -> None:
    repo = Path(__file__).resolve().parents[2]
    selected = Path(".local/ai-secrets")
    try:
        created = create_secrets(repo / selected)
    except (OSError, RuntimeError) as error:
        raise SystemExit(f"AI setup failed: {error}") from None
    print("AI staging secrets created." if created else "Existing AI staging secrets preserved.")


if __name__ == "__main__":
    main()
