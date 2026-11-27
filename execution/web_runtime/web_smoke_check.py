from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from http.server import SimpleHTTPRequestHandler
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright


MAX_FILES = 200
MAX_FILE_BYTES = 5_000_000
MAX_TOTAL_BYTES = 20_000_000
ALLOWED_SUFFIXES = {
    ".html", ".htm", ".css", ".js", ".mjs", ".json",
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp",
    ".ico", ".woff", ".woff2", ".ttf",
}


def validate_project(root: Path) -> list[str]:
    root = root.resolve(strict=True)

    if not root.is_dir():
        raise ValueError("Project path must be a directory.")

    files: list[str] = []
    total_bytes = 0

    for path in root.rglob("*"):
        relative = path.relative_to(root)

        if any(part.startswith(".") for part in relative.parts):
            raise ValueError(
                f"Hidden files are not served: {relative.as_posix()}"
            )

        if path.is_symlink():
            raise ValueError(
                f"Symlinks are not served: {relative.as_posix()}"
            )

        if path.is_dir():
            continue

        if not path.is_file():
            raise ValueError(
                f"Unsupported filesystem entry: {relative.as_posix()}"
            )

        if path.suffix.lower() not in ALLOWED_SUFFIXES:
            raise ValueError(
                f"Unsupported static file: {relative.as_posix()}"
            )

        size = path.stat().st_size

        if size > MAX_FILE_BYTES:
            raise ValueError(
                f"Static file exceeds size limit: {relative.as_posix()}"
            )

        total_bytes += size
        files.append(relative.as_posix())

        if len(files) > MAX_FILES or total_bytes > MAX_TOTAL_BYTES:
            raise ValueError(
                "Static site exceeds configured file/size limits."
            )

    if "index.html" not in files:
        raise ValueError(
            "Static site requires a root index.html."
        )

    return files


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, _format: str, *_args) -> None:
        pass


def unused_loopback_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def check_site(
    root: Path,
    timeout_seconds: int = 20,
) -> dict:
    root = root.resolve(strict=True)
    files = validate_project(root)
    port = unused_loopback_port()
    origin = f"http://127.0.0.1:{port}"

    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "http.server",
            str(port),
            "--bind",
            "127.0.0.1",
            "--directory",
            str(root),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )

    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_local_requests: list[str] = []
    blocked_external_requests: list[str] = []
    http_errors: list[str] = []
    browser = None
    playwright = None

    try:
        deadline = time.monotonic() + 5

        while time.monotonic() < deadline:
            if server.poll() is not None:
                raise RuntimeError(
                    "Local static server exited unexpectedly."
                )

            try:
                with urllib.request.urlopen(
                    origin,
                    timeout=0.5,
                ) as response:
                    if response.status != 200:
                        raise RuntimeError(
                            f"Local server returned HTTP {response.status}."
                        )
                break

            except (
                urllib.error.URLError,
                TimeoutError,
                OSError,
            ):
                time.sleep(0.1)

        else:
            raise RuntimeError(
                "Local static server did not become ready."
            )

        playwright = sync_playwright().start()
        browser = playwright.chromium.launch(
            headless=True,
            chromium_sandbox=True,
            timeout=10_000,
        )

        context = browser.new_context(
            accept_downloads=False,
            service_workers="block",
        )
        page = context.new_page()
        page.set_default_timeout(5_000)

        page.on(
            "console",
            lambda message: console_errors.append(message.text)
            if message.type == "error"
            else None,
        )
        page.on(
            "pageerror",
            lambda error: page_errors.append(str(error)),
        )
        page.on(
            "requestfailed",
            lambda request: failed_local_requests.append(
                f"{request.method} {request.url}: "
                f"{request.failure or 'request failed'}"
            )
            if urlparse(request.url).netloc
            == f"127.0.0.1:{port}"
            else None,
        )
        page.on(
            "response",
            lambda response: http_errors.append(
                f"HTTP {response.status}: {response.url}"
            )
            if response.status >= 400
            else None,
        )

        def local_requests_only(route) -> None:
            requested = urlparse(route.request.url)

            if (
                requested.scheme == "http"
                and requested.hostname == "127.0.0.1"
                and requested.port == port
            ):
                route.continue_()
            else:
                blocked_external_requests.append(
                    route.request.url
                )
                route.abort("blockedbyclient")

        context.route("**/*", local_requests_only)

        response = page.goto(
            f"{origin}/",
            wait_until="load",
            timeout=timeout_seconds * 1000,
        )

        if response is None or response.status != 200:
            raise RuntimeError(
                "index.html did not return HTTP 200."
            )

        page.wait_for_timeout(250)

        if page.locator("body").count() != 1:
            raise RuntimeError(
                "Browser did not create a document body."
            )

        visible_content = (
            page.locator("body :visible").count() > 0
        )

        if not visible_content:
            raise RuntimeError(
                "The page loaded but has no visible body content."
            )

        success = not (
            console_errors
            or page_errors
            or failed_local_requests
            or http_errors
            or blocked_external_requests
        )

        return {
            "success": success,
            "verification_level": "static_browser_smoke",
            "entry_point": "index.html",
            "http_status": response.status,
            "page_title": page.title(),
            "checked_files": files,
            "checks": {
                "sandboxed_chromium_launched": True,
                "index_returned_200": True,
                "visible_body_content": True,
                "console_errors": console_errors,
                "page_errors": page_errors,
                "failed_local_requests": failed_local_requests,
                "http_errors": http_errors,
                "blocked_external_requests": (
                    blocked_external_requests
                ),
            },
            "message": (
                "Browser smoke check passed. This does not prove "
                "all requested interactions or features work."
                if success
                else
                "Browser smoke check found errors or blocked external "
                "dependencies; functional verification is incomplete."
            ),
        }

    finally:
        try:
            if browser is not None:
                browser.close()
        finally:
            try:
                if playwright is not None:
                    playwright.stop()
            finally:
                if server.poll() is None:
                    server.terminate()

                try:
                    server.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=2)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", default="/workspace")
    parser.add_argument("--timeout", type=int, default=20)
    args = parser.parse_args()

    try:
        result = check_site(
            Path(args.project),
            args.timeout,
        )
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["success"] else 1

    except Exception as error:
        print(json.dumps({
            "success": False,
            "verification_level": "static_browser_smoke",
            "error": str(error),
            "message": "Browser smoke verification did not complete.",
        }, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())