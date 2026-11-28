"""Mocked regressions for the library sibling guard and mid-query year search.

No live Seerr. Fixtures follow the Odyssey incident: TMDB 1368337 is the
2026 library copy, 1756234 is the one-vote namesake that must not be requested.
"""

from __future__ import annotations

import asyncio
import json

import httpx

from bluepopcorn.mcp.config import Config
from bluepopcorn.mcp.server import create_server
from bluepopcorn.schemas import MCP_REQUEST_SCHEMA
from bluepopcorn.seerr import SeerrClient
from mcp.types import CallToolRequest, CallToolRequestParams


CAST = [
    {"name": "Zendaya", "order": 3},
    {"name": "Matt Damon", "order": 0},
    {"name": "Charlize Theron", "order": 4},
    {"name": "Anne Hathaway", "order": 2},
    {"name": "Tom Holland", "order": 1},
]
TOP_CAST = ["Matt Damon", "Tom Holland", "Anne Hathaway"]

LIBRARY_ID = 1368337
OBSCURE_ID = 1756234
OTHER_ID = 1698863


def _hit(
    tmdb_id: int,
    title: str,
    year: int,
    *,
    popularity: float,
    vote_count: int,
    status: int,
    media_type: str = "movie",
) -> dict:
    date_key = "releaseDate" if media_type == "movie" else "firstAirDate"
    title_key = "title" if media_type == "movie" else "name"
    return {
        "id": tmdb_id,
        "mediaType": media_type,
        title_key: title,
        date_key: f"{year}-07-17",
        "overview": f"Overview of {title}",
        "popularity": popularity,
        "voteCount": vote_count,
        "voteAverage": 8.1 if vote_count >= 50 else 6.0,
        "posterPath": f"/p{tmdb_id}.jpg",
        "mediaInfo": {"status": status},
    }


ODYSSEY = [
    _hit(LIBRARY_ID, "The Odyssey", 2026, popularity=85.5, vote_count=1200, status=5),
    _hit(OBSCURE_ID, "The Odyssey", 2026, popularity=1.25, vote_count=1, status=0),
    _hit(OTHER_ID, "The Odyssey", 2026, popularity=3.4, vote_count=12, status=0),
]


class FakeSeerr:
    def __init__(self, search_results: dict[str, list[dict]], details: dict[tuple[str, int], dict]):
        self.search_results = search_results
        self.details = details
        self.calls: list[tuple[str, str, dict, dict | None]] = []
        self.queries: list[str] = []
        self.posts: list[dict] = []

    async def __call__(self, method: str, path: str, **kwargs):
        params = dict(kwargs.get("params") or {})
        body = kwargs.get("json")
        self.calls.append((method, path, params, body))
        if method == "GET" and path == "/api/v1/search":
            query = params.get("query", "")
            self.queries.append(query)
            results = self.search_results.get(query, [])
            return httpx.Response(200, json={
                "results": results,
                "totalPages": 1,
                "totalResults": len(results),
            })
        if method == "POST" and path == "/api/v1/request":
            self.posts.append(body or {})
            return httpx.Response(200, json={"id": 42})
        if method == "GET" and path.startswith("/api/v1/"):
            parts = path.strip("/").split("/")
            if len(parts) == 4 and parts[3].isdigit():
                payload = self.details.get((parts[2], int(parts[3])))
                if payload is None:
                    return httpx.Response(404, json={"message": "not found"})
                return httpx.Response(200, json=payload)
            return httpx.Response(200, json={})
        return httpx.Response(404, json={"message": "unhandled"})


def _detail(hit: dict, *, title: str | None = None, cast: list[dict] | None = None) -> dict:
    media_type = hit["mediaType"]
    data = {
        "id": hit["id"],
        "overview": hit.get("overview") or "",
        "credits": {"cast": list(CAST if cast is None else cast), "crew": []},
        "mediaInfo": hit.get("mediaInfo"),
        "voteAverage": hit.get("voteAverage"),
        "voteCount": hit.get("voteCount"),
        "popularity": hit.get("popularity"),
    }
    if media_type == "movie":
        data["title"] = title if title is not None else hit["title"]
        data["releaseDate"] = hit["releaseDate"]
    else:
        data["name"] = title if title is not None else hit["name"]
        data["firstAirDate"] = hit["firstAirDate"]
        data["seasons"] = [{"seasonNumber": 1, "episodeCount": 8}]
    return data


def _catalog(hits: list[dict], *, search: dict[str, list[dict]] | None = None, titles: dict[int, str] | None = None) -> FakeSeerr:
    details = {}
    for hit in hits:
        media_type = hit["mediaType"]
        override = (titles or {}).get(hit["id"])
        details[(media_type, hit["id"])] = _detail(hit, title=override)
    return FakeSeerr(search or {}, details)


def _client(fake: FakeSeerr) -> SeerrClient:
    seerr = SeerrClient(base_url="http://seerr.test", api_key="test")
    seerr._request = fake  # type: ignore[method-assign]
    return seerr


async def _tool(seerr: SeerrClient, name: str, args: dict) -> tuple[object, str]:
    config = Config(seerr_url="http://seerr.test", seerr_api_key="test")
    server = create_server(config, seerr)
    handler = server.request_handlers[CallToolRequest]
    result = await handler(
        CallToolRequest(
            method="tools/call",
            params=CallToolRequestParams(name=name, arguments=args),
        )
    )
    tool_result = result.root
    return tool_result, tool_result.content[0].text


def _run(coro):
    return asyncio.run(coro)


def test_request_schema_override_is_optional_boolean():
    override = MCP_REQUEST_SCHEMA["properties"]["override"]
    assert override["type"] == "boolean"
    assert "override" not in MCP_REQUEST_SCHEMA["required"]
    assert MCP_REQUEST_SCHEMA["additionalProperties"] is False


def test_odyssey_namesake_is_refused():
    hits = list(ODYSSEY)
    fake = _catalog(hits, search={"The Odyssey": hits})
    seerr = _client(fake)

    async def case():
        try:
            tool_result, text = await _tool(seerr, "seerr_request", {
                "tmdb_id": OBSCURE_ID,
                "media_type": "movie",
            })
            return tool_result, text
        finally:
            await seerr.close()

    tool_result, text = _run(case())
    assert text == "Error: already in library: The Odyssey (tmdb 1368337)"
    assert tool_result.isError is False
    assert fake.posts == []


def test_override_bypasses_sibling_guard_only():
    hits = list(ODYSSEY)
    fake = _catalog(hits, search={"The Odyssey": hits})
    seerr = _client(fake)

    async def case():
        try:
            tool_result, text = await _tool(seerr, "seerr_request", {
                "tmdb_id": OBSCURE_ID,
                "media_type": "movie",
                "override": True,
            })
            return tool_result, text
        finally:
            await seerr.close()

    tool_result, text = _run(case())
    assert tool_result.isError is False
    payload = json.loads(text)
    assert payload["requested"] is True
    assert payload["tmdb_id"] == OBSCURE_ID
    assert fake.posts == [{"mediaType": "movie", "mediaId": OBSCURE_ID}]


def test_exact_library_id_still_already_exists():
    _assert_exact_id_already_exists(override=None)


def test_exact_library_id_already_exists_even_with_override():
    _assert_exact_id_already_exists(override=True)


def _assert_exact_id_already_exists(override: bool | None) -> None:
    hits = list(ODYSSEY)
    fake = _catalog(hits, search={"The Odyssey": hits})
    seerr = _client(fake)
    args = {"tmdb_id": LIBRARY_ID, "media_type": "movie"}
    if override is not None:
        args["override"] = override

    async def case():
        try:
            _, text = await _tool(seerr, "seerr_request", args)
            return text
        finally:
            await seerr.close()

    payload = json.loads(_run(case()))
    assert payload == {
        "already_exists": True,
        "title": "The Odyssey (2026)",
        "status": "available in library",
        "tmdb_id": LIBRARY_ID,
        "media_type": "movie",
    }
    assert fake.posts == []
    assert fake.queries == []


def test_unrelated_title_still_requests():
    sinners = _hit(999001, "Sinners", 2025, popularity=40.0, vote_count=800, status=0)
    older = _hit(999002, "Sinners", 1999, popularity=10.0, vote_count=100, status=5)
    other = _hit(999003, "The Sinner", 2025, popularity=20.0, vote_count=200, status=5)
    hits = [sinners, older, other]
    fake = _catalog(hits, search={"Sinners": hits})
    seerr = _client(fake)

    async def case():
        try:
            _, text = await _tool(seerr, "seerr_request", {
                "tmdb_id": 999001,
                "media_type": "movie",
            })
            return text
        finally:
            await seerr.close()

    payload = json.loads(_run(case()))
    assert payload["requested"] is True
    assert payload["tmdb_id"] == 999001
    assert fake.posts == [{"mediaType": "movie", "mediaId": 999001}]
    assert fake.queries == ["Sinners"]


def test_normalized_article_and_whitespace_match_library_copy():
    library = _hit(LIBRARY_ID, "The Odyssey", 2026, popularity=85.5, vote_count=1200, status=5)
    requested = _hit(OBSCURE_ID, "The Odyssey", 2026, popularity=1.25, vote_count=1, status=0)
    hits = [library, requested]
    fake = _catalog(
        hits,
        search={"An Odyssey": hits},
        titles={OBSCURE_ID: "An   Odyssey"},
    )
    seerr = _client(fake)

    async def case():
        try:
            _, text = await _tool(seerr, "seerr_request", {
                "tmdb_id": OBSCURE_ID,
                "media_type": "movie",
            })
            return text
        finally:
            await seerr.close()

    text = _run(case())
    assert text == "Error: already in library: The Odyssey (tmdb 1368337)"
    assert fake.posts == []


def test_tv_namesake_is_refused():
    library = _hit(88001, "The Penguin", 2026, popularity=30.0, vote_count=400, status=4, media_type="tv")
    requested = _hit(88002, "The Penguin", 2026, popularity=1.0, vote_count=2, status=0, media_type="tv")
    movie = _hit(LIBRARY_ID, "The Penguin", 2026, popularity=90.0, vote_count=900, status=5)
    hits = [library, requested, movie]
    fake = _catalog(hits, search={"The Penguin": hits})
    seerr = _client(fake)

    async def case():
        try:
            _, text = await _tool(seerr, "seerr_request", {
                "tmdb_id": 88002,
                "media_type": "tv",
            })
            return text
        finally:
            await seerr.close()

    text = _run(case())
    assert text == "Error: already in library: The Penguin (tmdb 88001)"
    assert fake.posts == []


def test_pending_sibling_does_not_block_request():
    library = _hit(LIBRARY_ID, "The Odyssey", 2026, popularity=85.5, vote_count=1200, status=2)
    requested = _hit(OBSCURE_ID, "The Odyssey", 2026, popularity=1.25, vote_count=1, status=0)
    hits = [library, requested]
    fake = _catalog(hits, search={"The Odyssey": hits})
    seerr = _client(fake)

    async def case():
        try:
            _, text = await _tool(seerr, "seerr_request", {
                "tmdb_id": OBSCURE_ID,
                "media_type": "movie",
            })
            return text
        finally:
            await seerr.close()

    payload = json.loads(_run(case()))
    assert payload["requested"] is True
    assert fake.posts == [{"mediaType": "movie", "mediaId": OBSCURE_ID}]


def test_processing_sibling_is_refused():
    library = _hit(LIBRARY_ID, "The Odyssey", 2026, popularity=85.5, vote_count=1200, status=3)
    requested = _hit(OBSCURE_ID, "The Odyssey", 2026, popularity=1.25, vote_count=1, status=0)
    hits = [library, requested]
    fake = _catalog(hits, search={"The Odyssey": hits})
    seerr = _client(fake)

    async def case():
        try:
            _, text = await _tool(seerr, "seerr_request", {
                "tmdb_id": OBSCURE_ID,
                "media_type": "movie",
            })
            return text
        finally:
            await seerr.close()

    text = _run(case())
    assert text == "Error: already in library: The Odyssey (tmdb 1368337)"
    assert fake.posts == []


def test_matt_damon_query_returns_title_year_hits():
    _assert_odyssey_search("The Odyssey 2026 Matt Damon")


def test_parenthetical_year_with_extra_tokens_returns_title_year_hits():
    _assert_odyssey_search("The Odyssey (2026) Matt Damon")


def _assert_odyssey_search(query: str) -> None:
    hits = list(ODYSSEY)
    fake = _catalog(hits, search={
        "The Odyssey Matt Damon": [],
        "The Odyssey": hits,
        query: [],
    })
    seerr = _client(fake)

    async def case():
        try:
            _, text = await _tool(seerr, "seerr_search", {"query": query})
            return text
        finally:
            await seerr.close()

    payload = json.loads(_run(case()))
    assert fake.queries == ["The Odyssey Matt Damon", "The Odyssey"]
    assert payload["count"] == 3
    by_id = {item["tmdb_id"]: item for item in payload["results"]}
    assert set(by_id) == {LIBRARY_ID, OBSCURE_ID, OTHER_ID}
    expected = {
        LIBRARY_ID: (85.5, 1200),
        OTHER_ID: (3.4, 12),
        OBSCURE_ID: (1.25, 1),
    }
    for tmdb_id, (popularity, vote_count) in expected.items():
        item = by_id[tmdb_id]
        assert item["title"] == "The Odyssey"
        assert item["year"] == 2026
        assert item["media_type"] == "movie"
        assert item["popularity"] == popularity
        assert item["vote_count"] == vote_count
        assert item["top_cast"] == TOP_CAST
        assert "Zendaya" not in item["top_cast"]
        assert "Charlize Theron" not in item["top_cast"]


def test_leading_year_title_is_not_stripped():
    film = _hit(62, "2001: A Space Odyssey", 1968, popularity=100.0, vote_count=8000, status=5)
    decoy = _hit(999, "Random 2001", 2001, popularity=1.0, vote_count=10, status=0)
    fake = _catalog([], search={"2001: A Space Odyssey": [film, decoy]})
    seerr = _client(fake)

    async def case():
        try:
            return await seerr.search("2001: A Space Odyssey")
        finally:
            await seerr.close()

    results = _run(case())
    assert fake.queries == ["2001: A Space Odyssey"]
    assert [item.tmdb_id for item in results] == [62, 999]
    assert results[0].year == 1968


def test_year_only_query_is_not_used_as_a_filter():
    film = _hit(530915, "1917", 2019, popularity=70.0, vote_count=5000, status=0)
    decoy = _hit(111, "Some 1917 Picture", 1917, popularity=2.0, vote_count=20, status=0)
    fake = _catalog([], search={"1917": [film, decoy]})
    seerr = _client(fake)

    async def case():
        try:
            return await seerr.search("1917")
        finally:
            await seerr.close()

    results = _run(case())
    assert fake.queries == ["1917"]
    assert 530915 in [item.tmdb_id for item in results]


def test_trailing_year_inside_title_retries_full_query():
    original = _hit(78, "Blade Runner", 1982, popularity=50.0, vote_count=5000, status=5)
    sequel = _hit(335984, "Blade Runner 2049", 2017, popularity=80.0, vote_count=9000, status=0)
    fake = _catalog([], search={
        "Blade Runner": [original],
        "Blade Runner 2049": [sequel],
    })
    seerr = _client(fake)

    async def case():
        try:
            return await seerr.search("Blade Runner 2049")
        finally:
            await seerr.close()

    results = _run(case())
    assert fake.queries == ["Blade Runner", "Blade Runner 2049"]
    assert len(results) == 1
    assert results[0].tmdb_id == 335984
    assert results[0].year == 2017
    assert results[0].title == "Blade Runner 2049"
