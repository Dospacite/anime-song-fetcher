"""The files the app downloads.

version.json is small and tells the app whether there is a new list and where.
The list itself is a compressed file attached to a GitHub release.
"""

from __future__ import annotations

from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Mapping

from . import checks
from .http_client import HttpClient

LIST_NAME = "anime-songs.json.gz"

# The app ignores a version.json with a number it doesn't know, so raise this
# when an older app could no longer read the list.
SCHEMA_VERSION = 1


def read_manifest(path: Path) -> dict[str, Any] | None:
    return json.loads(path.read_text("utf-8")) if path.exists() else None


def is_newer(source: str, published: str) -> bool:
    """Whether [source] should replace [published].

    AMQ sometimes serves a list it has already replaced. The IDs start with a
    timestamp, which shows when that happens.
    """
    if source == published:
        return False
    new, old = source.split("-")[0], published.split("-")[0]
    return not (new.isdigit() and old.isdigit() and len(new) == len(old) and new < old)


def download_list(client: HttpClient, manifest: Mapping[str, Any]) -> dict[str, Any]:
    return client.get(manifest["url"], lambda body: json.loads(gzip.decompress(body)))


def write_release(
    song_list: Mapping[str, Any],
    manifest_path: Path,
    output: Path,
) -> dict[str, Any] | None:
    """Check [song_list] and write it with its version.json.

    Returns the new manifest, or None if the anime are the same as in the
    published list.
    """
    published = read_manifest(manifest_path) or {}
    counts = checks.count(song_list["animeMap"])
    if not counts["songCount"]:
        raise checks.ListError("the list has no songs")
    checks.require_no_loss(counts, published)
    checksum = "sha256:" + hashlib.sha256(
        _encode(song_list["animeMap"], sort=True)
    ).hexdigest()
    if checksum == published.get("checksum"):
        return None

    version = published.get("version", 0) + 1
    repository = os.getenv("GITHUB_REPOSITORY", "Dospacite/anime-song-fetcher")
    manifest = {
        "schemaVersion": SCHEMA_VERSION,
        "version": version,
        "sourceVersion": song_list["masterListId"],
        "publishedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "url": f"https://github.com/{repository}/releases/download/v{version}/{LIST_NAME}",
        "checksum": checksum,
        **counts,
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / LIST_NAME).write_bytes(gzip.compress(_encode(song_list), 9, mtime=0))
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", "utf-8")
    return manifest


def _encode(value: Any, *, sort: bool = False) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=sort, separators=(",", ":")
    ).encode()


def summary(manifest: Mapping[str, Any], published: Mapping[str, Any] | None) -> str:
    """Release notes."""
    lines = []
    for name, label in (
        ("animeCount", "anime"),
        ("songCount", "songs"),
        ("coverCount", "covers"),
    ):
        change = manifest[name] - (published or {}).get(name, manifest[name])
        lines.append(f"- {manifest[name]:,} {label}" + (f" ({change:+,})" if change else ""))
    return "\n".join([*lines, "", f"AMQ list `{manifest['sourceVersion']}`", ""])
