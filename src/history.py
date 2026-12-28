"""
Turn Spotify data into one events table the analysis can use.

Two sources are supported:

1. **A Spotify data export** (Account > Privacy settings > Download your data). Both formats work:
   - "Extended streaming history" (Streaming_History_Audio_*.json): every play since the account was created,
     with `ts`, `ms_played`, `master_metadata_album_artist_name`, `skipped`, ...
   - "Account data" (StreamingHistory_music_*.json or StreamingHistory*.json): the last year, with
     `endTime`, `artistName`, `trackName`, `msPlayed`.
   The JSON files can be uploaded directly or inside the .zip Spotify sends.
   Identifying fields (IP address, country, device, username) are dropped as soon as the file is read.

2. **The CSVs written by main.py** (saved_tracks.csv, top_artists.csv). Saved tracks become events dated when
   each track was saved; either file can also supply genres for a streaming-history upload.
"""

from __future__ import annotations

import io
import json
import zipfile

import pandas as pd

from .analysis import UNKNOWN

EVENT_COLUMNS = ["ts", "artist_name", "track_name", "album_name", "ms_played", "skipped", "shuffle",
                 "reason_end", "genres"]

# Never kept: they identify the person or their devices and are not needed for any analysis.
SENSITIVE = {"ip_addr", "ip_addr_decrypted", "conn_country", "user_agent_decrypted", "username", "platform",
             "offline_timestamp", "incognito_mode", "offline"}

EXTENDED = {"ts": "ts", "master_metadata_album_artist_name": "artist_name",
            "master_metadata_track_name": "track_name", "master_metadata_album_album_name": "album_name",
            "ms_played": "ms_played", "skipped": "skipped", "shuffle": "shuffle", "reason_end": "reason_end"}
ACCOUNT = {"endTime": "ts", "artistName": "artist_name", "trackName": "track_name", "msPlayed": "ms_played"}


class UnsupportedFile(ValueError):
    """Raised for an upload that is not a Spotify export or a pipeline CSV."""


def read_upload(name: str, data: bytes) -> dict[str, list]:
    """Return {"history": [records...], "csv": [DataFrames...]} from one uploaded file."""
    lower = name.lower()
    out: dict[str, list] = {"history": [], "csv": []}
    if lower.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for member in z.namelist():
                base = member.rsplit("/", 1)[-1].lower()
                if base.endswith(".json") and "streaming" in base and "video" not in base:
                    out["history"] += _records(z.read(member), member)
        if not out["history"]:
            raise UnsupportedFile(f"{name}: no streaming-history JSON files inside the zip.")
    elif lower.endswith(".json"):
        out["history"] += _records(data, name)
    elif lower.endswith(".csv"):
        out["csv"].append(pd.read_csv(io.BytesIO(data)))
    else:
        raise UnsupportedFile(f"{name}: upload .json or .zip files from a Spotify export, or the pipeline's .csv files.")
    return out


def _records(data: bytes, name: str) -> list[dict]:
    try:
        records = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UnsupportedFile(f"{name}: not valid JSON ({exc}).") from exc
    if not isinstance(records, list):
        raise UnsupportedFile(f"{name}: expected a list of plays.")
    return [{k: v for k, v in r.items() if k not in SENSITIVE} for r in records if isinstance(r, dict)]


def history_events(records: list[dict]) -> pd.DataFrame:
    """Normalize streaming-history records (either export format) to the events table. Podcast episodes,
    audiobooks and plays without an artist are dropped."""
    if not records:
        return pd.DataFrame(columns=EVENT_COLUMNS)
    raw = pd.DataFrame.from_records(records)
    if "ts" in raw.columns and "master_metadata_album_artist_name" in raw.columns:
        df = raw[[c for c in EXTENDED if c in raw.columns]].rename(columns=EXTENDED)
    elif {"endTime", "artistName", "msPlayed"} <= set(raw.columns):
        df = raw[[c for c in ACCOUNT if c in raw.columns]].rename(columns=ACCOUNT)
        df["ts"] = pd.to_datetime(df["ts"], utc=True)          # account data is already in UTC, minute precision
    else:
        raise UnsupportedFile("These JSON files are not Spotify streaming history (no artist or timestamp fields).")
    df["ts"] = pd.to_datetime(df["ts"], utc=True, errors="coerce")
    df = df.dropna(subset=["ts", "artist_name"])
    df = df[df["artist_name"].astype(str).str.strip() != ""]
    for col in EVENT_COLUMNS:
        if col not in df.columns:
            df[col] = pd.NA
    df["genres"] = UNKNOWN
    df = df.drop_duplicates(subset=["ts", "artist_name", "track_name", "ms_played"])
    return df[EVENT_COLUMNS].sort_values("ts").reset_index(drop=True)


def saved_track_events(saved_tracks: pd.DataFrame) -> pd.DataFrame:
    """The pipeline's saved_tracks.csv as events dated when each track was saved."""
    if not {"added_at", "artist_name"} <= set(saved_tracks.columns):
        raise UnsupportedFile("saved_tracks.csv needs added_at and artist_name columns.")
    df = saved_tracks.rename(columns={"added_at": "ts"}).copy()
    df["ts"] = pd.to_datetime(df["ts"], utc=True, errors="coerce")
    for col in EVENT_COLUMNS:
        if col not in df.columns:
            df[col] = pd.NA
    df["genres"] = df["genres"].fillna(UNKNOWN)
    return df.dropna(subset=["ts"])[EVENT_COLUMNS].sort_values("ts").reset_index(drop=True)


def genre_map(frames: list[pd.DataFrame]) -> dict[str, str]:
    """artist name (lower case) -> comma-separated genres, from any pipeline CSV with artist_name and genres."""
    out: dict[str, str] = {}
    for f in frames:
        if {"artist_name", "genres"} <= set(f.columns):
            for name, genres in zip(f["artist_name"], f["genres"]):
                if isinstance(name, str) and isinstance(genres, str) and genres.strip().lower() != UNKNOWN:
                    out.setdefault(name.strip().lower(), genres)
    return out


def attach_genres(events: pd.DataFrame, genres_by_artist: dict[str, str]) -> pd.DataFrame:
    """Fill unknown genres from the artist map. Events that already have a genre keep it."""
    if not genres_by_artist:
        return events
    out = events.copy()
    looked_up = out["artist_name"].astype(str).str.strip().str.lower().map(genres_by_artist)
    unknown = out["genres"].fillna(UNKNOWN).eq(UNKNOWN)
    out.loc[unknown & looked_up.notna(), "genres"] = looked_up
    return out


def load_uploads(files: list[tuple[str, bytes]]) -> tuple[pd.DataFrame, str, list[str]]:
    """Combine uploaded files into (events, kind, notes). kind is "plays" for streaming history or "saves" for
    a saved-tracks CSV. Raises UnsupportedFile if nothing usable was uploaded."""
    history, csvs, notes = [], [], []
    for name, data in files:
        part = read_upload(name, data)
        history += part["history"]
        csvs += part["csv"]
    gmap = genre_map(csvs)
    if history:
        events = history_events(history)
        if gmap:
            events = attach_genres(events, gmap)
            notes.append(f"Genres for {len(gmap):,} artists were taken from the uploaded pipeline CSVs.")
        return events, "plays", notes
    saved = [c for c in csvs if "added_at" in c.columns]
    if saved:
        events = attach_genres(saved_track_events(pd.concat(saved, ignore_index=True)), gmap)
        return events, "saves", notes
    raise UnsupportedFile("No streaming history or saved_tracks.csv found in the upload.")
