"""
Free genre lookups for artists that Spotify won't give genres for.

Spotify's Development Mode blocks the batch artist lookup, and Last.fm API keys now need a paid plan, so this
module tries free sources in turn:

  musicbrainz  MusicBrainz (no key). Community-voted genres, ranked by votes. Also links the artist to Wikidata.
  wikidata     Wikidata (no key). Artists MusicBrainz linked to Wikidata, then the rest by exact name, in batch
               queries of 50 names. Works without MusicBrainz, so it is the quickest no-setup option.
  discogs      Discogs (free personal token, optional). Genres and styles counted across the artist's releases.
  lastfm       Last.fm (API key, optional). Top user tags, kept for anyone who already has a key.

Every source returns at most three lower-case genres per artist. Tags that are not genres ("seen live",
"favorites", nationalities, decades) are dropped. The first source that finds something wins, so one artist's
genres always come from one taxonomy.

MusicBrainz asks automated clients to identify themselves with contact details (a URL or email). Set
GENRE_LOOKUP_CONTACT (environment variable or Streamlit secret); without it MusicBrainz refuses requests, so it
is skipped and Wikidata looks artists up by name instead. Results are cached in a JSON file so each artist is
looked up once.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from pathlib import Path
from typing import Callable, Iterable, Optional

import requests

SOURCES = ("musicbrainz", "wikidata", "discogs", "lastfm")
SOURCE_LABELS = {"musicbrainz": "MusicBrainz", "wikidata": "Wikidata", "discogs": "Discogs", "lastfm": "Last.fm"}
MB_URL = "https://musicbrainz.org/ws/2/"
WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
DISCOGS_SEARCH = "https://api.discogs.com/database/search"
LASTFM_URL = "https://ws.audioscrobbler.com/2.0/"
MAX_GENRES = 3

# Tags people use that describe something other than a genre.
NOT_GENRES = {
    "seen live", "favorites", "favourites", "favorite", "favourite", "awesome", "love", "loved", "beautiful",
    "female vocalists", "male vocalists", "female vocalist", "male vocalist", "vocalist", "singer-songwriter band",
    "spotify", "my music", "check out", "under 2000 listeners", "all", "good", "cool", "best", "amazing",
    "british", "american", "english", "canadian", "australian", "korean", "japanese", "french", "german",
    "swedish", "irish", "uk", "usa", "us", "scottish", "dutch", "spanish", "italian", "brazilian", "mexican",
}
_DECADE = re.compile(r"^(\d{2}|\d{4})s$")


class LookupError_(RuntimeError):
    """A source answered with an error (rate limit, server busy). Raised so callers can back off."""


def normalize_name(name: str) -> str:
    """Case-, accent- and punctuation-insensitive key for matching artist names across sources."""
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().casefold()
    s = re.sub(r"&", " and ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return re.sub(r"^the ", "", s)


def clean_genre(tag: str) -> Optional[str]:
    t = re.sub(r"\s+", " ", str(tag).strip().lower())
    t = re.sub(r" music$", "", t)                       # Wikidata: "pop music" -> "pop"
    if not t or t in NOT_GENRES or _DECADE.match(t) or len(t) > 40:
        return None
    return t


def top_genres(tags: Iterable[tuple[str, float]], k: int = MAX_GENRES) -> list[str]:
    """Highest-counted genres first, cleaned and de-duplicated, at most k."""
    out: list[str] = []
    for name, _ in sorted(tags, key=lambda x: -float(x[1] or 0)):
        g = clean_genre(name)
        if g and g not in out:
            out.append(g)
        if len(out) == k:
            break
    return out


# ── HTTP with polite pacing ──────────────────────────────────────────────────────────────────────
class Client:
    """One requests session per lookup run, pacing each host to its documented rate limit."""

    INTERVAL = {"musicbrainz.org": 1.1, "api.discogs.com": 1.05, "ws.audioscrobbler.com": 0.25,
                "query.wikidata.org": 1.0}

    def __init__(self, contact: Optional[str] = None, session: Optional[requests.Session] = None):
        self.contact = (contact or "").strip()
        self.session = session or requests.Session()
        agent = "ListeningAnalytics/1.1"
        self.session.headers["User-Agent"] = f"{agent} ( {self.contact} )" if self.contact else agent
        self._last: dict[str, float] = {}

    def get(self, url: str, host: str, retries: int = 3, **kw) -> dict:
        for attempt in range(retries + 1):
            wait = self.INTERVAL.get(host, 0) - (time.monotonic() - self._last.get(host, 0))
            if wait > 0:
                time.sleep(wait)
            self._last[host] = time.monotonic()
            resp = self.session.get(url, timeout=15, **kw)
            if resp.status_code in (429, 502, 503, 504) and attempt < retries:
                time.sleep(2 ** attempt * 2)
                continue
            if resp.status_code >= 400:
                raise LookupError_(f"{host} returned HTTP {resp.status_code}")
            data = resp.json()
            if isinstance(data, dict) and "error" in data and host == "musicbrainz.org":
                if attempt < retries:                      # "server is busy": back off and retry
                    time.sleep(2 ** attempt * 2)
                    continue
                raise LookupError_(f"MusicBrainz: {data['error']}")
            return data
        raise LookupError_(f"{host}: gave up after {retries} retries")


# ── sources ──────────────────────────────────────────────────────────────────────────────────────
def musicbrainz(name: str, client: Client) -> tuple[list[str], Optional[str]]:
    """(genres, wikidata QID) for the best exact-name match, or ([], None)."""
    found = client.get(MB_URL + "artist", "musicbrainz.org",
                       params={"query": f'artist:"{name}"', "fmt": "json", "limit": 5}).get("artists", [])
    key = normalize_name(name)
    match = next((a for a in found if a.get("score", 0) >= 85 and
                  (normalize_name(a.get("name", "")) == key or
                   any(normalize_name(al.get("name", "")) == key for al in a.get("aliases") or []))), None)
    if not match:
        return [], None
    full = client.get(MB_URL + f"artist/{match['id']}", "musicbrainz.org",
                      params={"inc": "genres+tags+url-rels", "fmt": "json"})
    genres = top_genres((g["name"], g.get("count", 0)) for g in full.get("genres") or [])
    if not genres:   # fall back to free-form tags, which the cleaner filters
        genres = top_genres((g["name"], g.get("count", 0)) for g in full.get("tags") or [] if g.get("count", 0) > 0)
    qid = next((r["url"]["resource"].rsplit("/", 1)[-1] for r in full.get("relations") or []
                if r.get("type") == "wikidata" and r.get("url")), None)
    return genres, qid


_WD_GENRES = ("?item wikibase:sitelinks ?sl ; p:P136 ?st . ?st ps:P136 ?g ; wikibase:rank ?rank . "
              "FILTER(?rank != wikibase:DeprecatedRank) "
              '?g rdfs:label ?label ; wikibase:sitelinks ?gsl . FILTER(LANG(?label) = "en") ')


def _wikidata_rows(query: str, client: Client) -> list[dict[str, str]]:
    data = client.get(WIKIDATA_SPARQL, "query.wikidata.org", params={"query": query},
                      headers={"Accept": "application/sparql-results+json"})
    return [{k: v["value"] for k, v in b.items()} for b in data.get("results", {}).get("bindings", [])]


def _rank_wikidata(rows: list[dict[str, str]], key: str) -> dict[str, list[str]]:
    """Group SPARQL rows by `key`. When a key matches several items (two bands called Genesis), keep the
    best-known one (most Wikipedia sitelinks). Genres: preferred-rank statements first, then better-known
    genres first."""
    best: dict[str, tuple[int, str]] = {}
    for r in rows:
        sl = int(r.get("sl", 0) or 0)
        if r[key] not in best or sl > best[r[key]][0]:
            best[r[key]] = (sl, r["item"])
    tags: dict[str, list[tuple[str, float]]] = {}
    for r in rows:
        if r["item"] != best[r[key]][1]:
            continue
        score = int(r.get("gsl", 0) or 0) + (10_000 if r.get("rank", "").endswith("PreferredRank") else 0)
        tags.setdefault(r[key], []).append((r["label"], score))
    return {k: top_genres(v) for k, v in tags.items()}


def wikidata(qids: list[str], client: Client) -> dict[str, list[str]]:
    """Genres (P136) for Wikidata items (QIDs from MusicBrainz links), one query per 150 items."""
    out: dict[str, list[str]] = {}
    qids = [q for q in qids if re.fullmatch(r"Q\d+", q)]
    for i in range(0, len(qids), 150):
        query = ("SELECT ?item ?q ?sl ?label ?rank ?gsl WHERE { VALUES ?item { "
                 + " ".join(f"wd:{q}" for q in qids[i:i + 150]) + " } BIND(STRAFTER(STR(?item), \"entity/\") AS ?q) "
                 + _WD_GENRES + "}")
        out.update(_rank_wikidata(_wikidata_rows(query, client), "q"))
    return out


def _sparql_string(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def wikidata_by_name(names: list[str], client: Client) -> dict[str, list[str]]:
    """Genres for artists found by exact name, no MusicBrainz needed, one query per 50 names. Only items with
    a MusicBrainz artist ID (P434) count, which keeps out films, places and books that share the name.
    Labels are matched in English and in Wikidata's language-neutral "mul" label."""
    out: dict[str, list[str]] = {}
    for i in range(0, len(names), 50):
        batch = names[i:i + 50]
        values = " ".join(f"{_sparql_string(n)}@en {_sparql_string(n)}@mul" for n in batch)
        query = ("SELECT ?name ?item ?sl ?label ?rank ?gsl WHERE { VALUES ?name { " + values + " } "
                 "?item rdfs:label ?name ; wdt:P434 ?mbid . " + _WD_GENRES + "}")
        out.update(_rank_wikidata(_wikidata_rows(query, client), "name"))
    return out


def discogs(name: str, token: str, client: Client) -> list[str]:
    """Styles (more specific than genres) counted across the artist's releases, genres as a fallback."""
    data = client.get(DISCOGS_SEARCH, "api.discogs.com",
                      params={"artist": name, "type": "release", "per_page": 50},
                      headers={"Authorization": f"Discogs token={token}"})
    styles: dict[str, int] = {}
    genres: dict[str, int] = {}
    for r in data.get("results", []):
        for s in r.get("style") or []:
            styles[s] = styles.get(s, 0) + 1
        for g in r.get("genre") or []:
            genres[g] = genres.get(g, 0) + 1
    return top_genres(styles.items()) or top_genres(genres.items())


def lastfm(name: str, api_key: str, client: Client) -> list[str]:
    data = client.get(LASTFM_URL, "ws.audioscrobbler.com",
                      params={"method": "artist.gettoptags", "artist": name, "api_key": api_key,
                              "format": "json", "autocorrect": 1})
    tags = (data.get("toptags") or {}).get("tag") or []
    return top_genres((t.get("name", ""), t.get("count", 0)) for t in tags)


# ── cache ────────────────────────────────────────────────────────────────────────────────────────
class GenreCache:
    """{source: {normalized artist name: [genres]}} in a JSON file (or in memory when path is None).
    Misses are cached as [] so an artist isn't looked up again. It lists your artists, so it is
    gitignored."""

    def __init__(self, path: Optional[str | Path] = None):
        self.path = Path(path) if path else None
        self.data: dict[str, dict[str, list[str]]] = {}
        if self.path and self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                self.data = {}

    def get(self, source: str, name: str) -> Optional[list[str]]:
        return self.data.get(source, {}).get(normalize_name(name))

    def put(self, source: str, name: str, genres: list[str]) -> None:
        self.data.setdefault(source, {})[normalize_name(name)] = genres

    def save(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, indent=0, sort_keys=True), encoding="utf-8")


# ── orchestration ────────────────────────────────────────────────────────────────────────────────
def lookup_genres(names: Iterable[str], sources: Iterable[str] = ("musicbrainz", "wikidata"),
                  contact: Optional[str] = None, discogs_token: Optional[str] = None,
                  lastfm_key: Optional[str] = None, cache: Optional[GenreCache] = None,
                  progress: Optional[Callable[[int, int, str], None]] = None,
                  client: Optional[Client] = None) -> tuple[dict[str, list[str]], dict]:
    """Look up genres for artist names, trying the chosen sources in SOURCES order.

    Returns ({artist name: [genres]} for the artists found, report). The report counts artists found per
    source, lists sources that were skipped and why, and records errors (a source that errors is dropped for
    the rest of the run; artists already found are kept)."""
    names = list(dict.fromkeys(n for n in names if isinstance(n, str) and n.strip()))
    wanted = [s for s in SOURCES if s in set(sources)]
    cache = cache or GenreCache()
    client = client or Client(contact)
    report: dict = {"found": {s: 0 for s in wanted}, "cached": 0, "skipped": {}, "errors": {}, "looked_up": len(names)}
    if "musicbrainz" in wanted and not client.contact:
        report["skipped"]["musicbrainz"] = "needs contact details (set GENRE_LOOKUP_CONTACT)"
        wanted.remove("musicbrainz")
    if "discogs" in wanted and not discogs_token:
        report["skipped"]["discogs"] = "needs a Discogs personal access token"
        wanted.remove("discogs")
    if "lastfm" in wanted and not lastfm_key:
        report["skipped"]["lastfm"] = "needs a Last.fm API key"
        wanted.remove("lastfm")

    result: dict[str, list[str]] = {}
    qids: dict[str, str] = {}
    pending = list(names)

    def run(source: str, fn: Callable[[str], list[str]]) -> None:
        nonlocal pending
        still = []
        for i, name in enumerate(pending):
            if progress:
                progress(i, len(pending), f"{SOURCE_LABELS[source]}: {name}")
            hit = cache.get(source, name)
            if hit is None and source not in report["errors"]:
                try:
                    hit = fn(name)
                    cache.put(source, name, hit)
                except (LookupError_, requests.RequestException, ValueError) as exc:
                    report["errors"][source] = str(exc)
                    hit = None
            elif hit is not None:
                report["cached"] += 1
            if hit:
                result[name] = hit
                report["found"][source] += 1
            else:
                still.append(name)
        pending = still

    if "musicbrainz" in wanted:
        def mb(name: str) -> list[str]:
            genres, qid = musicbrainz(name, client)
            if qid:
                qids[name] = qid
                cache.put("musicbrainz_qid", name, [qid])
            return genres
        for n in pending:                                  # QIDs remembered from earlier runs
            q = cache.get("musicbrainz_qid", n)
            if q:
                qids[n] = q[0]
        run("musicbrainz", mb)
    if "wikidata" in wanted and pending:
        if progress:
            progress(0, 1, "Wikidata: batch queries")
        report["cached"] += sum(1 for n in pending if cache.get("wikidata", n) is not None)
        todo = [n for n in pending if cache.get("wikidata", n) is None]
        by_link = {n: qids[n] for n in todo if n in qids}
        by_name = [n for n in todo if n not in qids]
        try:
            if by_link:            # artists MusicBrainz linked to a Wikidata item
                found = wikidata(sorted(set(by_link.values())), client)
                for n, q in by_link.items():
                    cache.put("wikidata", n, found.get(q, []))
            if by_name:            # everyone else, by exact name
                found = wikidata_by_name(by_name, client)
                for n in by_name:
                    cache.put("wikidata", n, found.get(n, []))
        except (LookupError_, requests.RequestException, ValueError, KeyError) as exc:
            report["errors"]["wikidata"] = str(exc)
        still = []
        for n in pending:          # artists Wikidata doesn't know are left for the next source
            hit = cache.get("wikidata", n)
            if hit:
                result[n] = hit
                report["found"]["wikidata"] += 1
            else:
                still.append(n)
        pending = still
    if "discogs" in wanted and pending:
        run("discogs", lambda n: discogs(n, discogs_token, client))
    if "lastfm" in wanted and pending:
        run("lastfm", lambda n: lastfm(n, lastfm_key, client))
    cache.save()
    report["not_found"] = len(pending)
    return result, report
