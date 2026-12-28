"""Genre lookups, tested offline against canned responses shaped like the real APIs."""
import json

import pytest

from src import genres as gl


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def json(self):
        return self.payload


class FakeSession:
    """Answers by matching a substring of the URL (plus the query for MusicBrainz searches)."""

    def __init__(self, routes):
        self.routes, self.calls, self.headers = routes, [], {}

    def get(self, url, params=None, headers=None, timeout=None):
        key = url + " " + json.dumps(params or {}, sort_keys=True)
        self.calls.append(key)
        for pattern, payload in self.routes:
            if pattern in key:
                return payload if isinstance(payload, FakeResponse) else FakeResponse(payload)
        return FakeResponse({"artists": [], "results": []})


MB_SEARCH = {"artists": [{"id": "mbid-1", "name": "Radiohead", "score": 100},
                         {"id": "mbid-x", "name": "Radiohead Tribute", "score": 70}]}
MB_ARTIST = {"genres": [{"name": "art rock", "count": 30}, {"name": "alternative rock", "count": 44},
                        {"name": "rock", "count": 19}, {"name": "electronic", "count": 14}],
             "tags": [{"name": "british", "count": 14}],
             "relations": [{"type": "wikidata", "url": {"resource": "https://www.wikidata.org/wiki/Q44190"}}]}
MB_NO_GENRES = {"artists": [{"id": "mbid-2", "name": "Obscure Band", "score": 100}]}
MB_OBSCURE = {"genres": [], "tags": [], "relations": [
    {"type": "wikidata", "url": {"resource": "https://www.wikidata.org/wiki/Q999"}}]}


def wd_row(item, label, gsl, sl=10, rank="NormalRank", **extra):
    row = {"item": "http://www.wikidata.org/entity/" + item, "label": label, "gsl": str(gsl), "sl": str(sl),
           "rank": "http://wikiba.se/ontology#" + rank, **extra}
    return {k: {"value": v} for k, v in row.items()}


WIKIDATA = {"results": {"bindings": [wd_row("Q999", "dream pop music", 20, q="Q999")]}}
# Name search: two items called "Genesis"; the better-known one (more sitelinks) wins.
WD_BY_NAME = {"results": {"bindings": [
    wd_row("Q151012", "progressive rock", 67, sl=67, name="Genesis"),
    wd_row("Q151012", "soft rock", 39, sl=67, name="Genesis"),
    wd_row("Q151012", "progressive pop", 14, sl=67, rank="PreferredRank", name="Genesis"),
    wd_row("Q151012", "art rock", 51, sl=67, name="Genesis"),
    wd_row("Q5532775", "folk rock", 58, sl=2, name="Genesis"),
    wd_row("Q26876", "pop music", 136, sl=183, name="Taylor Swift")]}}


def client(routes, contact="https://example.org/contact"):
    c = gl.Client(contact, session=FakeSession(routes))
    c.INTERVAL = {}                       # no pacing in tests
    return c


def routes():
    return [("P434", WD_BY_NAME), ("Radiohead", MB_SEARCH), ("artist/mbid-1", MB_ARTIST), ("Obscure Band", MB_NO_GENRES),
            ("artist/mbid-2", MB_OBSCURE), ("wikidata", WIKIDATA)]


def test_clean_and_rank_tags():
    assert gl.top_genres([("seen live", 99), ("Pop Music", 5), ("indie", 10), ("80s", 50), ("british", 40),
                          ("indie", 3), ("dream pop", 1), ("shoegaze", 0)]) == ["indie", "pop", "dream pop"]


def test_name_matching_ignores_case_accents_and_the():
    assert gl.normalize_name("The Beyoncé & Co.") == gl.normalize_name("beyonce and co")


def test_musicbrainz_picks_exact_match_ranks_genres_and_returns_qid():
    genres, qid = gl.musicbrainz("Radiohead", client(routes()))
    assert genres == ["alternative rock", "art rock", "rock"]
    assert qid == "Q44190"


def test_wikidata_fills_in_when_musicbrainz_has_no_genres():
    res, rep = gl.lookup_genres(["Radiohead", "Obscure Band", "Nobody Knows Us"], ["musicbrainz", "wikidata"],
                                client=client(routes()))
    assert res["Radiohead"][0] == "alternative rock"
    assert res["Obscure Band"] == ["dream pop"]
    assert rep["found"] == {"musicbrainz": 1, "wikidata": 1} and rep["not_found"] == 1


def test_cache_avoids_repeat_requests(tmp_path):
    path = tmp_path / "cache.json"
    c1 = client(routes())
    gl.lookup_genres(["Radiohead"], ["musicbrainz"], cache=gl.GenreCache(path), client=c1)
    c2 = client(routes())
    res, rep = gl.lookup_genres(["Radiohead"], ["musicbrainz"], cache=gl.GenreCache(path), client=c2)
    assert res["Radiohead"][0] == "alternative rock" and rep["cached"] == 1 and c2.session.calls == []


def test_discogs_counts_styles_across_releases():
    disc = {"results": [{"genre": ["Electronic"], "style": ["House", "Deep House"]},
                        {"genre": ["Electronic"], "style": ["Deep House"]}, {"genre": ["Electronic"], "style": []}]}
    assert gl.discogs("Some DJ", "token", client([("discogs", disc)])) == ["deep house", "house"]


def test_lastfm_drops_non_genre_tags():
    lf = {"toptags": {"tag": [{"name": "seen live", "count": 100}, {"name": "Shoegaze", "count": 90},
                              {"name": "female vocalists", "count": 80}, {"name": "dream pop", "count": 70}]}}
    assert gl.lastfm("Band", "key", client([("audioscrobbler", lf)])) == ["shoegaze", "dream pop"]


def test_wikidata_by_name_picks_best_known_item_and_ranks_genres():
    found = gl.wikidata_by_name(["Genesis", "Taylor Swift", "Nobody"], client(routes()))
    assert found["Genesis"] == ["progressive pop", "progressive rock", "art rock"]   # preferred rank first
    assert found["Taylor Swift"] == ["pop"] and "Nobody" not in found


def test_name_search_escapes_quotes():
    c = client(routes())
    gl.wikidata_by_name(['Say "Hi"'], c)
    assert '\\"Say \\\\\\"Hi\\\\\\"\\"@en' in c.session.calls[0]


def test_sources_without_credentials_are_skipped_and_wikidata_works_alone():
    c = client(routes(), contact=None)
    res, rep = gl.lookup_genres(["Genesis", "Radiohead"], gl.SOURCES, client=c)
    assert set(rep["skipped"]) == {"musicbrainz", "discogs", "lastfm"}
    assert res == {"Genesis": ["progressive pop", "progressive rock", "art rock"]}
    assert len(c.session.calls) == 1 and "P434" in c.session.calls[0]    # one Wikidata name query, nothing else


def test_a_failing_source_is_dropped_and_the_next_one_used():
    lf = {"toptags": {"tag": [{"name": "hip hop", "count": 10}]}}
    c = client([("musicbrainz", FakeResponse({}, status=500)), ("audioscrobbler", lf)])
    res, rep = gl.lookup_genres(["A", "B"], ["musicbrainz", "lastfm"], lastfm_key="k", client=c)
    assert "musicbrainz" in rep["errors"] and res == {"A": ["hip hop"], "B": ["hip hop"]}
    assert sum("musicbrainz" in call for call in c.session.calls) == 1     # gave up after the first error
