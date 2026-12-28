"""
Spotify Listening Analytics - main pipeline.

Usage:
    python main.py                     # fetches your whole library via the Spotify API
    python main.py --sample            # uses synthetic demo data (no credentials needed)
    python main.py --max-tracks 200    # cap how many saved tracks to pull (real data only)

    python main.py --genre-sources musicbrainz,wikidata   # choose where missing genres come from
    python main.py --genre-sources none                    # skip genre lookups

Genres Spotify won't provide are looked up in MusicBrainz (free; set GENRE_LOOKUP_CONTACT in .env), Wikidata
(free, nothing to set), Discogs (DISCOGS_TOKEN) and Last.fm (LASTFM_API_KEY). See README.md.
"""

import argparse
import os

import pandas as pd

from src import analysis, visualize

DATA_DIR = "data"
SAMPLE_DIR = "data/sample"   # kept apart so --sample can never pick up your real data
FIGURES_DIR = "outputs/figures"


def load_data(use_sample: bool, max_tracks: int | None, genre_sources: str | None = None) -> dict:
    data_dir = SAMPLE_DIR if use_sample else DATA_DIR
    if use_sample:
        if not os.path.exists(f"{SAMPLE_DIR}/saved_tracks.csv"):
            print("No sample data found - generating it now...")
            import generate_sample_data

            generate_sample_data.main(SAMPLE_DIR)
    else:
        from src.auth import get_spotify_client
        from src.fetch_data import save_all

        print("Authenticating with Spotify (a browser window will open)...")
        sp = get_spotify_client()

        # get_spotify_client() loads .env, so the genre-lookup settings are in the environment now.
        from src.fetch_data import GenreOptions

        options = GenreOptions.from_env(cache_path=f"{DATA_DIR}/genre_cache.json")
        if genre_sources is not None:
            options.sources = () if genre_sources == "none" else tuple(s.strip() for s in genre_sources.split(","))

        print("Fetching your listening data...")
        save_all(sp, DATA_DIR, max_tracks=max_tracks, genre_options=options)

    return {name: pd.read_csv(f"{data_dir}/{name}.csv")
            for name in ("top_artists", "top_tracks", "saved_tracks", "playlists")}


def run(use_sample: bool, max_tracks: int | None, genre_sources: str | None = None):
    os.makedirs(FIGURES_DIR, exist_ok=True)
    data = load_data(use_sample, max_tracks, genre_sources)
    saved_tracks = data["saved_tracks"]

    # --- Genre concentration (HHI) ---
    hhi, shares = analysis.genre_hhi(saved_tracks)
    _, coverage = analysis.genre_shares(saved_tracks)
    print(f"\nGenre HHI: {hhi:,.0f}  ({analysis.interpret_hhi(hhi)}); "
          f"{coverage:.0%} of saved tracks have a known genre")
    visualize.plot_genre_shares(shares, hhi, f"{FIGURES_DIR}/genre_concentration.png")

    # --- Diversity trend over time ---
    trend = analysis.diversity_trend(saved_tracks)
    visualize.plot_diversity_trend(trend, f"{FIGURES_DIR}/diversity_trend.png")
    if len(trend) >= 2:
        change = trend["shannon_diversity"].iloc[-1] - trend["shannon_diversity"].iloc[0]
        direction = "broadened" if change > 0 else "narrowed"
        print(f"Listening diversity has {direction} by {abs(change):.2f} (Shannon index) since your first month.")

    # --- Artist frequency / concentration ---
    freq = analysis.artist_frequency(saved_tracks)
    visualize.plot_artist_frequency(freq, f"{FIGURES_DIR}/artist_frequency.png")
    top10_share = analysis.top_n_concentration(saved_tracks, n=10)
    print(f"Your top 10 artists account for {top10_share:.0%} of your saved-track library.")

    print(f"\nCharts saved to {FIGURES_DIR}/")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Spotify Listening Analytics pipeline")
    parser.add_argument(
        "--sample", action="store_true", help="Use synthetic demo data instead of the real Spotify API"
    )
    parser.add_argument(
        "--max-tracks",
        type=int,
        default=None,
        help="Cap the number of saved tracks fetched (default: your whole library). Ignored with --sample.",
    )
    parser.add_argument(
        "--genre-sources",
        default=None,
        help="Comma-separated genre sources to try, in order: musicbrainz,wikidata,discogs,lastfm "
        "(default: all whose credentials are set), or 'none'. Ignored with --sample.",
    )
    args = parser.parse_args()
    run(use_sample=args.sample, max_tracks=args.max_tracks, genre_sources=args.genre_sources)
