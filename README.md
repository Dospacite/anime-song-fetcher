# Anime song fetcher

This repository builds the song list for the Anime Song Quiz app. GitHub Actions
checks for new songs every Monday and publishes a new list when something has
changed.

## Files

| File | Contents |
| --- | --- |
| [`version.json`](version.json) | Version number, download link and totals. The app reads this first. |
| `anime-songs.json.gz` | The list, attached to each [release](https://github.com/Dospacite/anime-song-fetcher/releases). |

```
https://raw.githubusercontent.com/Dospacite/anime-song-fetcher/main/version.json
```

The app downloads the list from the `url` in `version.json` when `version` or
`sourceVersion` differs from the copy it has. Old releases stay available.

## How an update works

1. Download the Anime Music Quiz song list. Stop if its ID hasn't changed.
2. Get file names and difficulty for every song from AniSongDB.
3. Look up genres, tags and covers for the anime that need it. The rest is taken
   from the published list.
4. Check the result, publish it as a release, and then update `version.json`.

An anime is looked up again if it is new, has something missing, or is from this
year or last year. The others take turns, so each one is checked about twice a
year. A weekly update takes about a minute.

Nothing is published when AniSongDB is down, or when the number of anime, songs
or covers falls by more than 5%. If AniList or Anime News Network is down, the
update keeps the details it already has and tries again the next time.

## Run it yourself

It needs Python 3.11 or later and no other packages.

```bash
python3 -m anime_song_fetcher update          # build if the source has changed
python3 -m anime_song_fetcher update --force  # build anyway
python3 -m anime_song_fetcher update --full   # look up every anime again
python3 -m unittest discover -s tests
```

The list is written to `dist/`, and `version.json` is updated. `--force` and
`--full` are also options in the **Update song list** workflow on the Actions
tab.

## Sources

| Source | Used for |
| --- | --- |
| [Anime Music Quiz](https://animemusicquiz.com) | Anime, titles, songs and artists |
| [AniSongDB](https://anisongdb.com) | Song file names, difficulty, and MyAnimeList, AniList and Kitsu IDs |
| [AniList](https://anilist.co) | Genres, tags and covers |
| [Anime News Network](https://www.animenewsnetwork.com) | Covers for anime without one on AniList |
