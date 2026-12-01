"""Inspect saved HTML with network access blocked in an isolated browser."""

from playwright.sync_api import sync_playwright


def inspect_html(path, browser_path):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=str(browser_path), headless=True)
        try:
            page = browser.new_page(viewport={"width": 900, "height": 600})
            blocked = []

            def route(request):
                if request.request.url.startswith(("http://", "https://")):
                    blocked.append(request.request.url.split(":", 1)[0])
                    request.abort()
                else:
                    request.continue_()

            page.route("**/*", route)
            page.goto(path.resolve().as_uri(), wait_until="load")
            result = page.evaluate("""() => ({
                marker: document.querySelector('#marker')?.textContent,
                body: document.querySelector('#body')?.textContent,
                color: getComputedStyle(document.querySelector('.panel')).color,
                image_width: document.querySelector('#picture')?.naturalWidth,
                image_embedded: document.querySelector('#picture')?.src.startsWith('data:'),
                external_stylesheets: document.querySelectorAll('link[rel=stylesheet]').length
            })""")
            result["blocked_http_requests"] = len(blocked)
            result["browser_version"] = browser.version
            return result
        finally:
            browser.close()
