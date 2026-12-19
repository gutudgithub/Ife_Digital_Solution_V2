"""Local SQLite snapshot and verified restore, using the system Python on Linux."""

import argparse
import hashlib
import os
import secrets
import shutil
import sqlite3
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

ROOT = Path(__file__).resolve().parents[1]
STORE = Path.home() / "Documents" / "Ife-backups"
KEY = Path.home() / ".config" / "ife-v2" / "backup.key"
MAGIC = b"IFEV2-1\x00"
SOURCES = (
    "apps",
    "config",
    "docs",
    "locale",
    "static",
    "templates",
    "operations",
    "manage.py",
    "pyproject.toml",
    "README.md",
    "private_media",
    "catalog_media",
)


def check(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def secret() -> bytes:
    check(KEY.is_file() and not KEY.is_symlink(), "Missing backup key")
    check(
        KEY.stat().st_mode & 0o077 == 0 and KEY.owner() == Path.home().owner(),
        "Backup key must be private",
    )
    key = KEY.read_bytes()
    check(len(key) == 32, "Invalid key")
    return key


def crypt(source: Path, target: Path, *, decrypt: bool) -> None:
    with source.open("rb") as inp, target.open("xb") as out:
        size = source.stat().st_size
        if decrypt:
            check(inp.read(len(MAGIC)) == MAGIC, "Invalid archive")
            nonce = inp.read(12)
            inp.seek(-16, 2)
            tag = inp.read(16)
            inp.seek(len(MAGIC) + 12)
            size -= len(MAGIC) + 28
            check(size > 0, "Incomplete archive")
            cipher = Cipher(algorithms.AES(secret()), modes.GCM(nonce, tag)).decryptor()
        else:
            nonce = secrets.token_bytes(12)
            out.write(MAGIC + nonce)
            cipher = Cipher(algorithms.AES(secret()), modes.GCM(nonce)).encryptor()
        cipher.authenticate_additional_data(MAGIC)
        while size:
            chunk = inp.read(min(1024 * 1024, size))
            check(bool(chunk), "Unexpected end of file")
            out.write(cipher.update(chunk))
            size -= len(chunk)
        out.write(cipher.finalize())
        if not decrypt:
            out.write(cipher.tag)
        out.flush()
        os.fsync(out.fileno())


def fingerprint(folder: Path) -> dict[str, str]:
    result = {}
    for path in folder.rglob("*"):
        check(not path.is_symlink(), "Unexpected symlink")
        if path.is_file():
            with path.open("rb") as stream:
                result[str(path.relative_to(folder))] = hashlib.file_digest(
                    stream, "sha256"
                ).hexdigest()
    return result


def unpack(archive: Path, folder: Path) -> None:
    with tempfile.TemporaryDirectory() as td:
        raw = Path(td) / "clear.tar.gz"
        crypt(archive, raw, decrypt=True)
        with tarfile.open(raw, "r:gz") as tar:
            check(all(m.isfile() or m.isdir() for m in tar), "Unexpected archive entry")
            tar.extractall(folder, filter="data")
    with sqlite3.connect((folder / "db.sqlite3").as_uri() + "?mode=ro", uri=True) as db:
        check(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "Database damaged")
        check(not db.execute("PRAGMA foreign_key_check").fetchall(), "Broken references")


def backup() -> None:
    secret()
    STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
    check(not STORE.is_symlink() and STORE.stat().st_mode & 0o077 == 0, "Private folder required")
    with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory(dir=STORE) as stage:
        temp = Path(td)
        snapshot = temp / "snapshot"
        snapshot.mkdir()
        with sqlite3.connect((ROOT / "db.sqlite3").as_uri() + "?mode=ro", uri=True) as src:
            stamp = src.execute("PRAGMA data_version").fetchone()
            with sqlite3.connect(snapshot / "db.sqlite3") as dest:
                src.backup(dest)
            for name in SOURCES:
                original = ROOT / name
                if original.is_dir():
                    shutil.copytree(
                        original,
                        snapshot / name,
                        symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".env*"),
                    )
                else:
                    shutil.copyfile(original, snapshot / name)
            check(
                stamp == src.execute("PRAGMA data_version").fetchone(),
                "Concurrent write during snapshot. Retry backup.",
            )
        manifest = fingerprint(snapshot)
        raw = temp / "snapshot.tar.gz"
        with tarfile.open(raw, "w:gz") as tar:
            tar.add(snapshot, arcname=".")
        name = datetime.now(UTC).strftime("ife-%Y%m%dT%H%M%S%fZ.ife")
        encrypted = Path(stage) / name
        crypt(raw, encrypted, decrypt=False)
        restored = temp / "restored"
        unpack(encrypted, restored)
        check(fingerprint(restored) == manifest, "Restored file mismatch")
        encrypted.replace(STORE / name)
        print("Verified database and", len(manifest), "files in", name)


def main() -> None:
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--restore", nargs=2, metavar=("ARCHIVE", "NEW_FOLDER"))
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    if args.restore:
        archive, folder = map(Path, args.restore)
        folder = folder.resolve()
        check(not folder.exists(), "Choose a new folder. Existing files will not be overwritten.")
        with tempfile.TemporaryDirectory(dir=folder.parent) as td:
            restored = Path(td) / "verified"
            unpack(archive, restored)
            restored.rename(folder)
        print("Restored to", folder)
    elif args.verify:
        with tempfile.TemporaryDirectory() as td:
            unpack(args.verify, Path(td))
        print("Verified")
    else:
        backup()


if __name__ == "__main__":
    main()
