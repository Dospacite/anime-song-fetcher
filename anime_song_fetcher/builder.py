"""Joins the sources into the list the app reads.

Records are matched by ID, never by title.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Iterable, Mapping

Record = dict[str, Any]

# Tags AniList users rank lower than this barely describe the anime.
MINIMUM_TAG_RANK = 60

# AniList serves covers at fixed widths.
COVER_WIDTHS = {"extraLarge": 460, "large": 230, "medium": 100}

# Every anime is looked up again about twice a year, a few each week, because
# AniList replaces covers and the old links stop working.
REFRESH_WEEKS = 26


def catalog_ids(
    ann_ids: Iterable[int],
    links: Mapping[str, Any],
    songs: Iterable[Record],
    previous: Mapping[str, Record],
) -> dict[int, dict[str, int]]:
    """The MyAnimeList, AniList and Kitsu ID of each anime, or -1."""
    from_songs: dict[int, Any] = {}
    for song in songs:
        # The song records can already have an anime that the links don't.
        from_songs.setdefault(song.get("annId"), song.get("linked_ids"))
    names = {"malId": "myanimelist", "aniListId": "anilist", "kitsuId": "kitsu"}
    result = {}
    for ann_id in ann_ids:
        entry = links.get(str(ann_id))
        linked = entry.get("linked_ids") if isinstance(entry, dict) else None
        linked = linked or from_songs.get(ann_id) or {}
        known = previous.get(str(ann_id), {})
        result[ann_id] = {
            field: _id(linked.get(name), known.get(field, -1))
            for field, name in names.items()
        }
    return result


def needs_lookup(
    raw: Mapping[str, Any],
    ids: Mapping[int, Mapping[str, int]],
    previous: Mapping[str, Record],
    today: date,
    *,
    full: bool = False,
) -> set[int]:
    """The anime whose genres, tags and cover have to be fetched."""
    week = today.toordinal() // 7 % REFRESH_WEEKS
    result = set()
    for key, anime in raw["animeMap"].items():
        ann_id = int(key)
        known = previous.get(key)
        if (
            full
            or known is None
            or not known.get("image")
            or not (known.get("genres") or known.get("tags"))
            or known.get("aniListId") != ids[ann_id]["aniListId"]
            # Shows this recent still change.
            or (anime.get("year") or 0) >= today.year - 1
            or ann_id % REFRESH_WEEKS == week
        ):
            result.add(ann_id)
    return result


def without_cover(
    lookup: Iterable[int],
    ids: Mapping[int, Mapping[str, int]],
    anilist: Mapping[int, Record],
    previous: Mapping[str, Record],
) -> set[int]:
    """The anime that need a picture from Anime News Network. Its pictures are
    smaller than AniList's covers, so they are only used without one."""
    return {
        ann_id
        for ann_id in lookup
        if not _cover(anilist.get(ids[ann_id]["aniListId"]))
        and previous.get(str(ann_id), {}).get("imageSource") != "anilist"
    }


def build_list(
    raw: Mapping[str, Any],
    *,
    ids: Mapping[int, Mapping[str, int]],
    songs: Iterable[Record],
    anilist: Mapping[int, Record],
    ann_images: Mapping[int, list[Record]],
    previous: Mapping[str, Record],
) -> Record:
    """Build the list. Anything the sources didn't return this time is taken
    from [previous], the published list."""
    details: dict[tuple[int, int, int], Record] = {}
    for song in songs:
        key = (song.get("annId"), song.get("annSongId"), song.get("amqSongId"))
        details.setdefault(key, song)

    result = {}
    for key in sorted(raw["animeMap"], key=int):
        anime = raw["animeMap"][key]
        ann_id = int(key)
        known = previous.get(key, {})
        anilist_id = ids[ann_id]["aniListId"]
        media = anilist.get(anilist_id)
        if known.get("aniListId") != anilist_id:
            # The link was corrected, so those details belong to another anime.
            known = {name: value for name, value in known.items() if name != "image"}
            known.pop("genres", None)
            known.pop("tags", None)
        category = anime.get("category")
        result[key] = {
            "annId": anime.get("annId"),
            "category": category.get("name")
            if isinstance(category, dict)
            else category,
            "year": anime.get("year"),
            "seasonId": anime.get("seasonId"),
            "names": anime.get("names"),
            "mainNames": anime.get("mainNames"),
            **ids[ann_id],
            "genres": media["genres"] if media else known.get("genres", []),
            "tags": _tags(media) if media else known.get("tags", []),
            **_image(media, ann_images.get(ann_id), known),
            "songLinks": {
                kind: playable
                for kind, links in anime.get("songLinks", {}).items()
                if (playable := _songs(ann_id, links, raw, details))
            },
        }
    return {"masterListId": raw["masterListId"], "animeMap": result}


def _songs(
    ann_id: int,
    links: Iterable[Record],
    raw: Mapping[str, Any],
    details: Mapping[tuple[int, int, int], Record],
) -> list[Record]:
    """The songs that have audio. The app can't use the others."""
    result = []
    for link in links:
        song = raw["songMap"].get(str(link.get("songId")), {})
        detail = details.get((ann_id, link.get("annSongId"), link.get("songId")))
        file_name = detail and detail.get("audio")
        if link.get("uploaded") not in (1, True) or not file_name:
            continue
        artist = _name(raw["artistMap"], song.get("songArtistId"))
        group = _name(raw["groupMap"], song.get("songGroupId"))
        record = {
            "songId": link["songId"],
            "annSongId": link["annSongId"],
            "type": link.get("type"),
            "number": link.get("number"),
            "name": song.get("name") or detail.get("songName"),
            "fileName": file_name,
            "globalPercent": _percent(detail.get("songDifficulty")),
        }
        if artist:
            record["songArtistName"] = artist
        if group:
            record["songGroupName"] = group
        if not artist and not group and detail.get("songArtist"):
            record["songArtistName"] = detail["songArtist"]
        result.append(record)
    return result


def _image(media: Record | None, ann_images: list[Record] | None, known: Record):
    if cover := _cover(media):
        return {"image": cover, "imageSource": "anilist"}
    if ann_images:
        best = max(
            ann_images, key=lambda image: (image["width"] or 0) * (image["height"] or 0)
        )
        size = {name: best[name] for name in ("width", "height") if best[name]}
        return {"image": {"src": best["src"], **size}, "imageSource": "ann"}
    if known.get("image"):
        return {"image": known["image"], "imageSource": known["imageSource"]}
    return {}


def _cover(media: Record | None) -> Record | None:
    covers = (media or {}).get("coverImage") or {}
    for size, width in COVER_WIDTHS.items():
        src = covers.get(size)
        # AniList has a placeholder for anime without a cover.
        if src and not src.endswith("/default.jpg"):
            return {"src": src, "width": width}
    return None


def _tags(media: Record) -> list[str]:
    return [
        tag["name"]
        for tag in media.get("tags") or []
        if (tag.get("rank") or 0) >= MINIMUM_TAG_RANK
    ]


def _name(people: Mapping[str, Any], identifier: Any) -> str | None:
    entry = people.get(str(identifier))
    return entry.get("name") if isinstance(entry, dict) else None


def _percent(value: Any) -> int:
    """How many players know the song. 0 when AMQ hasn't rated it yet."""
    return max(0, min(100, round(value))) if isinstance(value, (int, float)) else 0


def _id(value: Any, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback

