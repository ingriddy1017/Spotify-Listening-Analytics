"""
A synthetic listener for demos and tests: three years of plays shaped like a Spotify extended
streaming-history export (one row per play, with ms_played and skipped), plus genres.

Every artist, track and genre assignment is made up. The listener has realistic habits so the dashboards
have something to show: a few favourite artists, a taste that widens over time, bursts of listening to newly
discovered artists, more skips on new music, commute and evening peaks, and busier weekends.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

GENRES = ["indie pop", "alt rock", "hip hop", "r&b", "electropop", "jazz", "neo soul", "folk", "house",
          "k-pop", "ambient", "classical", "afrobeats", "shoegaze"]
_FIRST = ["Velvet", "Paper", "Neon", "Quiet", "Golden", "Static", "Lunar", "Copper", "Hollow", "Silver", "Wild",
          "Glass", "Midnight", "Coral", "Amber", "Northern", "Echo", "Saffron", "Indigo", "Marble"]
_SECOND = ["Harbor", "Lanterns", "Orchard", "Parade", "Signals", "Tides", "Rooms", "Satellites", "Gardens",
           "Weather", "Static", "Postcards", "Engines", "Comets", "Rivers", "Ghosts"]
_WORDS = ["Light", "Summer", "Run", "Blue", "Home", "Slow", "Fire", "Late", "Gold", "Shore", "Heart", "City",
          "Rain", "Dawn", "Drive", "Low", "Bloom", "Static", "Echo", "Wire"]


def make_history(seed: int = 7, start: str = "2023-01-01", end: str = "2025-12-31",
                 tz: str = "America/New_York") -> pd.DataFrame:
    """Plays happen on a local daily rhythm in `tz`; timestamps are returned in UTC like a real export."""
    rng = np.random.default_rng(seed)
    names = sorted({f"{a} {b}" for a in _FIRST for b in _SECOND})
    names = list(rng.choice(names, 140, replace=False))
    days = pd.date_range(start, end, freq="D", tz=tz)
    n_days = len(days)

    # Taste: early favourites in three genres, other genres phase in over time.
    genre_start = {g: (0 if i < 3 else int(rng.uniform(0.1, 0.85) * n_days)) for i, g in enumerate(GENRES)}
    artists = []
    for i, name in enumerate(names):
        g = GENRES[min(int(rng.exponential(3.5)), len(GENRES) - 1)] if i >= 25 else GENRES[i % 3]
        extra = list(rng.choice([x for x in GENRES if x != g], rng.integers(0, 3), replace=False))
        intro = 0 if i < 25 else max(genre_start[g], int(rng.uniform(0, 1) * n_days))
        artists.append({"name": name, "genres": ",".join([g] + extra), "intro": intro,
                        "pop": float(rng.lognormal(0, 1.0)) * (2.5 if i < 6 else 1),
                        "tracks": [f"{rng.choice(_WORDS)} {rng.choice(_WORDS)}" for _ in range(int(rng.integers(6, 22)))],
                        "length": rng.uniform(150, 290, 40)})
    pop = np.array([a["pop"] for a in artists])
    intro = np.array([a["intro"] for a in artists])

    # Hours of the day: a morning commute and a long evening peak.
    hour_w = np.array([1, .5, .3, .2, .2, .4, 1.2, 3, 3.5, 2, 1.5, 1.6, 2, 1.6, 1.5, 1.8, 2.4, 3, 3.4, 3.8, 4, 3.6, 2.8, 1.8])
    hour_w /= hour_w.sum()

    rows = []
    for d, day in enumerate(days):
        available = intro <= d
        recency = np.where(available, 1 + 5 * np.exp(-(d - intro) / 45), 0)   # new discoveries get played a lot
        w = pop * recency
        w /= w.sum()
        n = rng.poisson(38 if day.day_of_week >= 5 else 28)
        picks = rng.choice(len(artists), n, p=w)
        hours = rng.choice(24, n, p=hour_w)
        seconds = rng.integers(0, 3600, n)
        for k, h, s in zip(picks, hours, seconds):
            a = artists[k]
            t = int(rng.integers(len(a["tracks"])))
            new = d - a["intro"] < 45
            skipped = rng.random() < (0.32 if new else 0.17)
            length = a["length"][t]
            ms = int((rng.uniform(3, 28) if skipped else length * rng.uniform(.92, 1)) * 1000)
            rows.append((day + pd.Timedelta(hours=int(h), seconds=int(s)), a["name"], a["tracks"][t],
                         f"{a['name']} LP{1 + t // 8}", ms, skipped, bool(rng.random() < .4),
                         "fwdbtn" if skipped else "trackdone", a["genres"]))
    df = pd.DataFrame(rows, columns=["ts", "artist_name", "track_name", "album_name", "ms_played", "skipped",
                                     "shuffle", "reason_end", "genres"])
    df["ts"] = pd.to_datetime(df["ts"]).dt.tz_convert("UTC")
    return df.sort_values("ts").reset_index(drop=True)
