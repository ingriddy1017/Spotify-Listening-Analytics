# Spotify Listening Analytics

A personal-data analytics project built on the Spotify Web API. It pulls your
own top artists, top tracks, and saved-track library, then applies market-style
concentration and diversity metrics to your listening habits — the same
techniques used to analyze portfolio concentration or market share, applied to
a dataset anyone with a Spotify account can access.

**Live app:** [spotify-listening-analytics-ddxutwci7bsbclapdpptuv.streamlit.app](https://spotify-listening-analytics-ddxutwci7bsbclapdpptuv.streamlit.app/). Try the demo listener, or upload your
own Spotify data export.

## What it does

- **Authenticates** with your personal Spotify account (OAuth, Development Mode)
- **Fetches** your top artists/tracks, saved tracks, and playlists via `spotipy`
- **Computes**:
  - A **Herfindahl-Hirschman Index (HHI)** on your genre mix — a standard
    economics/finance concentration metric, applied here to measure how
    concentrated vs. diversified your listening is
  - A **Shannon diversity trend** of your genre mix over time, using the date
    each track was saved
  - **Artist frequency distribution** (top-N share of your listening)
- **Visualizes** all of the above and saves the charts as PNGs
- An **interactive dashboard** (`app/streamlit_app.py`) that runs on a demo listener, on a Spotify data
  export (streaming history), or on this pipeline's CSVs; see [Interactive app](#interactive-app)

## Why this project (and not the "usual" Spotify project)

As of 2026, Spotify has significantly restricted the Web API for individual
developers (Development Mode): audio features (danceability/energy/valence),
recommendations, related artists, and other users' data are no longer
available. This project is scoped to work entirely within what Development
Mode still exposes — **your own account's data** — which is why it leans on
genre/frequency/time-based analysis rather than audio-feature clustering.
See `NOTES_ON_API_ACCESS.md` for details and sources.

## Repo structure

```
spotify-listening-analytics/
├── README.md
├── NOTES_ON_API_ACCESS.md
├── requirements.txt
├── .env.example
├── .gitignore
├── main.py                    # orchestrates fetch -> analyze -> visualize
├── generate_sample_data.py    # creates synthetic pipeline CSVs in data/sample/ (no API needed)
├── app/
│   ├── streamlit_app.py        # interactive dashboard
│   ├── visuals.py              # generated header artwork (orb, ribbon wave, LED equalizer)
│   ├── static/fonts/           # optional licensed fonts (see the README inside; files are gitignored)
│   └── style.css               # its neon dark theme and accessibility layer
├── src/
│   ├── auth.py                 # Spotify OAuth client
│   ├── fetch_data.py           # API calls -> pandas DataFrames -> CSV
│   ├── genres.py               # free genre lookups: Wikidata, MusicBrainz, Discogs, Last.fm
│   ├── history.py              # reads Spotify data exports and pipeline CSVs into one events table
│   ├── sample.py               # synthetic three-year streaming history for the demo
│   ├── analysis.py             # HHI, effective number, Lorenz/Gini, diversity, discovery, listening clock
│   └── visualize.py            # matplotlib/seaborn chart functions
├── tests/                      # analysis math, export parsing, and every dashboard control
├── data/                       # your CSVs (gitignored); data/sample/ holds the synthetic set
└── outputs/figures/            # generated PNG charts
```

## Setup

1. Create a Spotify Developer app at https://developer.spotify.com/dashboard
   (Development Mode is fine — just add yourself as a user, and note the
   app owner needs an active Premium subscription per current Spotify rules).
2. Add `http://127.0.0.1:3000` as a Redirect URI in your app settings.
3. Clone this repo and install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
4. Copy `.env.example` to `.env` and fill in your `SPOTIPY_CLIENT_ID` /
   `SPOTIPY_CLIENT_SECRET`.
5. (Optional) Set up the genre sources described in [Genres](#genres) below.
   Wikidata needs nothing, so genres work even if you skip this step.
6. Run the pipeline:
   ```bash
   python main.py
   ```
   Your browser will open once for Spotify login/consent, then the script
   fetches your data, runs the analysis, and writes charts to
   `outputs/figures/`. This pulls your entire saved-track library by
   default; to cap it (e.g. for a quick test run), use:
   ```bash
   python main.py --max-tracks 200
   ```

### No Spotify account / just want to see it work?

```bash
python main.py --sample          # generates synthetic CSVs in data/sample/ and analyzes them
```

Sample data lives in its own folder, so `--sample` never picks up your real `data/*.csv`.

### Genres

Spotify's batch artist endpoint (`GET /artists`) returns 403 in Development Mode, so the pipeline fills in
genres in this order:

1. Genres on your top artists (still allowed).
2. Spotify's single-artist endpoint, used only if the batch call is blocked.
3. Free music databases, in this order, for any artist still missing:

| Source | Setup | Notes |
|---|---|---|
| **MusicBrainz** | Set `GENRE_LOOKUP_CONTACT` to a URL or email | Community-voted genres; the most accurate. Limited to one request a second (about 2 s per artist). It refuses clients that don't say how to reach them, so it is skipped without a contact. |
| **Wikidata** | None | Looks artists up by exact name, 50 per request, so it takes seconds. Only items with a MusicBrainz ID count, so films or places with the same name are ignored. It also fills in artists MusicBrainz found but had no genres for. |
| **Discogs** | Free personal token from discogs.com/settings/developers, as `DISCOGS_TOKEN` | Counts styles across the artist's releases. Good for electronic and niche artists. |
| **Last.fm** | `LASTFM_API_KEY` | New Last.fm API keys need a paid plan as of December 2026. Kept for anyone who already has a key. |

The first source that finds something wins, so each artist's genres come from one taxonomy (at most three,
with tags like "seen live" or "british" dropped). Results are cached in `data/genre_cache.json`, so each
artist is looked up once. The cache lists your artists, so it is gitignored.

Choose sources with `GENRE_SOURCES` in `.env` or on the command line:

```bash
python main.py --genre-sources wikidata,musicbrainz   # tried in the fixed order above
python main.py --genre-sources none                   # no lookups; unknown genres stay unknown
```

Only artist names are sent to these services.

## Interactive app

Use it online at [the live app](https://spotify-listening-analytics-ddxutwci7bsbclapdpptuv.streamlit.app/), or run it locally:

```bash
pip install -r requirements.txt
streamlit run app/streamlit_app.py
```

The dashboard is one scrolling page in five parts:

1. **How concentrated is it?** HHI, the *effective number* of artists (10,000 / HHI), a Lorenz curve and
   Gini coefficient, for artists, genres or tracks.
2. **Is your taste widening or narrowing?** Monthly or quarterly diversity, compared at an equal sample size
   so busy months don't look more diverse just because they have more plays.
3. **Discovery or comfort?** How many new artists you find each month, how much of your listening they get,
   and how often you skip.
4. **When do you listen?** A weekday-by-hour heatmap in your own time zone.
5. **Your artists.** A sortable table with monthly sparklines, plus a drill-down for any artist.

It runs on three kinds of data:

- **Demo listener** (default): three years of synthetic plays, no account needed.
- **Your Spotify data export.** On spotify.com, go to Account → Privacy settings → Download your data. Then
  upload the .zip or the `Streaming_History_Audio_*.json` files. This uses your actual plays, which the Web
  API can't provide, and anyone can request it, so it works for people outside your app's
  Development Mode allow-list. Files are processed in memory, and IP address, country, device and username
  are dropped on read.
- **This pipeline's CSVs.** Upload `saved_tracks.csv` to analyze your library by save date, or add
  `saved_tracks.csv` / `top_artists.csv` to an export upload to supply genres.

Spotify exports don't include genres. After an upload, the **Genres** panel looks up your most-played
artists using the sources above. You choose the sources and how many artists to look up. Wikidata alone
covers most well-known artists in a few seconds. A Discogs token or Last.fm key typed into the panel is
used for that lookup only and never stored. To turn on MusicBrainz for everyone using a deployed app, add
`GENRE_LOOKUP_CONTACT` to the app's Streamlit secrets (`.streamlit/secrets.toml` locally, which is
gitignored). Lookups are cached in server memory and hold genre data only, never anyone's plays.

Every chart has a text heading and a "Show the numbers" table. All controls work by keyboard. Animations stop when
your system asks for reduced motion, and decoration hides in Windows high-contrast mode. Colours meet
WCAG AA contrast on the dark theme, and an automated axe scan reports no violations.

## Example output

See `outputs/figures/` for sample charts generated from synthetic demo data
(genre concentration bar chart, diversity-over-time line chart, top-artist
frequency chart).

## Methodology notes

**HHI (genre concentration):** for each genre *i* with listening share *s_i*
(0–1), `HHI = 10000 * sum(s_i^2)`. Ranges from near 0 (perfectly diversified)
to 10,000 (single genre). The same formula used in antitrust/market-structure
analysis, applied here to genre share instead of firm market share. Bands follow
the 2023 DOJ/FTC Merger Guidelines (under 1,000 unconcentrated, 1,000–1,800
moderate, above 1,800 high). An artist tagged with several genres splits its
weight across them, and tracks without a known genre are excluded (with the
coverage reported) rather than counted as one large "unknown" genre.
`10,000 / HHI` is the *effective number*: how many equally-sized genres would
give the same concentration.

**Shannon diversity:** `H = -sum(p_i * ln(p_i))` over genre shares per time
bucket (month), tracking whether your listening has broadened or narrowed
over time. H rises with the number of tracks in a month, so the app compares
months on equal-size random subsamples (repeated 30 times) and reports `e^H`,
the effective number of artists or genres.

## Tests

The tests (44) cover the analysis math on small hand-built DataFrames, reading
both Spotify export formats (including a check that identifying fields are
dropped), the saved-tracks cap and genre fallbacks with a fake Spotify client,
each genre source against canned API responses, and every dashboard control.
None of them need credentials or network access:

```bash
pip install -r requirements-dev.txt
pytest
```

## Tech stack

Python, spotipy (Spotify Web API client), pandas, matplotlib, seaborn,
python-dotenv, Streamlit and Plotly (dashboard).

## License

MIT — see `LICENSE`.
