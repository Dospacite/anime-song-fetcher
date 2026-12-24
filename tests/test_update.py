"""Runs whole updates against fake services."""

from contextlib import redirect_stderr, redirect_stdout
import gzip
import io
import json
from pathlib import Path
import re
import tempfile
import unittest

from anime_song_fetcher import cli, sources
from anime_song_fetcher.http_client import RequestError
from anime_song_fetcher.release import LIST_NAME


class Services:
    """Answers like the real services, through their real parsers."""

    def __init__(self) -> None:
        self.source = "20260105000000-1"
        self.anime = {
            1: {"year": 1999, "names": ["Angel Links"], "songs": [100]},
            2: {"year": 2004, "names": ["Chobits"], "songs": [200, 201]},
        }
        self.no_audio: set[int] = set()
        self.covers = {11: "https://covers/1.jpg", 12: "https://covers/2.jpg"}
        self.pictures = {}
        self.down: set[str] = set()
        self.releases: dict[str, bytes] = {}
        self.asked: list[tuple[str, list[int]]] = []

    def _check(self, name: str, ids: list[int]) -> None:
        self.asked.append((name, ids))
        if name in self.down:
            raise RequestError(f"{name} is down")

    def get(self, url, parse=json.loads, *, limiter=None):
        if url in self.releases:
            return parse(self.releases[url])
        if url.startswith(sources.AMQ_LIST_URL):
            return parse(self._amq())
        if url == sources.ANISONGDB_LINKS_URL:
            return parse(json.dumps(self._links()).encode())
        ids = [int(value) for value in re.findall(r"\d+", url.partition("?anime=")[2])]
        # The real service ignores everything after an encoded slash.
        self._check("ann", ids[:1] if "%2F" in url else ids)
        body = "".join(
            f'<anime id="{i}"><info type="Picture" src="{self.pictures[i]}" '
            'width="200" height="150"/></anime>'
            for i in ids
            if i in self.pictures
        )
        return parse(f"<ann>{body}</ann>".encode())

    def post(self, url, payload, parse=json.loads, *, limiter=None):
        if url == sources.ANISONGDB_SONGS_URL:
            self._check("anisongdb", payload["ann_ids"])
            return parse(json.dumps(self._songs(payload["ann_ids"])).encode())
        ids = payload["variables"]["ids"]
        self._check("anilist", ids)
        media = [
            {
                "id": i,
                "genres": ["Comedy"],
                "tags": [{"name": "Space", "rank": 80}, {"name": "Dog", "rank": 5}],
                "coverImage": {"extraLarge": self.covers.get(i)},
            }
            for i in ids
        ]
        return parse(json.dumps({"data": {"Page": {"media": media}}}).encode())

    def _amq(self) -> bytes:
        song_ids = [song for anime in self.anime.values() for song in anime["songs"]]
        return json.dumps(
            {
                "masterListId": self.source,
                "animeMap": {
                    str(i): {
                        "annId": i,
                        "category": {"name": "TV", "number": None},
                        "year": anime["year"],
                        "seasonId": 1,
                        "names": [
                            {"name": n, "language": "EN"} for n in anime["names"]
                        ],
                        "mainNames": {"EN": (anime["names"] or [None])[0], "JA": None},
                        "songLinks": {
                            "OP": [
                                {
                                    "songId": song,
                                    "annSongId": song,
                                    "type": 1,
                                    "number": n,
                                    "uploaded": 1,
                                }
                                for n, song in enumerate(anime["songs"], 1)
                            ],
                            "ED": [],
                        },
                    }
                    for i, anime in self.anime.items()
                },
                "songMap": {
                    str(s): {"name": f"Song {s}", "songArtistId": 5} for s in song_ids
                },
                "artistMap": {"5": {"name": "The Artist"}},
                "groupMap": {"6": {"name": "The Group"}},
            }
        ).encode()

    def _links(self) -> dict:
        return {
            str(i): {"linked_ids": {"myanimelist": i + 20, "anilist": i + 10}}
            for i in self.anime
        }

    def _songs(self, ann_ids: list[int]) -> list:
        return [
            {
                "annId": i,
                "annSongId": song,
                "amqSongId": song,
                "songDifficulty": 41.6,
                "audio": None if song in self.no_audio else f"{song}.mp3",
            }
            for i in ann_ids
            for song in self.anime[i]["songs"]
        ]


class UpdateTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.services = Services()

    def run_update(self, *flags: str, status: int = 0) -> str:
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            result = cli.main(
                [
                    "update",
                    "--manifest",
                    str(self.folder / "version.json"),
                    "--output",
                    str(self.folder / "dist"),
                    *flags,
                ],
                self.services,
            )
        self.assertEqual(result, status, output.getvalue())
        manifest = self.manifest
        if manifest:
            packed = (self.folder / "dist" / LIST_NAME).read_bytes()
            self.services.releases[manifest["url"]] = packed
        return output.getvalue()

    @property
    def manifest(self) -> dict:
        path = self.folder / "version.json"
        return json.loads(path.read_text()) if path.exists() else {}

    @property
    def anime(self) -> dict:
        packed = (self.folder / "dist" / LIST_NAME).read_bytes()
        return json.loads(gzip.decompress(packed))["animeMap"]

    def next_source(self) -> None:
        self.services.source = "20260112000000-1"
        self.services.asked.clear()

    def test_writes_what_the_app_reads(self) -> None:
        self.run_update()
        self.assertEqual(
            self.anime["1"],
            {
                "annId": 1,
                "category": "TV",
                "year": 1999,
                "seasonId": 1,
                "names": [{"name": "Angel Links", "language": "EN"}],
                "mainNames": {"EN": "Angel Links", "JA": None},
                "malId": 21,
                "aniListId": 11,
                "kitsuId": -1,
                "genres": ["Comedy"],
                "tags": ["Space"],
                "image": {"src": "https://covers/1.jpg", "width": 460},
                "imageSource": "anilist",
                "songLinks": {
                    "OP": [
                        {
                            "songId": 100,
                            "annSongId": 100,
                            "type": 1,
                            "number": 1,
                            "name": "Song 100",
                            "fileName": "100.mp3",
                            "globalPercent": 42,
                            "songArtistName": "The Artist",
                        }
                    ]
                },
            },
        )
        self.assertEqual(self.manifest["version"], 1)
        self.assertEqual(self.manifest["sourceVersion"], "20260105000000-1")
        self.assertEqual(self.manifest["songCount"], 3)

    def test_does_nothing_until_the_source_changes(self) -> None:
        self.run_update()
        self.services.asked.clear()
        self.assertIn("Nothing changed", self.run_update())
        # AMQ sometimes goes back to an older list.
        self.services.source = "20260101000000-9"
        self.assertIn("older than", self.run_update())
        self.assertIn("older than", self.run_update("--force"))
        self.assertEqual(self.services.asked, [])
        self.assertEqual(self.manifest["version"], 1)

    def test_a_new_source_with_the_same_songs_is_not_published(self) -> None:
        self.run_update()
        self.next_source()
        self.assertIn("Nothing changed", self.run_update())
        self.assertEqual(self.manifest["version"], 1)

    def test_only_looks_up_what_needs_it(self) -> None:
        # Neither of these is due for its regular check this week.
        week = cli.date.today().toordinal() // 7 % 26
        first, second, new = ((week + step) % 26 + 26 for step in (1, 2, 3))
        self.services.anime = {
            first: {"year": 1999, "names": ["A"], "songs": [1]},
            second: {"year": 1999, "names": ["B"], "songs": [2]},
        }
        self.services.covers = {
            i + 10: f"https://covers/{i}.jpg" for i in (first, second, new)
        }
        self.run_update()
        self.next_source()
        self.services.anime[new] = {"year": 1999, "names": ["C"], "songs": [3]}
        self.run_update()
        asked = dict(self.services.asked)
        self.assertEqual(asked["anilist"], [new + 10])
        self.assertNotIn("ann", asked)
        self.assertEqual(len(self.anime), 3)
        self.assertTrue(all("image" in anime for anime in self.anime.values()))

        self.services.asked.clear()
        self.run_update("--full")
        self.assertEqual(len(dict(self.services.asked)["anilist"]), 3)

    def test_ann_pictures_fill_in_for_missing_covers(self) -> None:
        self.services.covers = {}
        self.services.pictures = {1: "https://ann/1.jpg", 2: "https://ann/2.jpg"}
        self.run_update()
        # Both arrive, although they were requested together.
        self.assertEqual(self.services.asked[-1], ("ann", [1, 2]))
        self.assertEqual(self.anime["2"]["image"]["src"], "https://ann/2.jpg")
        self.assertEqual(self.anime["2"]["imageSource"], "ann")

        self.services.covers = {12: "https://covers/2.jpg"}
        self.run_update("--full")
        self.assertEqual(self.anime["1"]["image"]["src"], "https://ann/1.jpg")
        self.assertEqual(self.anime["2"]["image"]["src"], "https://covers/2.jpg")

    def test_an_anilist_outage_keeps_the_published_details(self) -> None:
        self.run_update()
        self.next_source()
        self.services.down = {"anilist", "ann"}
        self.services.anime[3] = {"year": 2026, "names": ["New"], "songs": [300]}
        self.assertIn("::warning::AniList stopped", self.run_update("--full"))
        self.assertEqual(self.anime["1"]["genres"], ["Comedy"])
        self.assertEqual(self.anime["1"]["image"]["src"], "https://covers/1.jpg")
        self.assertEqual(self.anime["3"]["songLinks"]["OP"][0]["fileName"], "300.mp3")
        # The next run fills in the rest.
        self.services.down = set()
        self.services.covers[13] = "https://covers/3.jpg"
        self.run_update("--force")
        self.assertEqual(self.anime["3"]["image"]["src"], "https://covers/3.jpg")

    def test_without_song_details_nothing_is_published(self) -> None:
        self.run_update()
        self.next_source()
        self.services.down = {"anisongdb"}
        self.assertIn("::error::", self.run_update(status=1))
        self.assertEqual(self.manifest["version"], 1)

    def test_a_sudden_loss_of_songs_is_not_published(self) -> None:
        self.run_update()
        self.next_source()
        self.services.no_audio = {200}
        self.assertIn("songCount fell from 3 to 2", self.run_update(status=1))
        self.assertEqual(self.manifest["version"], 1)

    def test_one_unreadable_anime_does_not_stop_the_update(self) -> None:
        self.services.anime[3] = {"year": 2026, "names": [], "songs": [300]}
        self.assertIn("Left out anime 3: unreadable names", self.run_update())
        self.assertEqual(list(self.anime), ["1", "2"])

    def test_songs_without_audio_are_left_out(self) -> None:
        self.services.no_audio = {100}
        self.run_update()
        # Its titles still count as answers.
        self.assertEqual(self.anime["1"]["songLinks"], {})


if __name__ == "__main__":
    unittest.main()
