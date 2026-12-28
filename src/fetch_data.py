"""
Fetch the current user's data from the Spotify Web API and shape it into
pandas DataFrames. Each function hits one endpoint family, so if Spotify
adds/removes access to a given endpoint, only that function is affected.

Field access throughout uses .get() with fallbacks rather than direct
indexing (playlist["tracks"]["total"], etc.) - Spotify has changed response
shapes and dropped fields more than once in 2025-2026 (see
NOTES_ON_API_ACCESS.md), and a missing field here shouldn't crash the whole
pipeline.
"""

import os
from dataclasses import dataclass
from typing import Optional

import pandas as pd

from . import genres

TOP_ARTIST_TIME_RANGES = ("short_term", "medium_term", "long_term")


def _first_artist_name(track: dict) -> str:
    artists = track.get("artists") or []
    return artists[0].get("name", "unknown") if artists else "unknown"


def _first_artist_id(track: dict):
    artists = track.get("artists") or []
    return artists[0].get("id") if artists else None


def get_top_artists(sp, time_range: str = "medium_term", limit: int = 50) -> pd.DataFrame:
    """Current user's top artists for a single time_range
    (short_term/medium_term/long_term). See get_top_artists_all_ranges for
    combined coverage across all three."""
    results = sp.current_user_top_artists(limit=limit, time_range=time_range)
    rows = []
    for rank, artist in enumerate(results.get("items", []), start=1):
        genres = artist.get("genres") or ["unknown"]
        rows.append(
            {
                "rank": rank,
                "artist_id": artist.get("id"),
                "artist_name": artist.get("name", "unknown"),
                "genres": ",".join(genres),
                "time_range": time_range,
            }
        )
    return pd.DataFrame(rows)


def get_top_artists_all_ranges(sp, limit: int = 50) -> pd.DataFrame:
    """Top artists across all three time ranges Spotify exposes
    (short/medium/long term), combined into one DataFrame.

    This is the main lever for getting *more* usable data out of an
    account within Development Mode's limits: it's three separate,
    fully-allowed calls rather than one, and each range can surface
    different artists - which meaningfully widens the genre coverage
    used for the saved-tracks analysis, especially now that the batch
    `GET /artists` lookup is blocked (see attach_genres_to_saved_tracks).
    """
    frames = []
    for time_range in TOP_ARTIST_TIME_RANGES:
        try:
            frames.append(get_top_artists(sp, time_range=time_range, limit=limit))
        except Exception as exc:  # noqa: BLE001 - one range failing shouldn't lose the others
            print(f"Warning: could not fetch top artists for {time_range} ({exc}).")
    if not frames:
        return pd.DataFrame(columns=["rank", "artist_id", "artist_name", "genres", "time_range"])
    return pd.concat(frames, ignore_index=True)


def get_top_tracks(sp, time_range: str = "medium_term", limit: int = 50) -> pd.DataFrame:
    """Current user's top tracks."""
    results = sp.current_user_top_tracks(limit=limit, time_range=time_range)
    rows = []
    for rank, track in enumerate(results.get("items", []), start=1):
        album = track.get("album") or {}
        rows.append(
            {
                "rank": rank,
                "track_id": track.get("id"),
                "track_name": track.get("name", "unknown"),
                "artist_name": _first_artist_name(track),
                "album_name": album.get("name", "unknown"),
                "release_date": album.get("release_date"),
            }
        )
    return pd.DataFrame(rows)


def get_saved_tracks(sp, max_tracks: Optional[int] = None) -> pd.DataFrame:
    """Current user's saved ("liked") tracks, paginated, with the date each
    was added - this is what powers the diversity-over-time analysis.

    max_tracks=None (the default) pulls your entire library. Pass a number
    to cap it (useful for a quick test run on a large library).
    """
    rows = []
    limit = 50
    offset = 0
    while True:
        page = sp.current_user_saved_tracks(limit=limit, offset=offset)
        items = page.get("items", [])
        if not items:
            break
        for item in items:
            track = item.get("track") or {}
            rows.append(
                {
                    "added_at": item.get("added_at"),
                    "track_id": track.get("id"),
                    "track_name": track.get("name", "unknown"),
                    "artist_id": _first_artist_id(track),
                    "artist_name": _first_artist_name(track),
                }
            )
        offset += limit
        if max_tracks is not None and len(rows) >= max_tracks:
            break
        if page.get("next") is None:
            break
    if max_tracks is not None:
        rows = rows[:max_tracks]          # pages come in 50s; don't return more than asked for
    return pd.DataFrame(rows)


def get_playlists(sp, limit: int = 50) -> pd.DataFrame:
    """Current user's own playlists (metadata only).

    Track count is read defensively: Spotify's Development Mode response
    has dropped/renamed fields like this before, so a missing "tracks" key
    (or a missing "total" inside it) falls back to None rather than
    crashing the whole fetch.
    """
    results = sp.current_user_playlists(limit=limit)
    rows = []
    for playlist in results.get("items", []):
        tracks_field = playlist.get("tracks") or {}
        track_count = tracks_field.get("total") if isinstance(tracks_field, dict) else None
        rows.append(
            {
                "playlist_id": playlist.get("id"),
                "playlist_name": playlist.get("name", "unknown"),
                "track_count": track_count,
                "public": playlist.get("public"),
            }
        )
    return pd.DataFrame(rows)


@dataclass
class GenreOptions:
    """Where to look for genres Spotify won't provide (see src/genres.py). Defaults read the environment:
    GENRE_LOOKUP_CONTACT (needed by MusicBrainz), DISCOGS_TOKEN, LASTFM_API_KEY, GENRE_SOURCES."""

    sources: tuple = ("musicbrainz", "wikidata", "discogs", "lastfm")
    contact: Optional[str] = None
    discogs_token: Optional[str] = None
    lastfm_key: Optional[str] = None
    cache_path: Optional[str] = "data/genre_cache.json"

    @classmethod
    def from_env(cls, cache_path: Optional[str] = "data/genre_cache.json") -> "GenreOptions":
        src = os.getenv("GENRE_SOURCES")
        return cls(sources=tuple(x.strip() for x in src.split(",")) if src else cls.sources,
                   contact=os.getenv("GENRE_LOOKUP_CONTACT") or None, discogs_token=os.getenv("DISCOGS_TOKEN") or None,
                   lastfm_key=os.getenv("LASTFM_API_KEY") or None, cache_path=cache_path)


def _spotify_single_artist_genres(sp, missing_ids: list, artists_genre_map: dict) -> None:
    """GET /artists/{id}, one artist at a time. Used when the batch endpoint is blocked; stops at the first
    refusal, since a 403 for one artist means the endpoint is blocked for all."""
    found = 0
    for aid in missing_ids:
        if aid in artists_genre_map:
            continue
        try:
            artist = sp.artist(aid) or {}
        except Exception as exc:  # noqa: BLE001 - spotipy raises SpotifyException; any failure ends this stage
            print(f"Single-artist lookup unavailable ({exc}); moving on to the free genre sources.")
            break
        if artist.get("genres"):
            artists_genre_map[aid] = artist["genres"]
            found += 1
    if found:
        print(f"Spotify single-artist lookup: genres for {found} artist(s).")


def attach_genres_to_saved_tracks(
    sp, saved_tracks_df: pd.DataFrame, artists_genre_map: dict, options: Optional[GenreOptions] = None
) -> pd.DataFrame:
    """Add a `genres` column to saved tracks. Tries, in order, only for artists still missing:
      1. artists_genre_map (seeded from your top-artists pull - free)
      2. Spotify's batch GET /artists (403 in Development Mode since 2026 - skipped if so)
      3. Spotify's single-artist GET /artists/{id} (skipped at the first refusal)
      4. Free and keyed sources in src/genres.py: MusicBrainz, Wikidata, Discogs, Last.fm
      5. "unknown"
    """
    df = saved_tracks_df.copy()
    options = options or GenreOptions.from_env()
    missing_ids = [aid for aid in df["artist_id"].dropna().unique() if aid not in artists_genre_map]

    batch_blocked = False
    for i in range(0, len(missing_ids), 50):
        try:
            artists = sp.artists(missing_ids[i : i + 50]).get("artists", [])
        except Exception as exc:  # noqa: BLE001 - endpoint may be 403 in Dev Mode
            print(f"Batch artist lookup unavailable ({exc}); trying single-artist lookups.")
            batch_blocked = True
            break
        for artist in artists:
            if artist and artist.get("id") and artist.get("genres"):
                artists_genre_map[artist["id"]] = artist["genres"]
    if batch_blocked:
        _spotify_single_artist_genres(sp, missing_ids, artists_genre_map)

    still = df[~df["artist_id"].isin(artists_genre_map.keys())][["artist_id", "artist_name"]].drop_duplicates()
    if not still.empty and options.sources:
        names = still["artist_name"].dropna().unique().tolist()
        print(f"Looking up genres for {len(names)} artist(s) via {', '.join(options.sources)} ...")
        found, report = genres.lookup_genres(
            names, options.sources, contact=options.contact, discogs_token=options.discogs_token,
            lastfm_key=options.lastfm_key, cache=genres.GenreCache(options.cache_path))
        for source, why in report["skipped"].items():
            print(f"  skipped {source}: {why}")
        for source, err in report["errors"].items():
            print(f"  {source} stopped early: {err}")
        print(f"  found: {report['found']}; from cache: {report['cached']}; still unknown: {report['not_found']}")
        for row in still.itertuples():
            if row.artist_name in found:
                artists_genre_map[row.artist_id] = found[row.artist_name]

    df["genres"] = df["artist_id"].map(lambda aid: ",".join(artists_genre_map.get(aid, ["unknown"])))
    return df


def build_artist_genre_map(top_artists_df: pd.DataFrame) -> dict:
    """artist_id -> [genres] lookup, seeded from the top-artists pull to
    minimize extra API calls. Safe to build from a multi-time-range
    DataFrame (get_top_artists_all_ranges) - duplicate artist_ids across
    ranges just overwrite with the same genres."""
    return {
        row.artist_id: row.genres.split(",") if row.genres else ["unknown"]
        for row in top_artists_df.itertuples()
        if pd.notna(row.artist_id)
    }


def save_all(
    sp,
    data_dir: str = "data",
    max_tracks: Optional[int] = None,
    genre_options: Optional[GenreOptions] = None,
) -> dict:
    """Fetch everything this project needs and write it to CSVs in data_dir.
    Returns the DataFrames for immediate use as well. Each source is fetched
    independently and wrapped so one failing endpoint doesn't take down the
    others - failures print a warning and fall back to an empty DataFrame
    with the expected columns.

    max_tracks: cap on saved tracks fetched (None = your whole library).
    genre_options: where to look for genres Spotify won't provide (default: GenreOptions.from_env()).
    """

    def _safe(label, fn, empty_columns):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - deliberately broad: keep pipeline alive
            print(f"Warning: could not fetch {label} ({exc}). Continuing without it.")
            return pd.DataFrame(columns=empty_columns)

    top_artists = _safe(
        "top artists",
        lambda: get_top_artists_all_ranges(sp),
        ["rank", "artist_id", "artist_name", "genres", "time_range"],
    )
    top_tracks = _safe(
        "top tracks",
        lambda: get_top_tracks(sp),
        ["rank", "track_id", "track_name", "artist_name", "album_name", "release_date"],
    )
    saved_tracks = _safe(
        "saved tracks",
        lambda: get_saved_tracks(sp, max_tracks=max_tracks),
        ["added_at", "track_id", "track_name", "artist_id", "artist_name"],
    )
    playlists = _safe(
        "playlists", lambda: get_playlists(sp), ["playlist_id", "playlist_name", "track_count", "public"]
    )

    if not saved_tracks.empty:
        genre_map = build_artist_genre_map(top_artists) if not top_artists.empty else {}
        try:
            saved_tracks = attach_genres_to_saved_tracks(
                sp, saved_tracks, genre_map, options=genre_options
            )
        except Exception as exc:  # noqa: BLE001 - keep pipeline alive on any genre-lookup failure
            print(f"Warning: genre attachment failed entirely ({exc}). Using 'unknown' for all genres.")
            saved_tracks["genres"] = "unknown"
    else:
        saved_tracks["genres"] = []

    os.makedirs(data_dir, exist_ok=True)
    top_artists.to_csv(f"{data_dir}/top_artists.csv", index=False)
    top_tracks.to_csv(f"{data_dir}/top_tracks.csv", index=False)
    saved_tracks.to_csv(f"{data_dir}/saved_tracks.csv", index=False)
    playlists.to_csv(f"{data_dir}/playlists.csv", index=False)

    return {
        "top_artists": top_artists,
        "top_tracks": top_tracks,
        "saved_tracks": saved_tracks,
        "playlists": playlists,
    }
