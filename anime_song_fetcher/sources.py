"""The services the list is built from."""

from __future__ import annotations

import json
import time
from typing import Any, Callable, Iterable, Iterator
import xml.etree.ElementTree as ET

from .http_client import HttpClient, RateLimiter, RequestError


AMQ_LIST_URL = "https://animemusicquiz.com/libraryMasterList"
ANISONGDB_LINKS_URL = "https://anisongdb.com/api/annid_linked_ids"
ANISONGDB_SONGS_URL = "https://anisongdb.com/api/ann_ids_request"
ANILIST_URL = "https://graphql.anilist.co"
ANN_URL = "https://cdn.animenewsnetwork.com/encyclopedia/api.xml"

ANILIST_QUERY = """
query ($ids: [Int]) {
  Page(page: 1, perPage: 50) {
    media(id_in: $ids, type: ANIME) {
      id
      genres
      tags { name rank }
      coverImage { extraLarge large medium }
    }
  }
}
""".strip()

Log = Callable[[str], None]


def _batches(ids: Iterable[int], size: int) -> list[list[int]]:
    unique = sorted(set(ids))
    return [unique[start : start + size] for start in range(0, len(unique), size)]


def fetch_amq_list(client: HttpClient) -> dict[str, Any]:
    """Every anime and song in Anime Music Quiz. This is the base of the list."""

    def parse(body: bytes) -> dict[str, Any]:
        value = json.loads(body)
        if not isinstance(value, dict) or not value.get("masterListId"):
            raise ValueError("the AMQ list has no masterListId")
        for name in ("animeMap", "songMap", "artistMap", "groupMap"):
            if not isinstance(value.get(name), dict) or not value[name]:
                raise ValueError(f"the AMQ list has no {name}")
        return value

    # Some of AMQ's cache servers keep a list for days after it was replaced. A
    # new address each time gets the current one.
    return client.get(f"{AMQ_LIST_URL}?t={int(time.time())}", parse)


def fetch_catalog_links(client: HttpClient) -> dict[str, Any]:
    """MyAnimeList, AniList and Kitsu IDs by ANN ID."""

    def parse(body: bytes) -> dict[str, Any]:
        value = json.loads(body)
        if not isinstance(value, dict) or not value:
            raise ValueError("AniSongDB returned no catalog links")
        return value

    return client.get(ANISONGDB_LINKS_URL, parse)


def fetch_song_details(
    client: HttpClient, ann_ids: Iterable[int], log: Log
) -> list[dict[str, Any]]:
    """File names, difficulty and length for every song."""

    def parse(body: bytes) -> list[dict[str, Any]]:
        value = json.loads(body)
        if not isinstance(value, list):
            raise ValueError("AniSongDB did not return a list of songs")
        return [record for record in value if isinstance(record, dict)]

    # AniSongDB rejects more IDs than this, although its documentation doesn't
    # say so.
    batches = _batches(ann_ids, 500)
    limiter = RateLimiter(0.25)
    log(f"AniSongDB: {len(batches)} requests")
    return [
        record
        for batch in batches
        for record in client.post(
            ANISONGDB_SONGS_URL,
            {"ann_ids": batch, "ignore_duplicate": False},
            parse,
            limiter=limiter,
        )
    ]


def _optional(
    name: str, batches: list[list[int]], fetch: Callable[[list[int]], dict], log: Log
) -> Iterator[dict]:
    """Fetch details the list can do without for a week.

    The builder keeps the published details for anything missing here, and the
    next run asks for it again.
    """
    log(f"{name}: {len(batches)} requests")
    for number, batch in enumerate(batches):
        try:
            yield fetch(batch)
        except RequestError as error:
            log(f"::warning::{name} stopped after {number} of {len(batches)}: {error}")
            return


def fetch_anilist(
    client: HttpClient, anilist_ids: Iterable[int], log: Log
) -> dict[int, dict[str, Any]]:
    """Genres, tags and covers by AniList ID."""

    def parse(body: bytes) -> dict[int, dict[str, Any]]:
        value = json.loads(body)
        if not isinstance(value, dict) or value.get("errors"):
            raise ValueError(f"AniList error: {str(value)[:300]}")
        media = value["data"]["Page"]["media"]
        return {item["id"]: item for item in media}

    # AniList allows 30 requests per minute.
    limiter = RateLimiter(2.1)
    result: dict[int, dict[str, Any]] = {}
    for found in _optional(
        "AniList",
        _batches(anilist_ids, 50),
        lambda batch: client.post(
            ANILIST_URL,
            {"query": ANILIST_QUERY, "variables": {"ids": batch}},
            _strict(parse),
            limiter=limiter,
        ),
        log,
    ):
        result.update(found)
    return result


def fetch_ann_images(
    client: HttpClient, ann_ids: Iterable[int], log: Log
) -> dict[int, list[dict[str, Any]]]:
    """Pictures by ANN ID."""
    # ANN allows one request per second and 50 titles per request.
    limiter = RateLimiter(1.05)
    result: dict[int, list[dict[str, Any]]] = {}
    for found in _optional(
        "Anime News Network",
        _batches(ann_ids, 50),
        lambda batch: client.get(
            # ANN only answers for the first ID when the slashes are encoded.
            f"{ANN_URL}?anime={'/'.join(map(str, batch))}",
            _strict(parse_ann_images),
            limiter=limiter,
        ),
        log,
    ):
        result.update(found)
    return result


def parse_ann_images(xml: bytes) -> dict[int, list[dict[str, Any]]]:
    result: dict[int, list[dict[str, Any]]] = {}
    for anime in ET.fromstring(xml).findall("anime"):
        images: dict[str, dict[str, Any]] = {}
        for info in anime.findall("info[@type='Picture']"):
            if src := info.get("src"):
                images.setdefault(
                    src,
                    {
                        "src": src,
                        "width": _number(info.get("width")),
                        "height": _number(info.get("height")),
                    },
                )
        if (ann_id := _number(anime.get("id"))) is not None:
            result[ann_id] = list(images.values())
    return result


def _number(value: str | None) -> int | None:
    return int(value) if value and value.isdigit() else None


def _strict(parse: Callable[[bytes], Any]) -> Callable[[bytes], Any]:
    """Report a response with an unexpected shape as a ValueError."""

    def wrapped(body: bytes) -> Any:
        try:
            return parse(body)
        except (AttributeError, KeyError, TypeError, ET.ParseError) as error:
            raise ValueError(f"unexpected response: {error!r}") from error

    return wrapped
