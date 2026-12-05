"""Fetch the pinned public sources and prepare synthetic local-only credentials."""

import argparse
import json
from pathlib import Path
import os
import re
from secrets import token_hex
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
SOURCES = LOCAL / "sources"
VARS = ("POSTGRES", "MIGRATION_DB", "APP_DB", "WORKER_DB")


def git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()


def fetch_source(name, entry, verify_only=False):
    if not re.fullmatch(r"[a-z0-9-]+", name):
        raise SystemExit("Invalid locked checkout name")
    url, sha = entry["repository"], entry["sha"]
    if url != f"https://github.com/WYLLLY/{name}.git" or not re.fullmatch(r"[a-f0-9]{40}", sha):
        raise SystemExit("Invalid locked source")
    path = SOURCES / name
    if path.is_symlink() or SOURCES.is_symlink():
        raise SystemExit("Local source directory may not be a symbolic link")
    if not (path / ".git").is_dir():
        if verify_only:
            raise SystemExit(f"Run bootstrap before acceptance: {name}")
        path.mkdir(mode=0o700, exist_ok=False)
        git(path, "init", "--quiet")
        git(path, "fetch", "--quiet", "--depth", "1", url, sha)
        git(path, "checkout", "--quiet", "--detach", sha)
    if git(path, "rev-parse", "HEAD") != sha or git(path, "status", "--porcelain", "--ignored"):
        raise SystemExit(f"Refusing a checkout that does not match the clean pin: {name}")
    print(f"{name}: {sha}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    if LOCAL.is_symlink() or SOURCES.is_symlink():
        raise SystemExit("Local work paths must not be symbolic links")
    LOCAL.mkdir(mode=0o700, exist_ok=True)
    SOURCES.mkdir(mode=0o700, exist_ok=True)
    for name, entry in json.loads((ROOT / "sources.lock.json").read_text()).items():
        fetch_source(name, entry, args.verify_only)
    if args.verify_only:
        return
    env = LOCAL / "platform.env"
    if not env.exists():
        with open(env, "x", encoding="utf-8",
                  opener=lambda path, flags: os.open(path, flags, 0o600)) as output:
            output.writelines(f"PAYMENT_{role}_PASSWORD={token_hex(32)}\n" for role in VARS)
    subprocess.run([sys.executable, str(ROOT / "scripts/ai/setup.py")], check=True)


if __name__ == "__main__":
    main()
