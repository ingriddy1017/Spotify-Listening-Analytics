"""
Concentration and diversity metrics for listening data.

Everything works on an *events* table: one row per play (from a streaming-history export) or per saved track
(from the API pipeline), with at least `ts`, `artist_name` and optionally `genres` (comma-separated),
`track_name`, `ms_played`, `skipped`.

Two economics ideas anchor the project:
  - Herfindahl-Hirschman Index (HHI): concentration of listening across artists or genres, and its
    "effective number" (10,000 / HHI), the number of equally-played artists that would give the same HHI.
  - Shannon diversity, compared across months at an equal sample size so busy months don't look more
    diverse just because they have more plays.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

UNKNOWN = "unknown"

# 2023 U.S. DOJ/FTC Merger Guidelines bands (the 2010 bands were 1,500 / 2,500).
HHI_MODERATE, HHI_HIGH = 1000, 1800


# ── shares and concentration ─────────────────────────────────────────────────────────────────────
def label_shares(labels: pd.Series, weights: pd.Series | None = None) -> pd.Series:
    """Share of the total for each label (largest first), optionally weighted (e.g. by minutes)."""
    w = pd.Series(1.0, index=labels.index) if weights is None else weights.astype(float)
    totals = w.groupby(labels).sum()
    totals = totals[totals > 0]
    return (totals / totals.sum()).sort_values(ascending=False) if len(totals) else totals


def genre_shares(df: pd.DataFrame, genre_col: str = "genres", weights: pd.Series | None = None,
                 drop_unknown: bool = True) -> tuple[pd.Series, float]:
    """Genre shares where every event counts once in total: an artist tagged with five genres splits its
    weight five ways instead of counting five times. Returns (shares, coverage), where coverage is the
    share of events (or weight) that had a known genre. Unknown genres are excluded by default, because in
    Spotify's Development Mode many artists come back without genres and "unknown" would otherwise
    dominate the index."""
    w = pd.Series(1.0, index=df.index) if weights is None else weights.astype(float)
    tags = (df[genre_col].fillna(UNKNOWN).astype(str).str.split(",")
            .apply(lambda xs: [x.strip().lower() for x in xs if x.strip()] or [UNKNOWN]))
    known = tags.apply(lambda xs: xs != [UNKNOWN])
    coverage = float(w[known].sum() / w.sum()) if w.sum() else 0.0
    if drop_unknown:
        tags, w = tags[known], w[known]
    exploded = tags.explode()
    per_tag = (w / tags.str.len()).reindex(exploded.index)
    return label_shares(exploded, per_tag), coverage


def hhi(shares: pd.Series) -> float:
    """Herfindahl-Hirschman Index on a 0-10,000 scale."""
    return float((shares ** 2).sum() * 10000) if len(shares) else float("nan")


def effective_number(hhi_value: float) -> float:
    """Number of equally-sized artists/genres that would give the same HHI (10,000 / HHI)."""
    return 10000 / hhi_value if hhi_value and hhi_value > 0 else float("nan")


def interpret_hhi(hhi_value: float) -> str:
    """Qualitative read using the 2023 DOJ/FTC Merger Guidelines bands."""
    if hhi_value < HHI_MODERATE:
        return "unconcentrated / highly diversified listening"
    if hhi_value <= HHI_HIGH:
        return "moderately concentrated listening"
    return "highly concentrated listening (a few dominate)"


def genre_hhi(df: pd.DataFrame, genre_col: str = "genres", drop_unknown: bool = True) -> tuple[float, pd.Series]:
    """HHI of the genre mix and the underlying shares (see genre_shares for how multi-genre artists and
    unknown genres are handled)."""
    shares, _ = genre_shares(df, genre_col, drop_unknown=drop_unknown)
    return hhi(shares), shares


def lorenz_curve(shares: pd.Series) -> pd.DataFrame:
    """Cumulative share of listening against cumulative share of artists, smallest first, from (0, 0)."""
    s = np.sort(shares.to_numpy())
    x = np.arange(len(s) + 1) / len(s) if len(s) else np.array([0.0])
    y = np.concatenate([[0.0], np.cumsum(s)])
    return pd.DataFrame({"share_of_artists": x, "share_of_listening": y / y[-1] if y[-1] else y})


def gini(shares: pd.Series) -> float:
    """Gini coefficient of the distribution (0 = every artist equal, near 1 = one artist dominates)."""
    s = np.sort(shares.to_numpy())
    n = len(s)
    if n == 0 or s.sum() == 0:
        return float("nan")
    return float((2 * np.arange(1, n + 1) - n - 1).dot(s) / (n * s.sum()))


def top_n_share(shares: pd.Series, n: int = 10) -> float:
    return float(shares.sort_values(ascending=False).head(n).sum()) if len(shares) else 0.0


# ── diversity over time ──────────────────────────────────────────────────────────────────────────
def shannon(shares: pd.Series) -> float:
    p = shares[shares > 0]
    return float(-(p * np.log(p)).sum())


def _period(ts: pd.Series, freq: str) -> pd.Series:
    t = pd.to_datetime(ts, utc=True).dt.tz_localize(None)
    return t.dt.to_period(freq).dt.to_timestamp()


def _labels(group: pd.DataFrame, by: str) -> pd.Series:
    if by == "artist":
        return group["artist_name"]
    tags = group["genres"].fillna(UNKNOWN).astype(str).str.split(",").explode().str.strip().str.lower()
    return tags[tags != UNKNOWN]


def _measure(shares: pd.Series, measure: str) -> float:
    h = shannon(shares)
    if measure == "shannon":
        return h
    if measure == "evenness":                       # Pielou's J: H / ln(number of categories)
        return h / np.log(len(shares)) if len(shares) > 1 else float("nan")
    return float(np.exp(h))                         # "effective": Hill number of order 1


def diversity_over_time(events: pd.DataFrame, by: str = "artist", freq: str = "M", measure: str = "effective",
                        sample_size: int | None = 100, reps: int = 30, min_events: int = 20,
                        seed: int = 0) -> pd.DataFrame:
    """Diversity of each period's listening.

    Shannon diversity grows with the number of events, so a busy month looks more diverse than a quiet one
    with identical taste. With `sample_size`, each period is randomly subsampled to that many events
    (`reps` times; periods with fewer are dropped) and the mean and 10th-90th percentile band are reported.
    With sample_size=None, the full period is used and periods with fewer than `min_events` are dropped.

    by: "artist" or "genre". measure: "effective" (exp(H), in artists or genres), "shannon" (H) or
    "evenness" (H / ln(categories)).
    """
    cols = ["period", "events", "value", "low", "high"]
    if events.empty:
        return pd.DataFrame(columns=cols)
    df = events.assign(period=_period(events["ts"], freq))
    rng = np.random.default_rng(seed)
    rows = []
    for period, group in df.groupby("period"):
        n = len(group)
        if sample_size is None:
            if n < min_events:
                continue
            labels = _labels(group, by)
            if labels.empty:
                continue
            v = _measure(label_shares(labels), measure)
            rows.append({"period": period, "events": n, "value": v, "low": v, "high": v})
            continue
        if n < sample_size:
            continue
        vals = []
        for _ in range(reps):
            sub = group.iloc[rng.choice(n, sample_size, replace=False)]
            labels = _labels(sub, by)
            if not labels.empty:
                vals.append(_measure(label_shares(labels), measure))
        if vals:
            rows.append({"period": period, "events": n, "value": float(np.mean(vals)),
                         "low": float(np.percentile(vals, 10)), "high": float(np.percentile(vals, 90))})
    return pd.DataFrame(rows, columns=cols)


def diversity_trend(saved_tracks_df: pd.DataFrame, freq: str = "M") -> pd.DataFrame:
    """Original pipeline output: Shannon diversity of each month's genre mix (all tracks, unknown genres
    excluded). Kept for main.py; the app uses diversity_over_time."""
    ev = saved_tracks_df.rename(columns={"added_at": "ts"})
    out = diversity_over_time(ev, by="genre", freq=freq, measure="shannon", sample_size=None, min_events=1)
    return out.rename(columns={"value": "shannon_diversity", "events": "n_tracks"})[
        ["period", "shannon_diversity", "n_tracks"]]


# ── discovery, habits, artists ───────────────────────────────────────────────────────────────────
def discovery(events: pd.DataFrame, freq: str = "M") -> pd.DataFrame:
    """Per period: how many artists appeared for the first time, and what share of listening went to
    artists discovered in that same period ("new") versus earlier ("returning")."""
    df = events.assign(period=_period(events["ts"], freq))
    first = df.groupby("artist_name")["period"].transform("min")
    df["new"] = df["period"] == first
    out = df.groupby("period").agg(events=("new", "size"), new_events=("new", "sum"))
    out["new_artists"] = df[df["new"]].groupby("period")["artist_name"].nunique()
    out["new_artists"] = out["new_artists"].fillna(0).astype(int)
    out["share_new"] = out["new_events"] / out["events"]
    return out.reset_index()


def listening_clock(events: pd.DataFrame, tz: str = "UTC", weight_col: str | None = None) -> pd.DataFrame:
    """7 x 24 table (Monday first) of total listening by weekday and hour, in the given time zone."""
    t = pd.to_datetime(events["ts"], utc=True).dt.tz_convert(tz)
    w = events[weight_col] if weight_col else pd.Series(1.0, index=events.index)
    grid = w.groupby([t.dt.day_of_week, t.dt.hour]).sum().unstack(fill_value=0)
    grid = grid.reindex(index=range(7), columns=range(24), fill_value=0)
    grid.index = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    return grid


def skip_rate(events: pd.DataFrame, freq: str = "M") -> pd.DataFrame:
    """Share of plays marked as skipped, per period (streaming-history exports only)."""
    d = events.dropna(subset=["skipped"])
    if d.empty:
        return pd.DataFrame(columns=["period", "plays", "skip_rate"])
    d = d.assign(period=_period(d["ts"], freq), skipped=d["skipped"].astype(bool))
    return d.groupby("period").agg(plays=("skipped", "size"), skip_rate=("skipped", "mean")).reset_index()


def artist_table(events: pd.DataFrame, freq: str = "M") -> pd.DataFrame:
    """One row per artist: events, minutes (if known), share, first and last date, and a monthly series."""
    df = events.assign(period=_period(events["ts"], freq))
    periods = pd.Index(sorted(df["period"].unique()))
    agg = df.groupby("artist_name").agg(events=("ts", "size"), first=("ts", "min"), last=("ts", "max"))
    if "ms_played" in df and df["ms_played"].notna().any():
        agg["minutes"] = df.groupby("artist_name")["ms_played"].sum() / 60000
    agg["share"] = agg["events"] / agg["events"].sum()
    monthly = df.groupby(["artist_name", "period"]).size().unstack(fill_value=0).reindex(columns=periods, fill_value=0)
    agg["monthly"] = monthly.reindex(agg.index).values.tolist()
    return agg.sort_values("events", ascending=False).reset_index()


# ── original pipeline helpers (saved-track library) ──────────────────────────────────────────────
def artist_frequency(saved_tracks_df: pd.DataFrame, top_n: int = 15) -> pd.DataFrame:
    """Top-N artists by saved-track count, with each artist's share of the whole library."""
    counts = saved_tracks_df["artist_name"].value_counts()
    shares = counts / counts.sum()
    return pd.DataFrame({"artist_name": counts.index, "track_count": counts.values, "share": shares.values}).head(top_n)


def top_n_concentration(saved_tracks_df: pd.DataFrame, n: int = 10) -> float:
    """Share of the saved-track library accounted for by the top-N artists."""
    counts = saved_tracks_df["artist_name"].value_counts()
    return float(counts.head(n).sum() / counts.sum()) if counts.sum() else 0.0
