from __future__ import annotations

import json
import os
import sys

from playwright.sync_api import sync_playwright


def main() -> int:
    if os.geteuid() == 0:
        print(json.dumps({
            "success": False,
            "error": "The browser must not run as root.",
        }))
        return 1

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True,
                chromium_sandbox=True,
                timeout=15_000,
            )

            try:
                context = browser.new_context(
                    accept_downloads=False,
                    service_workers="block",
                )

                try:
                    page = context.new_page()
                    page.set_default_timeout(5_000)

                    # Trusted diagnostic HTML—not generated project code.
                    page.set_content(
                        "<!doctype html>"
                        "<html><head><title>Browser check</title></head>"
                        "<body><h1>Browser ready</h1></body></html>"
                    )

                    if page.locator("h1").inner_text() != "Browser ready":
                        raise RuntimeError(
                            "The browser did not render the diagnostic page."
                        )

                    print(json.dumps({
                        "success": True,
                        "browser": "chromium",
                        "sandbox_requested": True,
                        "non_root": True,
                        "message": "Sandboxed browser launch check passed.",
                    }))

                finally:
                    context.close()

            finally:
                browser.close()

        return 0

    except Exception as error:
        print(json.dumps({
            "success": False,
            "error": str(error),
            "message": (
                "Browser launch check failed. "
                "Do not disable the sandbox to bypass this error."
            ),
        }))
        return 1


if __name__ == "__main__":
    sys.exit(main())