"""Patch the installed BluePopcorn package.

Refuse seerr_request when a different TMDB id with the same normalized title
and year is already available, processing, or partially available. Search
results expose popularity, vote_count, and a bounded top cast, and a year
anywhere in the query is a post-filter with a title-only retry.
"""

from __future__ import annotations

from pathlib import Path


ROOT = Path("/opt/venv/lib/python3.12/site-packages/bluepopcorn")


def replace(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    if new in text:
        return
    if old not in text:
        raise RuntimeError(f"Patch target not found in {path}: {old!r}")
    path.write_text(text.replace(old, new, 1))


seerr = ROOT / "seerr.py"
replace(
    seerr,
    '''    return 1

# Common shorthands users type → list of canonical names to try (first match wins)
''',
    '''    return 1


_YEAR_TOKEN = re.compile(r"\\b((?:19|20)\\d{2})\\b")


def _split_query_year(query: str) -> tuple[int | None, str, str | None]:
    """Split a query into ``(year, search_text, title_only)``.

    A year with title text before it is removed and used as a post-filter.
    Tokens after that year are extra (a cast name, for example): they stay
    on ``search_text``, and ``title_only`` is the text before the year so an
    empty search can retry without them.

    A leading year ("2001: A Space Odyssey") or a year-only query ("1917")
    stays in the search text. Stripping it would change the title.
    """
    match = _YEAR_TOKEN.search(query)
    if not match:
        return None, query, None
    before = query[: match.start()].strip().rstrip(" ([{-:;,.")
    after = query[match.end() :].strip().lstrip(" )]}/-:;,.")
    before = re.sub(r"\\s+", " ", before).strip()
    after = re.sub(r"\\s+", " ", after).strip()
    if not before:
        return None, query, None
    year = int(match.group(1))
    if not after:
        return year, before, None
    search_text = re.sub(r"\\s+", " ", f"{before} {after}").strip()
    return year, search_text, before


# Common shorthands users type → list of canonical names to try (first match wins)
''',
)
replace(
    seerr,
    r'''        # Only strip trailing years — preserves "2001: A Space Odyssey", "1917", "Blade Runner 2049"
        year_match = re.search(r"\s+((?:19|20)\d{2})\s*$", query)
        want_year = int(year_match.group(1)) if year_match else None

        # Strip filler words and the trailing year from the search query.
        # TMDB treats years as title text ("Alexander 2004" matches a concert film).
        # We search without the year and use it as a post-filter instead.
        # If no results match the year (it's part of the title, e.g. "Blade Runner 2049"),
        # we retry with the full query.
        cleaned = re.sub(r"\b(movie|film|tv|show|series)\b", "", query, flags=re.IGNORECASE).strip()
        cleaned = re.sub(r"\s+", " ", cleaned)
        full_query = cleaned or query  # query with year intact (for retry)
        search_query = full_query
        if want_year:
            stripped = re.sub(r"\s+(19|20)\d{2}\s*$", "", full_query).strip()
            if stripped:  # don't strip if query IS the year (e.g. "2012")
                search_query = stripped
''',
    r'''        # Pull a year out from anywhere in the query and use it as a post-filter.
        # A mid-string year ("The Odyssey 2026 Matt Damon") is not title text.
        # Leading years ("2001: A Space Odyssey") and a year-only query ("1917")
        # stay in the search text. If no results match the year (it is part of
        # the title, e.g. "Blade Runner 2049"), we retry with the full query.
        # TMDB treats years as title text ("Alexander 2004" matches a concert film).
        cleaned = re.sub(r"\b(movie|film|tv|show|series)\b", "", query, flags=re.IGNORECASE).strip()
        cleaned = re.sub(r"\s+", " ", cleaned)
        full_query = cleaned or query  # query with year intact (for retry)
        want_year, search_query, title_only = _split_query_year(full_query)
''',
)
replace(
    seerr,
    '''        # Post-filter by media type and year if the user specified them
        if want_movie or want_tv or want_year:
            filtered = results
            if want_movie and not want_tv:
                filtered = [r for r in filtered if r.media_type == "movie"]
            elif want_tv and not want_movie:
                filtered = [r for r in filtered if r.media_type == "tv"]
            if want_year:
                filtered = [r for r in filtered if r.year == want_year]
            if filtered:
                results = filtered
            elif want_year and search_query != full_query:
                # Year filter found nothing — year may be part of the title
                # (e.g. "Blade Runner 2049"). Retry with original query.
                log.info("Year filter empty, retrying with full query: %s", full_query)
                resp = await self._try_search(full_query)
                data = resp.json()
                raw_retry = data.get("results", [])
                q_full = full_query.lower()
                raw_retry.sort(key=lambda x: (
                    _title_match_rank(x, q_full),
                    -x.get("popularity", 0),
                ))
                results = self._parse_results(raw_retry)
                if want_movie and not want_tv:
                    type_filtered = [r for r in results if r.media_type == "movie"]
                    if type_filtered:
                        results = type_filtered
                elif want_tv and not want_movie:
                    type_filtered = [r for r in results if r.media_type == "tv"]
                    if type_filtered:
                        results = type_filtered

        log.info("Seerr search returned %d results", len(results))
        return results

    async def _try_search(self, query: str) -> httpx.Response:
''',
    '''        # Post-filter by media type and year if the user specified them.
        # When the year sat in the middle of the query, title + extra tokens
        # (a cast name, for example) can miss entirely. Retry the title alone
        # with the same year filter before falling back to the full query.
        if want_movie or want_tv or want_year:
            filtered = self._narrow_search_results(
                results,
                want_movie=want_movie,
                want_tv=want_tv,
                want_year=want_year,
                year_was_stripped=search_query != full_query,
            )
            if filtered:
                results = filtered
            elif title_only and title_only != search_query:
                log.info("Search empty, retrying title only: %s", title_only)
                resp = await self._try_search(title_only)
                data = resp.json()
                raw_title = data.get("results", [])
                q_title = title_only.lower()
                raw_title.sort(key=lambda x: (
                    _title_match_rank(x, q_title),
                    -x.get("popularity", 0),
                ))
                title_hits = self._narrow_search_results(
                    self._parse_results(raw_title),
                    want_movie=want_movie,
                    want_tv=want_tv,
                    want_year=want_year,
                    year_was_stripped=True,
                )
                if title_hits:
                    results = title_hits
                elif want_year and search_query != full_query:
                    results = await self._retry_search_full_query(
                        full_query, want_movie=want_movie, want_tv=want_tv,
                    )
            elif want_year and search_query != full_query:
                results = await self._retry_search_full_query(
                    full_query, want_movie=want_movie, want_tv=want_tv,
                )

        log.info("Seerr search returned %d results", len(results))
        return results

    @staticmethod
    def _narrow_search_results(
        items: list[SearchResult],
        *,
        want_movie: bool,
        want_tv: bool,
        want_year: int | None,
        year_was_stripped: bool,
    ) -> list[SearchResult]:
        """Apply media-type and year post-filters.

        An empty list means a stripped year eliminated every hit and the
        caller should retry. When the year was not removed from the query,
        a miss keeps the type-filtered hits.
        """
        narrowed = items
        if want_movie and not want_tv:
            narrowed = [r for r in narrowed if r.media_type == "movie"]
        elif want_tv and not want_movie:
            narrowed = [r for r in narrowed if r.media_type == "tv"]
        if want_year is None:
            return narrowed
        year_hits = [r for r in narrowed if r.year == want_year]
        if year_hits:
            return year_hits
        if year_was_stripped:
            return []
        return narrowed

    async def _retry_search_full_query(
        self,
        full_query: str,
        *,
        want_movie: bool,
        want_tv: bool,
    ) -> list[SearchResult]:
        """Retry with the year left in the title (e.g. Blade Runner 2049)."""
        log.info("Year filter empty, retrying with full query: %s", full_query)
        resp = await self._try_search(full_query)
        data = resp.json()
        raw_retry = data.get("results", [])
        q_full = full_query.lower()
        raw_retry.sort(key=lambda x: (
            _title_match_rank(x, q_full),
            -x.get("popularity", 0),
        ))
        results = self._parse_results(raw_retry)
        if want_movie and not want_tv:
            type_filtered = [r for r in results if r.media_type == "movie"]
            if type_filtered:
                results = type_filtered
        elif want_tv and not want_movie:
            type_filtered = [r for r in results if r.media_type == "tv"]
            if type_filtered:
                results = type_filtered
        return results

    async def _try_search(self, query: str) -> httpx.Response:
''',
)
replace(
    seerr,
    '''            vote_avg = item.get("voteAverage")
            vote_count = item.get("voteCount", 0) or 0
            rating = round(vote_avg, 1) if vote_avg and vote_count >= self.min_rating_votes else None

            results.append(
                SearchResult(
                    tmdb_id=item["id"],
                    title=title,
                    year=year,
                    media_type=media_type,
                    overview=item.get("overview") or "",
                    status=status,
                    poster_path=item.get("posterPath"),
                    rating=rating,
                    download_progress=download_progress,
                )
            )
''',
    '''            vote_avg = item.get("voteAverage")
            vote_count = item.get("voteCount", 0) or 0
            rating = round(vote_avg, 1) if vote_avg and vote_count >= self.min_rating_votes else None
            popularity_raw = item.get("popularity")
            try:
                popularity = round(float(popularity_raw), 3) if popularity_raw is not None else None
            except (TypeError, ValueError):
                popularity = None

            results.append(
                SearchResult(
                    tmdb_id=item["id"],
                    title=title,
                    year=year,
                    media_type=media_type,
                    overview=item.get("overview") or "",
                    status=status,
                    poster_path=item.get("posterPath"),
                    rating=rating,
                    download_progress=download_progress,
                    popularity=popularity,
                    vote_count=int(vote_count),
                )
            )
''',
)
replace(
    seerr,
    '''        _empty: dict[str, Any] = {
            "trailer": None, "air_date": None, "download_progress": None,
            "collection_id": None, "collection_name": None, "season_count": None,
        }
''',
    '''        _empty: dict[str, Any] = {
            "trailer": None, "air_date": None, "download_progress": None,
            "collection_id": None, "collection_name": None, "season_count": None,
            "top_cast": (),
        }
''',
)
replace(
    seerr,
    '''            "collection_id": None,
            "collection_name": None,
            "season_count": None,
        }
''',
    '''            "collection_id": None,
            "collection_name": None,
            "season_count": None,
            "top_cast": self.extract_top_cast(data),
        }
''',
)
replace(
    seerr,
    '''    @staticmethod
    def extract_trailer(data: dict) -> str | None:
''',
    '''    @staticmethod
    def extract_top_cast(data: dict, limit: int = 3) -> tuple[str, ...]:
        """Top billed cast names from a Seerr detail payload.

        Seerr movie details expose ``credits.cast``; TV details expose the
        same shape mapped from aggregate credits. Only names are returned,
        capped at three so search hits stay small.
        """
        limit = min(max(int(limit), 0), 3)
        credits = data.get("credits") or {}
        if not isinstance(credits, dict):
            return ()
        cast = credits.get("cast") or []
        if not isinstance(cast, list):
            return ()
        ranked: list[tuple[int, int, str]] = []
        for index, person in enumerate(cast):
            if not isinstance(person, dict):
                continue
            name = str(person.get("name") or "").strip()
            if not name:
                continue
            order = person.get("order")
            try:
                order_key = int(order)
            except (TypeError, ValueError):
                order_key = 10**6
            ranked.append((order_key, index, name))
        ranked.sort()
        names: list[str] = []
        for _, _, name in ranked:
            if name not in names:
                names.append(name)
            if len(names) >= limit:
                break
        return tuple(names)

    @staticmethod
    def extract_trailer(data: dict) -> str | None:
''',
)

types_py = ROOT / "types.py"
replace(
    types_py,
    '''    collection_id: int | None = None  # TMDB collection ID (movies only)
    collection_name: str | None = None  # TMDB collection name (movies only)
''',
    '''    collection_id: int | None = None  # TMDB collection ID (movies only)
    collection_name: str | None = None  # TMDB collection name (movies only)
    popularity: float | None = None  # TMDB popularity, when the search payload has it
    vote_count: int | None = None  # TMDB vote count, including obscure titles
    top_cast: tuple[str, ...] = ()  # up to three billed names, filled by enrichment
''',
)

enrich = ROOT / "enrich.py"
replace(
    enrich,
    '''        if extras.get("season_count"):
            results[i].season_count = extras["season_count"]
''',
    '''        if extras.get("season_count"):
            results[i].season_count = extras["season_count"]
        top_cast = extras.get("top_cast") or ()
        if top_cast:
            results[i].top_cast = tuple(str(name) for name in top_cast if name)[:3]
''',
)

schemas = ROOT / "schemas.py"
replace(
    schemas,
    '''        "seasons": {
            "type": "array",
            "items": {"type": "integer"},
            "description": "Specific season numbers to request (TV only, optional — defaults to all)",
        },
    },
    "required": ["tmdb_id", "media_type"],
''',
    '''        "seasons": {
            "type": "array",
            "items": {"type": "integer"},
            "description": "Specific season numbers to request (TV only, optional — defaults to all)",
        },
        "override": {
            "type": "boolean",
            "description": (
                "Request this id even when a different same-title, same-year "
                "result is already available, processing, or partially available. "
                "Does not bypass the exact-id already-in-library check."
            ),
        },
    },
    "required": ["tmdb_id", "media_type"],
''',
)

prompts = ROOT / "prompts.py"
replace(
    prompts,
    '''  Returns: {results: [{tmdb_id, title, year, media_type, overview, status, poster_url, tmdb_rating, rt_rating, imdb_rating, trailer_url}], count}
''',
    '''  Returns: {results: [{tmdb_id, title, year, media_type, overview, status, popularity, vote_count, top_cast, poster_url, tmdb_rating, rt_rating, imdb_rating, trailer_url}], count}
''',
)
replace(
    prompts,
    '''seerr_request(tmdb_id: int, media_type: "movie"|"tv", seasons?: int[])
''',
    '''seerr_request(tmdb_id: int, media_type: "movie"|"tv", seasons?: int[], override?: bool)
''',
)
replace(
    prompts,
    '''  Request download. Deduplicates. TV auto-fetches all seasons unless specified. ''',
    '''  Request download. Deduplicates exact ids. Also refuses a different same-title, same-year copy that is available, processing, or partially available unless override=true. TV auto-fetches all seasons unless specified. ''',
)
replace(
    prompts,
    '''- seerr_search/seerr_recommend: {results: [{tmdb_id, title, year, media_type, overview, status, ...}], count}
''',
    '''- seerr_search/seerr_recommend: {results: [{tmdb_id, title, year, media_type, overview, status, popularity, vote_count, top_cast, ...}], count}
''',
)
replace(
    prompts,
    '''    "misspelled queries. Returns results with ratings, trailers, and "
    "availability status. Status values: 'not in the library' (can request), "
''',
    '''    "misspelled queries. A year anywhere in the query is a post-filter, "
    "and extra tokens after that year are dropped when the full query has no hits. "
    "Returns results with ratings, trailers, availability status, popularity, "
    "vote_count, and top_cast (up to three billed names). "
    "Status values: 'not in the library' (can request), "
''',
)
replace(
    prompts,
    '''    "auto-fetches all seasons (excluding specials) unless specific "
    "seasons are provided. Always confirm with the user before calling."
''',
    '''    "auto-fetches all seasons (excluding specials) unless specific "
    "seasons are provided. A different id with the same title and year "
    "already available, processing, or partially available is refused; "
    "pass override=true to request that other id anyway. "
    "Always confirm with the user before calling."
''',
)

server = ROOT / "mcp" / "server.py"
replace(
    server,
    "import logging\nimport sys\n",
    "import logging\nimport re\nimport sys\n",
)
replace(
    server,
    '''def _result_to_dict(r: SearchResult) -> dict:
''',
    '''_LEADING_ARTICLE = re.compile(r"^(?:the|a|an)\\s+")

# Same-title guard. Pending is intentionally absent: the exact-id pre-flight
# still treats pending as already_exists, but a sibling that is only waiting
# on approval does not block a different id.
_LIBRARY_SIBLING_STATUSES = frozenset({
    MediaStatus.AVAILABLE,
    MediaStatus.PROCESSING,
    MediaStatus.PARTIALLY_AVAILABLE,
})


def _normalize_title(title: str) -> str:
    """Casefold, collapse whitespace, and drop one leading article."""
    collapsed = re.sub(r"\\s+", " ", title).strip().casefold()
    return _LEADING_ARTICLE.sub("", collapsed)


async def _library_sibling(
    seerr: SeerrClient,
    media_type: str,
    title: str | None,
    year: int | None,
    tmdb_id: int,
) -> tuple[str, int] | None:
    """Return ``(title, tmdb_id)`` of a same-title same-year library copy.

    The requested id is skipped. This does not call Seerr's request API.
    """
    if not title or year is None:
        return None
    wanted = _normalize_title(title)
    if not wanted:
        return None
    try:
        results = await seerr.search(title, media_type)
    except SeerrConnectionError:
        raise
    except Exception as e:
        _log(f"Sibling library check failed: {e}")
        return None
    for result in results:
        if result.tmdb_id == tmdb_id or result.media_type != media_type:
            continue
        if result.year != year or result.status not in _LIBRARY_SIBLING_STATUSES:
            continue
        if _normalize_title(result.title) == wanted:
            return (result.title, result.tmdb_id)
    return None


def _result_to_dict(r: SearchResult) -> dict:
''',
)
replace(
    server,
    '''    if r.collection_id:
        d["collection_id"] = r.collection_id
        d["collection_name"] = r.collection_name
    return d
''',
    '''    if r.collection_id:
        d["collection_id"] = r.collection_id
        d["collection_name"] = r.collection_name
    if r.popularity is not None:
        d["popularity"] = r.popularity
    if r.vote_count is not None:
        d["vote_count"] = r.vote_count
    if r.top_cast:
        d["top_cast"] = list(r.top_cast[:3])
    return d
''',
)
replace(
    server,
    '''        # Pre-flight status check (dedup)
        title = f"{media_type}/{tmdb_id}"
        seasons: list[int] | None = None
        try:
            detail = await seerr.get_media_status(media_type, tmdb_id)
            if detail:
                title = seerr_title(detail)
                release = detail.get("releaseDate") or detail.get("firstAirDate") or ""
                year = release[:4] if len(release) >= 4 else ""
                if year:
                    title = f"{title} ({year})"
''',
    '''        # Pre-flight status check (dedup). Exact-id availability is unchanged
        # by override; override skips only the same-title sibling guard below.
        title = f"{media_type}/{tmdb_id}"
        seasons: list[int] | None = None
        sibling_title: str | None = None
        sibling_year: int | None = None
        try:
            detail = await seerr.get_media_status(media_type, tmdb_id)
            if detail:
                raw_title = seerr_title(detail)
                sibling_title = raw_title
                release = detail.get("releaseDate") or detail.get("firstAirDate") or ""
                year = release[:4] if len(release) >= 4 else ""
                sibling_year = int(year) if year.isdigit() else None
                title = raw_title
                if year:
                    title = f"{title} ({year})"
''',
)
replace(
    server,
    '''        # Make the request
        result = await seerr.request_media(media_type, tmdb_id, seasons=seasons)
''',
    '''        if args.get("override") is not True:
            sibling = await _library_sibling(
                seerr, media_type, sibling_title, sibling_year, tmdb_id,
            )
            if sibling:
                sibling_name, sibling_id = sibling
                return _format_result("seerr_request", {
                    "error": f"already in library: {sibling_name} (tmdb {sibling_id})",
                }, start_time)

        # Make the request
        result = await seerr.request_media(media_type, tmdb_id, seasons=seasons)
''',
)

server_text = server.read_text()
for marker in ("def _library_sibling", "already in library:", "def _normalize_title"):
    if marker not in server_text:
        raise RuntimeError(f"Sibling guard marker missing from {server}: {marker}")
if '"override"' not in schemas.read_text():
    raise RuntimeError("override missing from MCP_REQUEST_SCHEMA")
if "def _split_query_year" not in seerr.read_text():
    raise RuntimeError("year splitter missing from seerr.py")
if "extract_top_cast" not in seerr.read_text():
    raise RuntimeError("top cast extractor missing from seerr.py")
