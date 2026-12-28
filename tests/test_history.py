import io
import json
import zipfile

import pandas as pd
import pytest

from src import history

EXTENDED = [
    {"ts": "2024-03-01T08:00:00Z", "ms_played": 200000, "master_metadata_track_name": "Song",
     "master_metadata_album_artist_name": "Band", "master_metadata_album_album_name": "LP", "skipped": False,
     "shuffle": True, "reason_end": "trackdone", "ip_addr": "203.0.113.7", "conn_country": "US",
     "platform": "ios", "username": "someone"},
    {"ts": "2024-03-01T09:00:00Z", "ms_played": 5000, "master_metadata_track_name": None,
     "master_metadata_album_artist_name": None, "episode_name": "A podcast", "ip_addr": "203.0.113.7"},
]
ACCOUNT = [{"endTime": "2024-03-01 08:03", "artistName": "Band", "trackName": "Song", "msPlayed": 180000}]


def test_extended_history_drops_podcasts_and_identifying_fields():
    out = history.read_upload("Streaming_History_Audio_2024.json", json.dumps(EXTENDED).encode())
    assert all("ip_addr" not in r and "username" not in r for r in out["history"])
    ev = history.history_events(out["history"])
    assert len(ev) == 1 and ev.loc[0, "artist_name"] == "Band"
    assert list(ev.columns) == history.EVENT_COLUMNS


def test_account_history_format():
    ev = history.history_events(ACCOUNT)
    assert ev.loc[0, "ms_played"] == 180000
    assert str(ev.loc[0, "ts"].tz) == "UTC"


def test_zip_upload_and_genre_map_from_pipeline_csv():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Spotify Extended Streaming History/Streaming_History_Audio_2024_0.json", json.dumps(EXTENDED))
        z.writestr("Spotify Extended Streaming History/Streaming_History_Video_2024.json", "[]")
    top = pd.DataFrame({"artist_name": ["Band"], "genres": ["shoegaze,dream pop"]}).to_csv(index=False).encode()
    events, kind, notes = history.load_uploads([("my_spotify_data.zip", buf.getvalue()), ("top_artists.csv", top)])
    assert kind == "plays" and events.loc[0, "genres"] == "shoegaze,dream pop" and notes


def test_saved_tracks_csv_becomes_save_events():
    saved = pd.DataFrame({"added_at": ["2025-01-01T00:00:00Z"], "artist_name": ["Band"], "track_name": ["Song"],
                          "genres": ["unknown"]}).to_csv(index=False).encode()
    events, kind, _ = history.load_uploads([("saved_tracks.csv", saved)])
    assert kind == "saves" and len(events) == 1


def test_unsupported_upload_is_rejected():
    with pytest.raises(history.UnsupportedFile):
        history.read_upload("photo.png", b"x")
    with pytest.raises(history.UnsupportedFile):
        history.history_events([{"foo": 1}])
