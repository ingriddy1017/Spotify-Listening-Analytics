import pandas as pd
import pytest

from src import analysis


def make_saved_tracks(genre_sequence, start="2025-01-01"):
    """Helper: build a minimal saved_tracks-shaped DataFrame from a list of
    genre strings, one per synthetic track, spaced a day apart."""
    dates = pd.date_range(start, periods=len(genre_sequence), freq="D")
    return pd.DataFrame(
        {
            "added_at": dates.astype(str),
            "track_id": [f"t{i}" for i in range(len(genre_sequence))],
            "track_name": [f"Track {i}" for i in range(len(genre_sequence))],
            "artist_id": [f"a{i % 3}" for i in range(len(genre_sequence))],
            "artist_name": [f"Artist {i % 3}" for i in range(len(genre_sequence))],
            "genres": genre_sequence,
        }
    )


def test_hhi_single_genre_is_max_concentration():
    df = make_saved_tracks(["pop"] * 10)
    hhi, shares = analysis.genre_hhi(df)
    assert hhi == pytest.approx(10000.0)
    assert shares["pop"] == 1.0


def test_hhi_even_split_is_lower_than_concentrated():
    concentrated = make_saved_tracks(["pop"] * 9 + ["jazz"])
    even = make_saved_tracks(["pop", "jazz", "rock", "folk"] * 3)

    hhi_concentrated, _ = analysis.genre_hhi(concentrated)
    hhi_even, _ = analysis.genre_hhi(even)

    assert hhi_concentrated > hhi_even


def test_interpret_hhi_bands():
    # 2023 DOJ/FTC Merger Guidelines: < 1,000 unconcentrated, 1,000-1,800 moderate, > 1,800 high
    assert "diversified" in analysis.interpret_hhi(900)
    assert "moderately" in analysis.interpret_hhi(1500)
    assert "highly concentrated" in analysis.interpret_hhi(2000)


def test_artist_frequency_counts_and_shares_sum_to_one_over_full_set():
    df = make_saved_tracks(["pop"] * 9)  # 3 artists, 3 tracks each (see helper)
    freq = analysis.artist_frequency(df, top_n=3)
    assert freq["track_count"].sum() == 9
    assert freq["share"].sum() == pytest.approx(1.0)


def test_top_n_concentration_bounds():
    df = make_saved_tracks(["pop"] * 9)
    share = analysis.top_n_concentration(df, n=10)  # n > number of artists
    assert share == pytest.approx(1.0)


def test_diversity_trend_has_one_row_per_month_present():
    # Two tracks in Jan, two in Feb
    df = make_saved_tracks(["pop", "jazz"], start="2025-01-15")
    df2 = make_saved_tracks(["pop", "jazz"], start="2025-02-15")
    combined = pd.concat([df, df2], ignore_index=True)

    trend = analysis.diversity_trend(combined)
    assert len(trend) == 2
    assert set(trend["n_tracks"]) == {2}


# ── fixes and new metrics ───────────────────────────────────────────────────────────────────────
def test_unknown_genres_are_excluded_and_reported_as_coverage():
    df = make_saved_tracks(["unknown"] * 7 + ["pop", "jazz", "rock"])
    shares, coverage = analysis.genre_shares(df)
    assert "unknown" not in shares.index
    assert coverage == pytest.approx(0.3)
    hhi, _ = analysis.genre_hhi(df)
    assert hhi == pytest.approx(10000 / 3)


def test_multi_genre_artist_splits_its_weight():
    df = make_saved_tracks(["pop"] * 5 + ["metal,heavy metal,thrash metal,speed metal,nwobhm"] * 5)
    shares, _ = analysis.genre_shares(df)
    assert shares["pop"] == pytest.approx(0.5)
    assert shares["metal"] == pytest.approx(0.1)


def test_effective_number_inverts_hhi():
    shares = pd.Series([0.25] * 4, index=list("abcd"))
    assert analysis.hhi(shares) == pytest.approx(2500)
    assert analysis.effective_number(2500) == pytest.approx(4)


def test_gini_and_lorenz():
    even = pd.Series([0.25] * 4)
    assert analysis.gini(even) == pytest.approx(0)
    skewed = pd.Series([0.97, 0.01, 0.01, 0.01])
    assert analysis.gini(skewed) > 0.7
    lc = analysis.lorenz_curve(even)
    assert lc.iloc[0].tolist() == [0, 0] and lc.iloc[-1].tolist() == [1, 1]


def test_equal_sample_size_removes_the_busy_month_bias():
    import numpy as np
    rng = np.random.default_rng(0)
    genres = [f"g{i}" for i in range(8)]
    rows = []
    for month, n in [("2025-01", 30), ("2025-02", 400)]:   # identical taste, very different activity
        for k in range(n):
            rows.append({"ts": f"{month}-{1 + k % 27:02d}", "artist_name": rng.choice(genres), "genres": "x"})
    ev = pd.DataFrame(rows)
    raw = analysis.diversity_over_time(ev, sample_size=None, min_events=1, measure="effective")
    fair = analysis.diversity_over_time(ev, sample_size=30, measure="effective")
    assert abs(fair["value"].diff().iloc[-1]) < abs(raw["value"].diff().iloc[-1])
    assert len(analysis.diversity_over_time(ev, sample_size=50)) == 1     # the 30-play month is dropped


def test_discovery_counts_first_appearances():
    ev = pd.DataFrame({"ts": ["2025-01-05", "2025-01-06", "2025-02-01", "2025-02-02"],
                       "artist_name": ["A", "B", "A", "C"]})
    d = analysis.discovery(ev)
    assert d["new_artists"].tolist() == [2, 1]
    assert d["share_new"].tolist() == [1.0, 0.5]


def test_listening_clock_shape_and_timezone():
    ev = pd.DataFrame({"ts": ["2025-01-06T13:00:00Z"], "artist_name": ["A"]})   # a Monday, 13:00 UTC
    grid = analysis.listening_clock(ev, tz="America/New_York")
    assert grid.shape == (7, 24)
    assert grid.loc["Monday", 8] == 1


def test_max_tracks_is_respected():
    from src import fetch_data

    class FakeSpotify:
        def current_user_saved_tracks(self, limit, offset):
            items = [{"added_at": "2025-01-01T00:00:00Z",
                      "track": {"id": f"t{i}", "name": "x", "artists": [{"id": "a", "name": "A"}]}}
                     for i in range(offset, min(offset + limit, 500))]
            return {"items": items, "next": "more" if offset + limit < 500 else None}

    assert len(fetch_data.get_saved_tracks(FakeSpotify(), max_tracks=120)) == 120
    assert len(fetch_data.get_saved_tracks(FakeSpotify())) == 500
