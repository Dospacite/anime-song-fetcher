"""Command line. Run `python3 -m anime_song_fetcher update`."""

from __future__ import annotations

import argparse
from datetime import date
import json
import os
from pathlib import Path
import sys
from typing import Any

from . import checks, release
from .builder import build_list, catalog_ids, needs_lookup, without_cover
from .http_client import HttpClient, RequestError
from .sources import (
    fetch_amq_list,
    fetch_anilist,
    fetch_ann_images,
    fetch_catalog_links,
    fetch_song_details,
)


def log(message: str) -> None:
    print(message, flush=True)


def update(client: HttpClient, args: argparse.Namespace, today: date) -> None:
    published = release.read_manifest(args.manifest)
    raw = fetch_amq_list(client)
    source = str(raw["masterListId"])
    if published:
        current = published["sourceVersion"]
        if release.is_older(source, current):
            log(f"AMQ served {source}, which is older than {current}.")
            return finish(None, published, args.output)
        if source == current and not (args.force or args.full):
            log(f"AMQ's list is still {source}.")
            return finish(None, published, args.output)
    log(f"Building the list from {source}")

    previous = release.download_list(client, published)["animeMap"] if published else {}
    ann_ids = [int(key) for key in raw["animeMap"]]
    songs = fetch_song_details(client, ann_ids, log)
    ids = catalog_ids(ann_ids, fetch_catalog_links(client), songs, previous)
    lookup = needs_lookup(raw, ids, previous, today, full=args.full)
    log(f"Looking up {len(lookup):,} of {len(ann_ids):,} anime")
    anilist = fetch_anilist(
        client,
        (ids[ann_id]["aniListId"] for ann_id in lookup if ids[ann_id]["aniListId"] > 0),
        log,
    )
    ann_images = fetch_ann_images(
        client, without_cover(lookup, ids, anilist, previous), log
    )
    song_list = build_list(
        raw,
        ids=ids,
        songs=songs,
        anilist=anilist,
        ann_images=ann_images,
        previous=previous,
    )
    song_list["animeMap"], problems = checks.remove_invalid(song_list["animeMap"])
    for problem in problems[:20]:
        log(f"::warning::Left out {problem}")
    if len(problems) > 20:
        log(f"::warning::Left out {len(problems) - 20} more")
    finish(
        release.write_release(song_list, args.manifest, args.output),
        published,
        args.output,
    )


def finish(
    manifest: dict[str, Any] | None, published: dict[str, Any] | None, output: Path
) -> None:
    """Report the result here and to the GitHub workflow."""
    results = {"changed": "false"}
    if manifest:
        notes = release.summary(manifest, published)
        (output / "notes.md").write_text(notes, "utf-8")
        log(f"Wrote version {manifest['version']}\n{notes}")
        results = {"changed": "true", "tag": f"v{manifest['version']}"}
    else:
        log("Nothing changed.")
    if path := os.getenv("GITHUB_OUTPUT"):
        with open(path, "a", encoding="utf-8") as file:
            file.writelines(f"{name}={value}\n" for name, value in results.items())


def main(argv: list[str] | None = None, client: HttpClient | None = None) -> int:
    parser = argparse.ArgumentParser(prog="anime_song_fetcher", description=__doc__)
    parser.add_argument("command", choices=["update"])
    parser.add_argument("--manifest", type=Path, default=Path("version.json"))
    parser.add_argument("--output", type=Path, default=Path("dist"))
    parser.add_argument(
        "--force", action="store_true", help="build even if AMQ's list hasn't changed"
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="look up every anime again, which takes about 10 minutes",
    )
    args = parser.parse_args(argv)
    try:
        update(client or HttpClient(), args, date.today())
    except (RequestError, checks.ListError, json.JSONDecodeError) as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    return 0
