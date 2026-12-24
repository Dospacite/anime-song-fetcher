"""Keeps a broken list from reaching players."""

from __future__ import annotations

from typing import Any, Mapping
from urllib.parse import urlparse

Record = dict[str, Any]

# A list that suddenly loses more than this is a source problem, not news.
MAXIMUM_LOSS = 0.05


class ListError(ValueError):
    """The list isn't safe to publish."""


def remove_invalid(anime_map: Mapping[str, Record]) -> tuple[dict[str, Record], list[str]]:
    """Drop the records the app can't read. One bad record would otherwise make
    it reject the whole list. Returns the rest and what was wrong."""
    kept = {}
    problems = []
    for key, anime in anime_map.items():
        if problem := _anime_problem(key, anime):
            problems.append(f"anime {key}: {problem}")
            continue
        links = {}
        for kind, songs in anime["songLinks"].items():
            valid = []
            for song in songs:
                if problem := _song_problem(song):
                    problems.append(
                        f"anime {key}, song {song.get('annSongId')}: {problem}"
                    )
                else:
                    valid.append(song)
            if valid:
                links[kind] = valid
        kept[key] = {**anime, "songLinks": links}
    return kept, problems


def count(anime_map: Mapping[str, Record]) -> dict[str, int]:
    return {
        "animeCount": len(anime_map),
        "songCount": sum(
            len(songs)
            for anime in anime_map.values()
            for songs in anime["songLinks"].values()
        ),
        "coverCount": sum("image" in anime for anime in anime_map.values()),
    }


def require_no_loss(counts: Mapping[str, int], published: Mapping[str, Any]) -> None:
    for name, new in counts.items():
        old = published.get(name, 0)
        if new < old * (1 - MAXIMUM_LOSS):
            raise ListError(f"{name} fell from {old} to {new}, so nothing was published")


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _number(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _anime_problem(key: str, anime: Record) -> str | None:
    if str(anime.get("annId")) != key:
        return "the ID doesn't match its key"
    for name in ("annId", "year", "seasonId", "malId", "aniListId", "kitsuId"):
        if not _number(anime.get(name)):
            return f"{name} is not a number"
    if not _text(anime.get("category")):
        return "no category"
    names = anime.get("names")
    if (
        not isinstance(names, list)
        or not names
        or not all(
            isinstance(entry, dict)
            and _text(entry.get("name"))
            and all(isinstance(value, str) for value in entry.values())
            for entry in names
        )
    ):
        return "unreadable names"
    main = anime.get("mainNames")
    if (
        not isinstance(main, dict)
        or not any(map(_text, main.values()))
        or not all(value is None or isinstance(value, str) for value in main.values())
    ):
        return "unreadable main names"
    for name in ("genres", "tags"):
        values = anime.get(name)
        if not isinstance(values, list) or not all(map(_text, values)):
            return f"unreadable {name}"
    if "image" in anime and urlparse(anime["image"].get("src", "")).scheme != "https":
        return "the cover is not an HTTPS link"
    return None


def _song_problem(song: Record) -> str | None:
    for name in ("songId", "annSongId", "type", "number", "globalPercent"):
        # Only openings and endings are numbered.
        if not _number(song.get(name)) and not (
            name == "number" and song.get(name) is None
        ):
            return f"{name} is not a number"
    if not _text(song.get("name")):
        return "no name"
    file_name = song.get("fileName")
    if not _text(file_name) or "/" in file_name or "\\" in file_name:
        return "the file name is not a plain file name"
    return None
