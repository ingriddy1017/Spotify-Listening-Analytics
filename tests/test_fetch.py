"""The pipeline's genre chain: Spotify first, then the free sources, then "unknown"."""
import pandas as pd

from src import fetch_data


class Forbidden(Exception):
    pass


class FakeSpotify:
    def __init__(self, single_ok):
        self.single_ok, self.single_calls = single_ok, 0

    def artists(self, ids):
        raise Forbidden("http status: 403")

    def artist(self, aid):
        self.single_calls += 1
        if not self.single_ok:
            raise Forbidden("http status: 403")
        return {"id": aid, "genres": ["synth-pop"] if aid == "a1" else []}


SAVED = pd.DataFrame({"added_at": ["2025-01-01"] * 3, "track_id": ["t1", "t2", "t3"], "track_name": ["x", "y", "z"],
                      "artist_id": ["a1", "a2", "a3"], "artist_name": ["One", "Two", "Three"]})


def test_falls_through_to_free_sources(monkeypatch):
    calls = {}

    def fake_lookup(names, sources, **kw):
        calls["names"] = names
        return {"Two": ["shoegaze"]}, {"skipped": {}, "errors": {}, "found": {"musicbrainz": 1}, "cached": 0, "not_found": 1}

    monkeypatch.setattr(fetch_data.genres, "lookup_genres", fake_lookup)
    sp = FakeSpotify(single_ok=False)
    out = fetch_data.attach_genres_to_saved_tracks(sp, SAVED, {}, fetch_data.GenreOptions(cache_path=None))
    assert sp.single_calls == 1                       # stopped at the first refusal
    assert sorted(calls["names"]) == ["One", "Three", "Two"]
    assert out["genres"].tolist() == ["unknown", "shoegaze", "unknown"]


def test_single_artist_lookup_used_when_batch_is_blocked(monkeypatch):
    monkeypatch.setattr(fetch_data.genres, "lookup_genres",
                        lambda names, sources, **kw: ({}, {"skipped": {}, "errors": {}, "found": {}, "cached": 0, "not_found": len(names)}))
    out = fetch_data.attach_genres_to_saved_tracks(FakeSpotify(single_ok=True), SAVED, {},
                                                   fetch_data.GenreOptions(cache_path=None))
    assert out.loc[0, "genres"] == "synth-pop"


def test_no_sources_means_no_lookups(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("should not be called")
    monkeypatch.setattr(fetch_data.genres, "lookup_genres", boom)
    out = fetch_data.attach_genres_to_saved_tracks(FakeSpotify(False), SAVED, {"a3": ["jazz"]},
                                                   fetch_data.GenreOptions(sources=(), cache_path=None))
    assert out["genres"].tolist() == ["unknown", "unknown", "jazz"]
