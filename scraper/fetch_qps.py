import argparse
import asyncio
import base64
import os
from pathlib import Path
from typing import Protocol
import httpx
from dotenv import load_dotenv
from playwright.async_api import Page, async_playwright

load_dotenv()

BASE_URL = "https://api.ktu.edu.in/ktu-web-portal-api/anon"
DEFAULT_SCHEME_ID = int(os.getenv("KTU_SCHEME_ID", "70"))
PDF_DIR = Path(__file__).parent / "downloads"
PAGE_SIZE = 50  # default response pageable.size was 10 — request bigger pages explicitly
CACHE_FILE = Path(__file__).parent.parent / ".token_cache"


def make_headers(token: str) -> dict:
    return {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/json",
        "X-Token": token,
        "Origin": "https://ktu.edu.in",
        "Referer": "https://ktu.edu.in/",
    }


def load_cached_token() -> str | None:
    if CACHE_FILE.exists():
        try:
            token = CACHE_FILE.read_text().strip()
            if token:
                return token
        except OSError:
            pass
    return None


def save_cached_token(token: str) -> None:
    try:
        CACHE_FILE.write_text(token.strip())
    except OSError as e:
        print(f"[warn] Failed to cache token to {CACHE_FILE}: {e}")


def clear_cached_token() -> None:
    try:
        if CACHE_FILE.exists():
            CACHE_FILE.unlink()
    except OSError:
        pass


async def validate_token(client: httpx.AsyncClient, token: str, scheme_id: int = DEFAULT_SCHEME_ID) -> bool:
    """Validate token against the additionalRegulations endpoint."""
    try:
        resp = await client.post(
            f"{BASE_URL}/additionalRegulations",
            headers=make_headers(token),
            json={"schemeId": str(scheme_id), "number": 0, "size": 1},
        )
        return resp.status_code == 200
    except httpx.RequestError:
        return False


def print_manual_token_help() -> None:
    print(
        "\n"
        "========================================================================\n"
        "Could not automatically acquire a valid KTU authentication token.\n"
        "KTU portal enforces Cloudflare Turnstile verification.\n\n"
        "To supply your token manually:\n"
        "  1. Open https://ktu.edu.in in your browser and press F12 (DevTools).\n"
        "  2. Go to the Network tab and navigate to Academics -> Scheme.\n"
        "  3. Filter by 'additionalRegulations' (or any request to 'api.ktu.edu.in').\n"
        "  4. Copy the value of the 'x-token' request header.\n"
        "  5. Run with:\n"
        "       uv run scraper/fetch_qps.py --token <YOUR_TOKEN>\n"
        "     or save to .env:\n"
        "       KTU_X_TOKEN=<YOUR_TOKEN>\n"
        "========================================================================"
    )


async def get_token_via_browser(page: Page, timeout_ms: int = 120000) -> str:
    """Acquire token by listening for api.ktu.edu.in requests on an active page."""
    token_future: asyncio.Future[str] = asyncio.get_event_loop().create_future()

    def on_request(req):
        if "api.ktu.edu.in" in req.url:
            xtoken = req.headers.get("x-token")
            if xtoken and not token_future.done():
                token_future.set_result(xtoken)

    page.on("request", on_request)

    print("Navigating to https://ktu.edu.in/academics/scheme...")
    print("[prompt] Browser window open. If a Cloudflare Turnstile prompt appears, please complete it in the browser window.")
    await page.goto("https://ktu.edu.in/academics/scheme", timeout=timeout_ms, wait_until="domcontentloaded")

    try:
        await page.wait_for_selector("h3.clr-maroon", timeout=15000)
        scheme_row = page.locator(".border-bottom-dotted.row", has=page.locator("h3", has_text="B.TECH FULL TIME 2024 SCHEME"))
        docs_btn = scheme_row.locator("a", has_text="Documents")
        if await docs_btn.count() > 0:
            await docs_btn.click()
    except Exception:
        pass

    token = await asyncio.wait_for(token_future, timeout=timeout_ms / 1000)
    save_cached_token(token)
    return token


class TokenProvider:
    """Provides valid tokens for KTU API requests.
    Supports token invalidation and refresh for single-use or expired tokens."""

    def __init__(
        self,
        token: str | None = None,
        page: Page | None = None,
        scheme_id: int = DEFAULT_SCHEME_ID,
        allow_browser_refresh: bool = True,
    ):
        self._token: str | None = token
        self._page: Page | None = page
        self._scheme_id = scheme_id
        self._allow_browser_refresh = allow_browser_refresh

    def invalidate(self) -> None:
        """Mark current token as consumed or invalid."""
        if self._token:
            print("[info] Token marked as consumed/invalidated.")
        self._token = None
        clear_cached_token()

    async def get_token(self, client: httpx.AsyncClient) -> str:
        """Get a valid token, refreshing if necessary."""
        if self._token:
            return self._token

        # Check cache
        cached = load_cached_token()
        if cached and await validate_token(client, cached, self._scheme_id):
            self._token = cached
            return cached

        # Try page-driven refresh if page is available
        if self._page and self._allow_browser_refresh:
            print("[info] Requesting fresh token via browser session...")
            try:
                fresh = await get_token_via_browser(self._page)
                self._token = fresh
                return fresh
            except Exception as e:
                print(f"[warn] Browser token refresh failed: {e}")

        # Check environment variable
        env_token = os.getenv("KTU_X_TOKEN")
        if env_token and await validate_token(client, env_token, self._scheme_id):
            self._token = env_token
            return env_token

        print_manual_token_help()
        raise SystemExit("No valid KTU token available. If KTU requires a new token per paper, please provide a fresh token.")


async def resolve_initial_token(client: httpx.AsyncClient, token_arg: str | None, scheme_id: int) -> str | None:
    """Resolve an initial candidate token from CLI, env, or cache."""
    if token_arg:
        print("Using token provided via command-line argument...")
        if await validate_token(client, token_arg, scheme_id):
            save_cached_token(token_arg)
            return token_arg
        print("[warn] Provided CLI token failed API validation.")

    env_token = os.getenv("KTU_X_TOKEN")
    if env_token:
        print("Checking token from KTU_X_TOKEN environment variable...")
        if await validate_token(client, env_token, scheme_id):
            save_cached_token(env_token)
            return env_token
        print("[warn] KTU_X_TOKEN from environment failed API validation (token may be expired).")

    cached_token = load_cached_token()
    if cached_token:
        print("Checking cached token from .token_cache...")
        if await validate_token(client, cached_token, scheme_id):
            print("Cached token is valid!")
            return cached_token
        print("[warn] Cached token is expired.")

    return None


async def fetch_nodes(
    client: httpx.AsyncClient,
    token_provider: TokenProvider,
    parent_id: int | None,
    scheme_id: int = DEFAULT_SCHEME_ID,
) -> list[dict]:
    """Fetch all children of parent_id in the additionalRegulations tree."""
    nodes = []
    page_num = 0
    while True:
        token = await token_provider.get_token(client)
        body = {"schemeId": str(scheme_id), "number": page_num, "size": PAGE_SIZE}
        if parent_id is not None:
            body["parentId"] = parent_id

        resp = await client.post(
            f"{BASE_URL}/additionalRegulations",
            headers=make_headers(token),
            json=body,
        )

        # Handle 401 in case token is single-use
        if resp.status_code == 401:
            token_provider.invalidate()
            token = await token_provider.get_token(client)
            resp = await client.post(
                f"{BASE_URL}/additionalRegulations",
                headers=make_headers(token),
                json=body,
            )

        resp.raise_for_status()
        data = resp.json()
        batch = data.get("content", [])
        nodes.extend(batch)

        if data.get("last", True) or not batch:
            break
        page_num += 1

    return nodes


async def find_child_by_name(
    client: httpx.AsyncClient,
    token_provider: TokenProvider,
    parent_id: int | None,
    name: str,
    scheme_id: int = DEFAULT_SCHEME_ID,
) -> dict | None:
    nodes = await fetch_nodes(client, token_provider, parent_id, scheme_id)
    for n in nodes:
        if n["name"].strip().lower() == name.strip().lower():
            return n
    return None


async def download_pdf(
    client: httpx.AsyncClient,
    token_provider: TokenProvider,
    encrypt_id: str,
    out_path: Path,
) -> None:
    if out_path.exists():
        print(f"    [skip] {out_path.name}")
        return

    token = await token_provider.get_token(client)
    resp = await client.post(
        f"{BASE_URL}/getAttachment",
        headers=make_headers(token),
        json={"encryptId": encrypt_id},
    )

    # Handle 401 if tokens are single-use per download
    if resp.status_code == 401:
        print(f"    [retry] Token consumed or expired for {out_path.name}, refreshing...")
        token_provider.invalidate()
        token = await token_provider.get_token(client)
        resp = await client.post(
            f"{BASE_URL}/getAttachment",
            headers=make_headers(token),
            json={"encryptId": encrypt_id},
        )

    resp.raise_for_status()

    base64_string = resp.text.strip('"')
    base64_string = base64_string.split("&&")[0]
    base64_string += "=" * (-len(base64_string) % 4)
    pdf_bytes = base64.b64decode(base64_string)

    if not pdf_bytes.startswith(b"%PDF"):
        raise ValueError(f"Invalid PDF response for encryptId: {encrypt_id}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(pdf_bytes)
    print(f"    [saved] {out_path}")


async def scrape_all_qps(
    token_provider: TokenProvider,
    scheme_id: int = DEFAULT_SCHEME_ID,
    out_dir: Path = PDF_DIR,
) -> None:
    async with httpx.AsyncClient(timeout=60, http1=True, http2=False) as client:
        # Model Question Papers is a top-level node under the scheme
        mqp_node = await find_child_by_name(client, token_provider, None, "Model Question Papers", scheme_id)
        if mqp_node is None:
            raise RuntimeError(f"Could not find 'Model Question Papers' node under scheme {scheme_id}")

        semesters = await fetch_nodes(client, token_provider, mqp_node["id"], scheme_id)
        print(f"Found {len(semesters)} semesters")

        for sem in semesters:
            sem_name = sem["name"]
            print(f"\n[{sem['id']}] {sem_name}")

            branches = await fetch_nodes(client, token_provider, sem["id"], scheme_id)
            print(f"  {len(branches)} branches")

            for branch in branches:
                encrypt_id = branch.get("attachmentEncryptedId")
                if not encrypt_id:
                    # not a leaf — skip safely
                    continue
                branch_name = branch["name"]
                out_path = out_dir / sem_name / f"{branch_name}.pdf"
                await download_pdf(client, token_provider, encrypt_id, out_path)

    print("\nFinished scraping all model question papers :]")


async def main() -> None:
    has_display = bool(os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"))
    default_headless = not has_display

    parser = argparse.ArgumentParser(description="Scrape KTU Model Question Papers")
    parser.add_argument("--token", help="KTU portal x-token (skips browser)")
    parser.add_argument("--scheme-id", type=int, default=DEFAULT_SCHEME_ID, help=f"Scheme ID (default: {DEFAULT_SCHEME_ID})")
    parser.add_argument("--downloads-dir", type=Path, default=PDF_DIR, help="Destination directory for downloads")
    parser.add_argument("--headless", action="store_true", default=default_headless, help="Run browser in headless mode")
    parser.add_argument("--headed", action="store_false", dest="headless", help="Run browser in headed/visible mode")
    args = parser.parse_args()

    async with httpx.AsyncClient(timeout=20, http1=True, http2=False) as client:
        init_token = await resolve_initial_token(client, args.token, args.scheme_id)

    if init_token:
        token_provider = TokenProvider(token=init_token, scheme_id=args.scheme_id)
        await scrape_all_qps(token_provider, args.scheme_id, args.downloads_dir)
    else:
        print("Launching browser session for token management...")
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=args.headless,
                args=["--no-sandbox", "--disable-setuid-sandbox"],
            )
            context = await browser.new_context(ignore_https_errors=True)
            page = await context.new_page()
            try:
                token_provider = TokenProvider(page=page, scheme_id=args.scheme_id)
                await scrape_all_qps(token_provider, args.scheme_id, args.downloads_dir)
            finally:
                await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
