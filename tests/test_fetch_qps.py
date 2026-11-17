import base64
from pathlib import Path
import httpx
import pytest

import scraper.fetch_qps as fq
from scraper.fetch_qps import TokenProvider


def test_make_headers():
    headers = fq.make_headers("sample-token-123")
    assert headers["X-Token"] == "sample-token-123"
    assert headers["Origin"] == "https://ktu.edu.in"
    assert headers["Referer"] == "https://ktu.edu.in/"
    assert "User-Agent" in headers


def test_token_cache(tmp_path: Path, monkeypatch):
    test_cache = tmp_path / ".test_token_cache"
    monkeypatch.setattr(fq, "CACHE_FILE", test_cache)

    assert fq.load_cached_token() is None

    fq.save_cached_token("secret-token-xyz")
    assert fq.load_cached_token() == "secret-token-xyz"

    fq.clear_cached_token()
    assert fq.load_cached_token() is None


@pytest.mark.asyncio
async def test_validate_token_success():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-token"] == "valid-token"
        return httpx.Response(200, json={"content": []})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        is_valid = await fq.validate_token(client, "valid-token")
        assert is_valid is True


@pytest.mark.asyncio
async def test_validate_token_failure():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="Unauthorized")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        is_valid = await fq.validate_token(client, "invalid-token")
        assert is_valid is False


@pytest.mark.asyncio
async def test_fetch_nodes_pagination():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json
        body = json.loads(request.content)
        page_num = body.get("number", 0)
        calls.append(page_num)

        if page_num == 0:
            return httpx.Response(
                200,
                json={
                    "content": [{"id": 1, "name": "Semester 1"}, {"id": 2, "name": "Semester 2"}],
                    "last": False,
                },
            )
        else:
            return httpx.Response(
                200,
                json={
                    "content": [{"id": 3, "name": "Semester 3"}],
                    "last": True,
                },
            )

    transport = httpx.MockTransport(handler)
    provider = TokenProvider(token="dummy-token")
    async with httpx.AsyncClient(transport=transport) as client:
        nodes = await fq.fetch_nodes(client, provider, parent_id=None, scheme_id=70)
        assert len(nodes) == 3
        assert [n["name"] for n in nodes] == ["Semester 1", "Semester 2", "Semester 3"]
        assert calls == [0, 1]


@pytest.mark.asyncio
async def test_find_child_by_name():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "content": [
                    {"id": 10, "name": "Regulations"},
                    {"id": 20, "name": "Model Question Papers"},
                ],
                "last": True,
            },
        )

    transport = httpx.MockTransport(handler)
    provider = TokenProvider(token="dummy-token")
    async with httpx.AsyncClient(transport=transport) as client:
        node = await fq.find_child_by_name(client, provider, None, "model question papers")
        assert node is not None
        assert node["id"] == 20

        missing = await fq.find_child_by_name(client, provider, None, "non-existent")
        assert missing is None


@pytest.mark.asyncio
async def test_download_pdf_success(tmp_path: Path):
    fake_pdf = b"%PDF-1.4 sample content"
    b64_str = base64.b64encode(fake_pdf).decode("ascii") + "&&metadata"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=f'"{b64_str}"')

    transport = httpx.MockTransport(handler)
    out_file = tmp_path / "downloads" / "sem1" / "test.pdf"
    provider = TokenProvider(token="dummy-token")

    async with httpx.AsyncClient(transport=transport) as client:
        await fq.download_pdf(client, provider, "enc123", out_file)
        assert out_file.exists()
        assert out_file.read_bytes() == fake_pdf


@pytest.mark.asyncio
async def test_download_pdf_single_use_token_refresh(tmp_path: Path, monkeypatch):
    """Verifies that download_pdf detects 401 (consumed single-use token),
    invalidates, fetches a fresh token, and successfully retries."""
    fake_pdf = b"%PDF-1.4 refreshed content"
    b64_str = base64.b64encode(fake_pdf).decode("ascii") + "&&metadata"

    token_attempts = []

    def handler(request: httpx.Request) -> httpx.Response:
        token = request.headers.get("x-token")
        token_attempts.append(token)
        if token == "token-1":
            # Token 1 was already consumed / single-use, return 401
            return httpx.Response(401, text="Unauthorized")
        elif token == "token-2":
            # Fresh token accepted
            return httpx.Response(200, text=f'"{b64_str}"')
        return httpx.Response(500, text="Unexpected token")

    transport = httpx.MockTransport(handler)
    out_file = tmp_path / "downloads" / "sem1" / "single_use_test.pdf"

    # Mock dynamic refresh in TokenProvider
    provider = TokenProvider(token="token-1", allow_browser_refresh=False)
    
    # Simulate fresh token on next get_token
    original_get_token = provider.get_token
    async def mock_get_token(client):
        if not provider._token:
            provider._token = "token-2"
        return provider._token
    provider.get_token = mock_get_token

    async with httpx.AsyncClient(transport=transport) as client:
        await fq.download_pdf(client, provider, "enc_multi", out_file)
        assert out_file.exists()
        assert out_file.read_bytes() == fake_pdf
        assert token_attempts == ["token-1", "token-2"]


@pytest.mark.asyncio
async def test_download_pdf_invalid_pdf_raises(tmp_path: Path):
    bad_content = b"Not a PDF file"
    b64_str = base64.b64encode(bad_content).decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=f'"{b64_str}"')

    transport = httpx.MockTransport(handler)
    out_file = tmp_path / "downloads" / "bad.pdf"
    provider = TokenProvider(token="dummy-token")

    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ValueError, match="Invalid PDF response"):
            await fq.download_pdf(client, provider, "enc-bad", out_file)
