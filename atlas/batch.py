"""Publish a private run directory. Consumers accept only a verified final manifest."""

import json
import os
import stat
import tempfile
from pathlib import Path

from . import __version__
from .pilot import digest, evaluate, sheets
from .report import encode, html, read
from .statement import LIMIT

SOURCES = {
    "orders": "orders.csv",
    "fills": "fills.csv",
    "control": "control.csv",
    "mapping": "mapping.json",
}
OUTPUTS = {"report.json", "index.html", "observed.csv", "differences.csv"}
MARKER = "manifest.json"


def load(folder):
    files = {}
    for key, name in SOURCES.items():
        path = folder / name
        if key == "mapping" and not path.exists() and not path.is_symlink():
            continue
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"missing or invalid {name}")
        files[key] = read(path)
        if len(files[key]) > LIMIT:
            raise ValueError(f"{name} exceeds 1 MiB")
    return files


def artifacts(report):
    return {
        "report.json": encode(report).encode(),
        "index.html": html(report),
        **dict(sheets(report)),
    }


def manifest(report, files):
    a = report["acceptance"]
    return dict(
        schema="atlas.run.v1",
        version=__version__,
        run_id=a["run_id"],
        verdict=a["verdict"],
        orders=a["order_count"],
        fills=a["fill_count"],
        differences=len(a["differences"]),
        inputs=report["input_hashes"],
        outputs={k: digest(v) for k, v in files.items()},
    )


def sync_folder(path):
    if os.name != "posix":
        return
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(folder, files):
    # Exclusive directory ownership. A killed writer can leave an incomplete
    # directory, never a valid commit marker before durable file writes.
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name, payload in files.items():
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        if name == MARKER:
            sync_folder(folder)
        os.replace(f.name, folder / name)
    sync_folder(folder)
    sync_folder(folder.parent)


def validate_file(path, expected):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size != len(expected):
        raise ValueError(f"unexpected file or size: {path.name}")
    if path.read_bytes() != expected:
        raise ValueError(f"replay mismatch: {path.name}")


def run(source: Path, folder: Path, verify=False, expected_hash=None):
    report = evaluate(**load(source))
    files = artifacts(report)
    receipt = manifest(report, files)
    marker = (json.dumps(receipt, sort_keys=True, indent=2) + "\n").encode()
    if expected_hash is not None and digest(marker) != expected_hash:
        raise ValueError("manifest hash differs from retained receipt")
    files[MARKER] = marker
    if not verify:
        publish(folder, files)
    if folder.is_symlink() or {p.name for p in folder.iterdir()} != OUTPUTS | {MARKER}:
        raise ValueError("unexpected files or incomplete run")
    for name, payload in files.items():
        validate_file(folder / name, payload)
    return {k: v for k, v in receipt.items() if k not in ("inputs", "outputs")} | {
        "manifest_sha256": digest(marker),
        "verified": True,
    }
