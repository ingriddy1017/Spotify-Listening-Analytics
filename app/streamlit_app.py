"""Listening Analytics: how concentrated and how diverse is your listening?

Run locally:  streamlit run app/streamlit_app.py

Works on a synthetic demo listener, on a Spotify data export (streaming history JSON or the .zip), or on the
CSVs written by main.py. Uploads are processed in memory for the session and never written to disk.
"""
from __future__ import annotations

import html
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src import analysis as an  # noqa: E402
from src import genres as gl  # noqa: E402
from src import history, sample  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
import visuals  # noqa: E402

st.set_page_config(page_title="Listening Analytics", page_icon=str(Path(__file__).with_name("blank_icon.png")),
                   layout="wide")

# Data palette (dark mode, validated on the #120f1c chart surface: lightness band, colour-blind separation and
# 3:1 contrast all pass). Brighter neon is used only for decoration in style.css.
CYAN, MAGENTA, VIOLET = "#1baec2", "#d006a7", "#955bfe"
INK, MUTED, GRID, AXIS, SURFACE = "#f3f0ff", "#bdb6d9", "#2a2540", "#4a4366", "#120f1c"
SEQUENTIAL = [[0, "#1d0043"], [.2, "#3e017f"], [.42, "#6704ca"], [.62, "#8c43fd"], [.8, "#ad8dfd"], [.92, "#d1c4fd"],
              [1, "#ece8fe"]]                      # one violet hue, dark (quiet) to bright (busy)
FONT = dict(family="Quicking, Sora, Segoe UI, Helvetica, Arial, sans-serif", color=INK, size=13)
TIMEZONES = ["America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "UTC",
             "Europe/London", "Europe/Berlin", "Asia/Seoul", "Asia/Tokyo", "Australia/Sydney"]


# ── helpers ──────────────────────────────────────────────────────────────────────────────────────
LICENSED_FONTS = {"sd-dystopian": "SD Dystopian", "aquire": "Aquire", "technix": "Technix", "quicking": "Quicking"}
FONT_FORMATS = {".woff2": "woff2", ".woff": "woff", ".otf": "opentype", ".ttf": "truetype"}
# Quicking's and Aquire's comma looks like a period ("1,800" reads as "1.800") and Quicking's "=" like "-", so they
# are used for letters and digits only; punctuation comes from the look-alike font next in the stack.
LETTERS_AND_DIGITS = "U+0020, U+0030-0039, U+0041-005A, U+0061-007A, U+00C0-024F"
UNICODE_RANGE = {"quicking": LETTERS_AND_DIGITS, "aquire": LETTERS_AND_DIGITS}


def licensed_font_faces() -> str:
    """@font-face rules for licensed font files placed in app/static/fonts/ (gitignored; see the README there).
    A file can be <name>.otf (regular), <name>-light.otf or <name>-bold.otf. Missing files are skipped, so the free
    look-alikes in style.css are used instead, and characters a font lacks also fall back to the look-alike."""
    folder = Path(__file__).parent / "static" / "fonts"
    rules = []
    for stem, family in LICENSED_FONTS.items():
        for suffix, weight in (("-light", 300), ("", 400), ("-bold", 700)):
            for ext, fmt in FONT_FORMATS.items():
                if (folder / f"{stem}{suffix}{ext}").exists():
                    limit = f"unicode-range: {UNICODE_RANGE[stem]}; " if stem in UNICODE_RANGE else ""
                    rules.append(f"@font-face {{ font-family: '{family}'; font-weight: {weight}; "
                                 f"src: url('app/static/fonts/{stem}{suffix}{ext}') format('{fmt}'); "
                                 f"{limit}font-display: swap; }}")
                    break
    return "\n".join(rules)


def inject_css() -> None:
    css = (Path(__file__).with_name("style.css")).read_text(encoding="utf-8")
    # @font-face goes after the stylesheet: an @import that follows any other rule is ignored.
    st.markdown(f"<style>{css}\n{licensed_font_faces()}</style>", unsafe_allow_html=True)


def section(num: str, title: str, intro: str) -> None:
    st.markdown(f'<div class="section-head"><div class="num">Track {num}</div><h2 class="section">{html.escape(title)}</h2>'
                f"<p>{intro}</p></div>", unsafe_allow_html=True)


def stats(items: list[tuple[str, str, str]]) -> None:
    cells = "".join(f'<div class="stat"><div class="label">{html.escape(a)}</div><div class="value">{html.escape(b)}</div>'
                    f'<div class="note">{html.escape(c)}</div></div>' for a, b, c in items)
    st.markdown(f'<div class="stats" role="list">{cells}</div>'.replace('<div class="stat">', '<div class="stat" role="listitem">'),
                unsafe_allow_html=True)


def takeaway(text: str) -> None:
    st.markdown(f'<div class="takeaway">{text}</div>', unsafe_allow_html=True)


def style(fig: go.Figure, height: int = 380, xtitle: str = "", ytitle: str = "") -> go.Figure:
    fig.update_layout(height=height, paper_bgcolor=SURFACE, plot_bgcolor=SURFACE, font=FONT,
                      margin=dict(l=10, r=44, t=16, b=10), hoverlabel=dict(bgcolor="#1b1729", bordercolor=MUTED, font=FONT),
                      legend=dict(orientation="h", y=1.08, x=0, font=dict(color=MUTED)), showlegend=False)
    fig.update_xaxes(title=xtitle, gridcolor=GRID, linecolor=AXIS, zeroline=False, tickfont=dict(color=MUTED),
                     title_font=dict(color=MUTED))
    fig.update_yaxes(title=ytitle, gridcolor=GRID, linecolor=AXIS, zeroline=False, tickfont=dict(color=MUTED),
                     title_font=dict(color=MUTED))
    return fig


def glow(fig: go.Figure, x, y, color: str) -> None:
    """A soft neon halo: wide, faint copies of a line drawn underneath it (decoration; no hover, no legend)."""
    for width, alpha in ((14, .08), (7, .16)):
        r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        halo = go.Scatter(x=x, y=y, mode="lines", line=dict(color=f"rgba({r},{g},{b},{alpha})", width=width),
                          hoverinfo="skip", showlegend=False)
        fig.add_trace(halo)
        fig.data = (fig.data[-1],) + fig.data[:-1]     # draw it underneath the line


def show(fig: go.Figure, title: str, data: pd.DataFrame, note: str = "", key: str = "") -> None:
    """Every chart: a real heading, the chart without the toolbar, a caption, and its numbers as a table."""
    st.markdown(f'<h2 class="chart-title">{html.escape(title)}</h2>', unsafe_allow_html=True)
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False, "scrollZoom": False}, key=key or None)
    if note:
        st.caption(note)
    with st.expander("Show the numbers behind this chart"):
        st.dataframe(data, hide_index=True, width="stretch")


def a11y_helper() -> None:
    """Names the chart regions after their headings and hides icon-font ligatures from screen readers."""
    script = """<script>
(() => {
  const frame = window.frameElement;
  if (frame) { frame.title = "accessibility helper"; frame.setAttribute("aria-hidden", "true"); frame.setAttribute("tabindex", "-1"); }
  const doc = window.parent.document;
  if (doc.getElementById("a11y-helper")) return;
  const s = doc.createElement("script"); s.id = "a11y-helper";
  s.textContent = `(() => {
    const patch = () => {
      document.querySelectorAll('[data-testid="stIconMaterial"]:not([aria-hidden])').forEach(e => e.setAttribute("aria-hidden", "true"));
      // Streamlit labels the upload drop zone but marks it role="presentation"; a labelled group is what it is.
      document.querySelectorAll('[data-testid="stFileUploaderDropzone"][role="presentation"]').forEach(e => e.setAttribute("role", "group"));
      document.querySelectorAll('[data-testid="stPlotlyChart"]').forEach(c => {
        const box = c.closest('[data-testid="stElementContainer"]');
        const h = box && box.previousElementSibling && box.previousElementSibling.querySelector("h2.chart-title");
        if (!h) return;
        const label = "Chart: " + h.textContent.trim() + ". The numbers are in the table below it.";
        if (c.getAttribute("aria-label") !== label) { c.setAttribute("role", "img"); c.setAttribute("aria-label", label); }
      });
    };
    patch(); let q = false;
    new MutationObserver(() => { if (!q) { q = true; requestAnimationFrame(() => { q = false; patch(); }); } })
      .observe(document.body, { childList: true, subtree: true });
  })();`;
  doc.head.appendChild(s);
})();
</script>"""
    if hasattr(st, "iframe"):
        st.iframe(script, height=1, tab_index=-1)
    else:
        import streamlit.components.v1 as components
        components.html(script, height=0)


# ── data ─────────────────────────────────────────────────────────────────────────────────────────
@st.cache_data(show_spinner="Building the demo listener...")
def demo() -> pd.DataFrame:
    return sample.make_history()


@st.cache_data(show_spinner="Reading your files...", max_entries=3)
def uploaded(files: tuple[tuple[str, bytes], ...]) -> tuple[pd.DataFrame, str, list[str]]:
    return history.load_uploads(list(files))


@st.cache_resource
def shared_genre_cache() -> gl.GenreCache:
    """In-memory, shared by every session on this server: artist name -> genres, so each artist is looked up
    once. It holds public genre data only, never who listened to what."""
    return gl.GenreCache(None)


def setting(name: str) -> str:
    """A Streamlit secret or environment variable, or "" if neither is set."""
    import os
    try:
        value = st.secrets.get(name, "")
    except Exception:  # noqa: BLE001 - no secrets file
        value = ""
    return str(value or os.getenv(name, "")).strip()


def genre_panel(events: pd.DataFrame, unit: str) -> None:
    """Offer to fill in missing genres from free music databases; results go into session state."""
    _, coverage = an.genre_shares(events)
    found_map = st.session_state.get("genre_map", {})
    with st.expander(f"Genres: {coverage:.0%} of your {unit} have one. "
                     "Fill in the rest from free music databases", expanded=coverage < .5 and not found_map):
        st.markdown(
            "Spotify exports don't include genres, and Spotify's API no longer gives them to small apps, so this "
            "looks your artists up elsewhere, most-played first. **MusicBrainz** and **Wikidata** are free and need "
            "no key: Wikidata works straight away and is fast, and MusicBrainz finds more artists but asks for a "
            "contact and allows one request a second. **Discogs** needs a free personal token, and **Last.fm** an API key (new Last.fm keys now need a "
            "paid plan). Only artist names are sent. Keys you type here are used for this lookup only and never stored.")
        sources = st.pills("Sources, tried in this order", list(gl.SOURCES), selection_mode="multi",
                           default=["musicbrainz", "wikidata"], format_func=gl.SOURCE_LABELS.get, key="g_sources")
        contact = setting("GENRE_LOOKUP_CONTACT")
        a, b = st.columns(2)
        if not contact and "musicbrainz" in (sources or []):
            contact = a.text_input("Contact for MusicBrainz (a URL or email)", key="g_contact",
                                   help="MusicBrainz only answers apps that say how to reach whoever is running them. "
                                        "It's sent in the request header, nowhere else.")
        token = b.text_input("Discogs personal access token", type="password", key="g_discogs",
                             help="Free: discogs.com/settings/developers") if "discogs" in (sources or []) else ""
        lf_key = b.text_input("Last.fm API key", type="password", key="g_lastfm") if "lastfm" in (sources or []) else ""
        def show_report() -> None:
            rep_ = st.session_state.get("genre_report")
            if rep_:
                parts = [f"{gl.SOURCE_LABELS[k]} {v}" for k, v in rep_["found"].items() if v]
                st.caption(f"Last lookup: found {', '.join(parts) or 'none'}; {rep_['not_found']} not found"
                           + (f"; {rep_['cached']} from earlier lookups" if rep_["cached"] else "") + ".")
                for k, why in rep_["skipped"].items():
                    st.caption(f"{gl.SOURCE_LABELS[k]} skipped: {why}.")
                for k, err in rep_["errors"].items():
                    st.warning(f"{gl.SOURCE_LABELS[k]} stopped early ({err}). Artists found so far are kept; try again later.")

        ranked = events["artist_name"].value_counts()
        known = events.groupby("artist_name")["genres"].first().fillna(an.UNKNOWN).ne(an.UNKNOWN)
        tried = st.session_state.get("genre_tried", set())
        missing = [n for n in ranked.index if not known.get(n, False) and n not in found_map and n not in tried]
        if not missing:
            show_report()
            st.success("Every artist already has a genre." if not found_map and not tried else
                       f"Done: genres found for {len(found_map):,} of the {len(tried):,} artists looked up.")
            return
        if len(missing) > 1:
            top = st.slider("How many of your most-played artists to look up", 1, min(500, len(missing)),
                            min(60, len(missing)), key="g_top",
                            help="Wikidata answers 50 artists per request. MusicBrainz, Discogs and Last.fm need one "
                                 "or two requests per artist at about one a second. Artists looked up before are "
                                 "instant.")
        else:
            top = 1
        share = ranked[missing[:top]].sum() / ranked.sum()
        who = f"These {top} artists account" if top > 1 else f"{missing[0]} accounts"
        per_artist = (2.3 if "musicbrainz" in (sources or []) and contact else 0) + \
            (1.1 if "discogs" in (sources or []) and token else 0) + (0.3 if "lastfm" in (sources or []) and lf_key else 0)
        seconds = top * per_artist + (top / 50 * 1.5 if "wikidata" in (sources or []) else 0)
        st.caption(f"{who} for {share:.0%} of your {unit}. Estimated time: "
                   + (f"up to {round(seconds / 60)} min." if seconds >= 90 else "under a minute." if seconds > 20
                      else "a few seconds."))
        if st.button("Look up genres", type="primary", key="g_go"):
            bar = st.progress(0.0, text="Starting...")
            found, report = gl.lookup_genres(
                missing[:top], sources or [], contact=contact, discogs_token=token or None, lastfm_key=lf_key or None,
                cache=shared_genre_cache(),
                progress=lambda i, n, msg: bar.progress(min(1.0, (i + 1) / max(n, 1)), text=msg))
            bar.empty()
            st.session_state["genre_map"] = {**found_map, **found}
            st.session_state["genre_report"] = report
            if not report["errors"]:     # after an error, let them try the same artists again
                st.session_state["genre_tried"] = tried | set(missing[:top])
            st.rerun()
        show_report()


@st.cache_data(show_spinner="Comparing months at an equal sample size...", max_entries=20)
def diversity(events: pd.DataFrame, by: str, freq: str, measure: str, sample_size: int | None) -> pd.DataFrame:
    return an.diversity_over_time(events, by=by, freq=freq, measure=measure, sample_size=sample_size)


# ═══ page ═════════════════════════════════════════════════════════════════════════════════════════
inject_css()
st.markdown(visuals.hero(
    "Concentration · diversity · discovery",
    'How <span class="glow">concentrated</span> is your listening?',
    "Economists measure how concentrated a market is with the Herfindahl-Hirschman Index and how varied it is "
    "with Shannon diversity. Applied to music, they show how much of your listening goes to a few artists, whether "
    "your taste is widening or narrowing, how often you go looking for something new, and when in the week you "
    "listen."), unsafe_allow_html=True)

source = st.segmented_control("Whose listening?", ["Demo listener", "Your Spotify data"], default="Demo listener",
                              key="source", help="The demo listener is synthetic: three years of made-up plays.")
notes: list[str] = []
if source == "Your Spotify data":
    with st.expander("How to get your data, and what happens to it", expanded=False):
        st.markdown(
            "1. On spotify.com, open **Account → Privacy settings → Download your data**.\n"
            "2. Tick **Extended streaming history** (every play since you joined; Spotify takes up to 30 days) or "
            "**Account data** (the last year; usually within 5 days).\n"
            "3. Upload the .zip Spotify emails you, or the `Streaming_History_Audio_*.json` / "
            "`StreamingHistory_music_*.json` files inside it.\n\n"
            "You can also upload the CSVs written by `python main.py`: `saved_tracks.csv` on its own is analysed by "
            "the date each track was saved, and `saved_tracks.csv` or `top_artists.csv` added to a streaming-history "
            "upload supplies genres.\n\n"
            "**Privacy.** Files are read in memory for this session only and never saved. IP addresses, country, "
            "device and username are dropped as soon as a file is opened.")
    files = st.file_uploader("Upload Spotify export files (.zip or .json) or pipeline CSVs", type=["zip", "json", "csv"],
                             accept_multiple_files=True, key="uploads")
    if not files:
        st.info("Upload your files above, or switch to the demo listener to explore the app first.")
        st.stop()
    try:
        events, kind, notes = uploaded(tuple((f.name, f.getvalue()) for f in files))
    except history.UnsupportedFile as exc:
        st.error(f"That upload could not be used. {exc}")
        st.stop()
    if events.empty:
        st.error("No music plays were found in those files (podcasts and audiobooks are skipped).")
        st.stop()
else:
    events, kind = demo(), "plays"

if source == "Your Spotify data":
    if st.session_state.get("genre_map"):
        events = history.attach_genres(events, {k.strip().lower(): ",".join(v)
                                                for k, v in st.session_state["genre_map"].items()})
    genre_panel(events, "plays" if kind == "plays" else "saved tracks")

plays = kind == "plays"
has_minutes = plays and events["ms_played"].notna().any()
noun, nouns = ("play", "plays") if plays else ("saved track", "saved tracks")

# ── controls ─────────────────────────────────────────────────────────────────────────────────────
months = pd.to_datetime(events["ts"], utc=True).dt.tz_localize(None).dt.to_period("M")
all_months = pd.period_range(months.min(), months.max(), freq="M")
c1, c2, c3 = st.columns([2.2, 1, 1])
if len(all_months) > 1:
    lo, hi = c1.select_slider("Period", options=list(all_months), value=(all_months[0], all_months[-1]),
                              format_func=lambda p: p.strftime("%b %Y"), key="period")
else:
    lo = hi = all_months[0]
    c1.markdown(f"**Period:** {lo.strftime('%b %Y')}")
min_sec = c2.slider("A play counts after (seconds)", 0, 60, 30, 5, key="min_sec", disabled=not has_minutes,
                    help="Spotify counts a stream after 30 seconds. Shorter plays are mostly skips.")
weight_by = c3.radio("Measure listening by", ["Plays", "Minutes"], key="weight_by", horizontal=True,
                     disabled=not has_minutes, help="Minutes give long tracks more weight than short ones.")

ev = events[(months >= lo) & (months <= hi)].copy()
in_period = ev                      # every play in the period, before the threshold (skips are short plays)
if has_minutes:
    ev = ev[ev["ms_played"].fillna(0) >= min_sec * 1000]
if ev.empty:
    st.warning("Nothing to show for this period and threshold. Widen the period or lower the threshold.")
    st.stop()
use_minutes = has_minutes and weight_by == "Minutes"
w = ev["ms_played"] / 60000 if use_minutes else None
unit = "minutes" if use_minutes else nouns
for n in notes:
    st.caption(n)

# ── headline ─────────────────────────────────────────────────────────────────────────────────────
artist_sh = an.label_shares(ev["artist_name"], w)
a_hhi = an.hhi(artist_sh)
genre_sh, coverage = an.genre_shares(ev, weights=w)
span_days = max((ev["ts"].max() - ev["ts"].min()).days, 1)
first = [("Listening time", f"{ev['ms_played'].sum() / 3.6e6:,.0f} h", f"{span_days / 365.25:.1f} years of data")
         if has_minutes else ("Saved tracks", f"{len(ev):,}", f"{span_days / 365.25:.1f} years of saves")]
stats(first + [
    ((f"{nouns.capitalize()} counted"), f"{len(ev):,}", f"at least {min_sec}s each" if has_minutes else "in this period"),
    ("Artists", f"{ev['artist_name'].nunique():,}", f"{len(ev[['artist_name', 'track_name']].drop_duplicates()):,} different tracks"),
    ("Effective number of artists", f"{an.effective_number(a_hhi):,.1f}", f"HHI {a_hhi:,.0f}: {an.interpret_hhi(a_hhi).split(' (')[0]}"),
    ("Top 10 artists' share", f"{an.top_n_share(artist_sh, 10):.0%}", f"of {unit}"),
])

# ═══ 1. concentration ═════════════════════════════════════════════════════════════════════════════
section("01", "How concentrated is it?",
        "The <strong>HHI</strong> adds up the squared shares (0–10,000); antitrust agencies call a market above 1,800 "
        "highly concentrated. Its inverse, the <strong>effective number</strong>, is easier to picture: the number of "
        "equally-played artists that would be just as concentrated. The <strong>Lorenz curve</strong> shows the whole "
        "distribution: the further it bows below the diagonal, the more your listening piles onto a few.")
dim = st.segmented_control("Concentration of", ["Artists", "Genres", "Tracks"], default="Artists", key="dim") or "Artists"
if dim == "Artists":
    shares = artist_sh
elif dim == "Genres":
    shares = genre_sh
else:
    shares = an.label_shares(ev["track_name"].astype(str) + " · " + ev["artist_name"], w)

if dim == "Genres" and shares.empty:
    st.info("No genres are available for this data. Spotify exports do not include genres: upload the pipeline's "
            "top_artists.csv or saved_tracks.csv alongside your history to add them.")
else:
    h = an.hhi(shares)
    g = an.gini(shares)
    top_n = st.slider(f"Top {dim.lower()} to compare", 1, min(50, max(len(shares), 1)), min(10, len(shares)), key="top_n")
    left, right = st.columns([1, 1.15])
    with left:
        lc = an.lorenz_curve(shares)
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=[0, 100], y=[0, 100], mode="lines", line=dict(color=MUTED, width=1.5, dash="dash"),
                                 name="Perfect equality", hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=lc["share_of_artists"] * 100, y=lc["share_of_listening"] * 100, mode="lines",
                                 line=dict(color=CYAN, width=3), fill="tonexty", fillcolor="rgba(27,174,194,.14)",
                                 name="You", hovertemplate=f"Bottom %{{x:.0f}}% of {dim.lower()}: %{{y:.0f}}% of {unit}<extra></extra>"))
        glow(fig, lc["share_of_artists"] * 100, lc["share_of_listening"] * 100, CYAN)
        fig.add_annotation(x=38, y=47, text="Perfect equality", showarrow=False, font=dict(color=MUTED), textangle=-38)
        style(fig, 380, f"Share of {dim.lower()} (least played first, %)", f"Share of {unit} (%)")
        fig.update_xaxes(range=[0, 100]); fig.update_yaxes(range=[0, 100])
        idx = np.linspace(0, len(lc) - 1, min(len(lc), 21)).round().astype(int)
        show(fig, f"Lorenz curve: how evenly your {unit} spread across {dim.lower()}",
             (lc.iloc[idx] * 100).round(1).rename(columns={"share_of_artists": f"Share of {dim.lower()} (%)",
                                                          "share_of_listening": f"Share of {unit} (%)"}),
             note=f"Gini {g:.2f} (0 = every one equal, 1 = one takes everything).", key="lorenz")
    with right:
        top = shares.head(top_n)[::-1]
        fig = go.Figure(go.Bar(x=top.values * 100, y=top.index, orientation="h", marker=dict(color=CYAN, cornerradius=4),
                               text=[f"{v:.1%}" for v in top.values], textposition="outside", textfont=dict(color=INK),
                               hovertemplate="%{y}: %{x:.1f}%<extra></extra>", cliponaxis=False))
        style(fig, max(380, 26 * len(top) + 60), f"Share of {unit} (%)")
        fig.update_xaxes(range=[0, top.max() * 100 * 1.22])
        show(fig, f"Your top {top_n} {dim.lower()}",
             pd.DataFrame({dim[:-1]: shares.index, f"Share of {unit} (%)": (shares.values * 100).round(2)}).head(top_n),
             key="topbar")
    note = (f" Genres are known for {coverage:.0%} of {unit}; the rest are left out rather than counted as one "
            "giant \"unknown\" genre." if dim == "Genres" else "")
    takeaway(f"Your top {top_n} {dim.lower()} take <strong>{an.top_n_share(shares, top_n):.0%}</strong> of your {unit}. "
             f"The HHI is <strong>{h:,.0f}</strong> ({an.interpret_hhi(h)}), the same as spreading your listening "
             f"evenly across <strong>{an.effective_number(h):,.1f}</strong> {dim.lower()}.{note}")

# ═══ 2. diversity over time ═══════════════════════════════════════════════════════════════════════
section("02", "Is your taste widening or narrowing?",
        "Diversity is measured each month with Shannon's index and shown as an <strong>effective number</strong> "
        "(e<sup>H</sup>): the number of equally-played artists that would be just as varied. Busy months naturally "
        "look more diverse, so by default every month is compared on the same number of randomly drawn "
        f"{nouns}, repeated 30 times; the band shows the middle 80% of those draws.")
d1, d2, d3, d4 = st.columns(4)
by = d1.radio("Diversity of", ["artist", "genre"], format_func=lambda x: x.capitalize() + "s", key="div_by", horizontal=True)
measure = d2.radio("Shown as", ["effective", "evenness"], key="div_measure", horizontal=True,
                   format_func={"effective": "Effective number", "evenness": "Evenness (0–1)"}.get,
                   help="Evenness divides Shannon's index by its maximum, so 1 means every artist that month was played equally.")
freq = d3.radio("Per", ["M", "Q"], format_func={"M": "Month", "Q": "Quarter"}.get, key="div_freq", horizontal=True)
per_period = ev.assign(p=pd.to_datetime(ev["ts"], utc=True).dt.tz_localize(None).dt.to_period(freq)).groupby("p").size()
default_n = int(max(10, min(200, per_period.quantile(.25) if len(per_period) else 10)))
equal = d4.number_input(f"{nouns.capitalize()} drawn per period", 10, 2000, default_n, 10, key="div_n",
                        help=f"Periods with fewer {nouns} than this are left out.")
raw = st.checkbox("Use every play instead (not comparable across busy and quiet periods)", key="div_raw")
div = diversity(ev[["ts", "artist_name", "genres"]], by, freq, measure, None if raw else int(equal))
if div.empty:
    st.info(f"No period has {int(equal)} {nouns}{' with genres' if by == 'genre' else ''}. Lower the number drawn per period.")
else:
    label = {"effective": f"Effective number of {by}s", "evenness": "Evenness"}[measure]
    fig = go.Figure()
    if not raw:
        fig.add_trace(go.Scatter(x=list(div["period"]) + list(div["period"][::-1]), y=list(div["high"]) + list(div["low"][::-1]),
                                 fill="toself", fillcolor="rgba(149,91,254,.20)", line=dict(width=0), hoverinfo="skip",
                                 name="Middle 80% of draws"))
    fig.add_trace(go.Scatter(x=div["period"], y=div["value"], mode="lines+markers", line=dict(color=VIOLET, width=2.5),
                             marker=dict(size=8, color=VIOLET, line=dict(color=SURFACE, width=2)), name=label,
                             customdata=div["events"],
                             hovertemplate="%{x|%b %Y}: %{y:.2f}<br>%{customdata:,} " + nouns + "<extra></extra>"))
    glow(fig, div["period"], div["value"], VIOLET)
    style(fig, 380, "", label)
    show(fig, f"{label}, {'per month' if freq == 'M' else 'per quarter'}",
         div.assign(period=div["period"].dt.strftime("%Y-%m")).round(3).rename(
             columns={"period": "Period", "events": nouns.capitalize(), "value": label, "low": "10th percentile",
                      "high": "90th percentile"}), key="diversity")
    if len(div) >= 6:
        k = max(1, len(div) // 4)
        a, b = div["value"].head(k).mean(), div["value"].tail(k).mean()
        direction = "widened" if b > a else "narrowed"
        takeaway(f"Comparing your first {k} and last {k} {'months' if freq == 'M' else 'quarters'}, your taste has "
                 f"<strong>{direction}</strong>: {label.lower()} went from <strong>{a:.2f}</strong> to <strong>{b:.2f}</strong>.")

# ═══ 3. discovery ═════════════════════════════════════════════════════════════════════════════════
section("03", "Discovery or comfort?",
        f"An artist counts as <strong>new</strong> in the month of your first {noun} of them in the selected period. "
        f"The bars show what share of each month's {nouns} went to artists discovered that month.")
disc = an.discovery(ev)
shown = disc.iloc[1:] if len(disc) > 1 else disc      # the first month is 100% "new" by construction
fig = go.Figure(go.Bar(x=shown["period"], y=shown["share_new"] * 100, marker=dict(color=MAGENTA, cornerradius=3),
                       customdata=shown["new_artists"],
                       hovertemplate="%{x|%b %Y}: %{y:.0f}% to new artists<br>%{customdata} new artists<extra></extra>"))
style(fig, 340, "", f"Share of {nouns} to new artists (%)")
show(fig, f"Share of each month's {nouns} going to newly discovered artists",
     disc.assign(period=disc["period"].dt.strftime("%Y-%m"), share_new=(disc["share_new"] * 100).round(1))
     .rename(columns={"period": "Month", "events": nouns.capitalize(), "new_events": f"{nouns.capitalize()} of new artists",
                      "new_artists": "New artists", "share_new": "Share to new artists (%)"}),
     note="The first month is left out: every artist is new in it by definition.", key="discovery")
later = disc.iloc[1:] if len(disc) > 1 else disc
takeaway(f"You found about <strong>{later['new_artists'].mean():.1f}</strong> new artists a month, and they took "
         f"<strong>{later['share_new'].mean():.0%}</strong> of a typical month's {nouns}.")
if plays and events["skipped"].notna().any():
    sk = an.skip_rate(in_period)
    if not sk.empty:
        fig = go.Figure(go.Scatter(x=sk["period"], y=sk["skip_rate"] * 100, mode="lines+markers",
                                   line=dict(color=CYAN, width=2.5),
                                   marker=dict(size=8, symbol="diamond", color=CYAN, line=dict(color=SURFACE, width=2)),
                                   hovertemplate="%{x|%b %Y}: %{y:.1f}% skipped<extra></extra>"))
        glow(fig, sk["period"], sk["skip_rate"] * 100, CYAN)
        style(fig, 300, "", "Plays skipped (%)")
        show(fig, "How often you skipped", sk.assign(period=sk["period"].dt.strftime("%Y-%m"),
                                                    skip_rate=(sk["skip_rate"] * 100).round(1))
             .rename(columns={"period": "Month", "plays": "Plays", "skip_rate": "Skipped (%)"}),
             note="Skip flags come from the extended streaming history. All plays in the period count here, including "
                  "the short ones the threshold above leaves out elsewhere.", key="skips")

# ═══ 4. listening clock ═══════════════════════════════════════════════════════════════════════════
section("04", "When do you listen?" if plays else "When do you save music?",
        "Spotify records times in UTC; pick your time zone to see them on your own clock.")
tz = st.selectbox("Time zone", TIMEZONES, index=0, key="tz")
clock = an.listening_clock(ev, tz, "ms_played" if use_minutes else None)
if use_minutes:
    clock = clock / 60000
fig = go.Figure(go.Heatmap(z=clock.values, x=[f"{h:02d}:00" for h in range(24)], y=clock.index, colorscale=SEQUENTIAL,
                           xgap=2, ygap=2, colorbar=dict(title=dict(text=unit.capitalize(), font=dict(color=MUTED)),
                                                         tickfont=dict(color=MUTED), outlinewidth=0),
                           hovertemplate="%{y} %{x}: %{z:,.0f} " + unit + "<extra></extra>"))
style(fig, 360)
fig.update_yaxes(autorange="reversed", showgrid=False); fig.update_xaxes(showgrid=False, dtick=3)
peak = clock.stack().idxmax()
show(fig, f"{unit.capitalize()} by day of week and hour ({tz})",
     clock.round(0).astype(int).rename(columns=lambda h: f"{h:02d}:00").reset_index(names="Day"), key="clock",
     note=f"Darkest cells are quietest. Busiest hour: {peak[0]}s at {peak[1]:02d}:00.")
weekend = clock.loc[["Saturday", "Sunday"]].to_numpy().sum() / 2
weekday = clock.drop(index=["Saturday", "Sunday"]).to_numpy().sum() / 5
takeaway(f"Your busiest hour is <strong>{peak[0]} at {peak[1]:02d}:00</strong>. An average weekend day has "
         f"<strong>{weekend / weekday:.1f}×</strong> the {unit} of an average weekday.")

# ═══ 5. artists ═══════════════════════════════════════════════════════════════════════════════════
section("05", "Your artists", f"Every artist in the period, with their monthly {nouns}. Click a column to sort.")
tab = an.artist_table(ev)
cols = {"artist_name": st.column_config.TextColumn("Artist"),
        "events": st.column_config.NumberColumn(nouns.capitalize(), format="%d"),
        "share": st.column_config.NumberColumn("Share", format="percent"),
        "first": st.column_config.DatetimeColumn("First", format="MMM YYYY"),
        "last": st.column_config.DatetimeColumn("Latest", format="MMM YYYY"),
        "monthly": st.column_config.LineChartColumn(f"Monthly {nouns}", width="medium")}
if "minutes" in tab:
    cols["minutes"] = st.column_config.NumberColumn("Minutes", format="%d")
show_cols = ["artist_name", "events"] + (["minutes"] if "minutes" in tab else []) + ["share", "first", "last", "monthly"]
st.dataframe(tab[show_cols], column_config=cols, hide_index=True, width="stretch", height=380)
pick = st.selectbox("Look at one artist", tab["artist_name"].tolist(), key="artist")
one = ev[ev["artist_name"] == pick]
m = one.assign(month=pd.to_datetime(one["ts"], utc=True).dt.tz_localize(None).dt.to_period("M").dt.to_timestamp()) \
    .groupby("month").size().reindex(pd.period_range(lo, hi, freq="M").to_timestamp(), fill_value=0)
fig = go.Figure(go.Bar(x=m.index, y=m.values, marker=dict(color=CYAN, cornerradius=3),
                       hovertemplate="%{x|%b %Y}: %{y} " + nouns + "<extra></extra>"))
style(fig, 280, "", nouns.capitalize())
row = tab.set_index("artist_name").loc[pick]
show(fig, f"{pick}: {nouns} per month", m.rename_axis("Month").reset_index(name=nouns.capitalize())
     .assign(Month=lambda d: d["Month"].dt.strftime("%Y-%m")), key="artist_chart",
     note=f"First {noun} {row['first']:%b %d, %Y}; {row['events']:,} {nouns} ({row['share']:.1%} of yours). "
          f"Genres: {', '.join(str(one['genres'].iloc[0]).split(',')) if one['genres'].iloc[0] != an.UNKNOWN else 'not known'}.")
top_tracks = one.groupby("track_name").size().sort_values(ascending=False).head(10)
st.dataframe(top_tracks.rename_axis("Track").reset_index(name=nouns.capitalize()), hide_index=True, width="stretch")

# ═══ methods ═════════════════════════════════════════════════════════════════════════════════════
section("06", "Methods and downloads", "How every number on this page is computed.")
with st.expander("Methods"):
    st.markdown(f"""
- **Shares.** Each {noun} counts once (or by its minutes). An artist tagged with several genres splits its weight
  evenly across them; {noun}s without a known genre are left out of genre measures, and the share that had one is
  reported as coverage.
- **HHI** = 10,000 × Σ sᵢ². Bands follow the 2023 U.S. DOJ/FTC Merger Guidelines: under 1,000 unconcentrated,
  1,000–1,800 moderately concentrated, above 1,800 highly concentrated. **Effective number** = 10,000 / HHI.
- **Gini and Lorenz curve** use the same shares, sorted from least to most played.
- **Diversity over time.** Shannon's H = −Σ pᵢ ln pᵢ per period, shown as e^H (effective number) or H / ln(categories)
  (evenness). H rises with sample size, so each period is subsampled to the same number of {nouns} 30 times without
  replacement; the line is the mean and the band the 10th–90th percentiles. Periods with fewer {nouns} are dropped.
- **Discovery.** An artist is new in the month of their first {noun} within the selected period.
- **A play** is counted after {min_sec} seconds (Spotify's own threshold for a stream is 30). Podcasts and audiobooks
  are excluded.
- **Demo listener.** Synthetic: invented artists and tracks with realistic habits (favourites, a widening taste,
  bursts of new discoveries, commute and evening peaks).
""")
summary = pd.DataFrame({"Measure": ["Artists", "Effective number of artists", "Artist HHI", "Artist Gini",
                                    "Top-10 artist share", "Genre HHI", "Genre coverage"],
                        "Value": [ev["artist_name"].nunique(), round(an.effective_number(a_hhi), 2), round(a_hhi),
                                  round(an.gini(artist_sh), 3), round(an.top_n_share(artist_sh, 10), 3),
                                  round(an.hhi(genre_sh)) if len(genre_sh) else None, round(coverage, 3)]})
c1, c2 = st.columns(2)
c1.download_button("Download the summary (CSV)", summary.to_csv(index=False), "listening_summary.csv", "text/csv")
c2.download_button("Download the artist table (CSV)", tab.drop(columns="monthly").to_csv(index=False),
                   "artists.csv", "text/csv")

st.markdown('<footer class="footer">Built on the Spotify Listening Analytics pipeline. Spotify is a trademark of '
            'Spotify AB; this project is not affiliated with or endorsed by Spotify. '
            '<a href="https://github.com/ingriddy1017/Spotify-Listening-Analytics" target="_blank" rel="noopener">'
            'View the code on GitHub<span class="sr-only"> (opens in a new tab)</span></a>.</footer>',
            unsafe_allow_html=True)
a11y_helper()
