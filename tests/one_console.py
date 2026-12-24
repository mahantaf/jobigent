"""One browser page for a file's console tests, opened anew for each (issue 1600). A fresh context parses the console's
half megabyte from nothing, 0.4 to 0.6 s with its first paint; the same page sent to about:blank and given the console
again takes 0.2. A test's opener:

    context, page = opened(chromium, OFFLINE, viewport={"width": 1440, "height": 900})
    ...
    context.close()

`opened` hands out a page no other test holds, kept for the context's own options (its viewport, its touch, its time
zone), so two tests at different widths never share one. What a test can leave on it is put back before the next: the
document and every script variable, timer and mock of it go with the navigation, and the viewport, the mouse and the
routes are set again. A test that adds a listener, an init script or a clock opens a context of its own instead.
The browser is the file's own fixture, whose end closes every page kept here."""

import weakref

IDLE = weakref.WeakKeyDictionary()                   # each browser's pages out of use, by the options they opened with


class Lent:
    """What a test closes in the context's place: its page goes back to the idle ones."""

    def __init__(self, page, idle):
        self.page, self.idle = page, idle

    def close(self):
        if self.page is not None and not self.page.is_closed():
            self.idle.append(self.page)
        self.page = None                             # closed twice, lent once


def opened(browser, html, **options):
    """(what to close, a page showing `html` with every request refused), the console drawn."""
    idle = IDLE.setdefault(browser, {}).setdefault(repr(sorted(options.items())), [])
    idle[:] = [page for page in idle if not page.is_closed()]     # a file that closes its browser's contexts closed these too
    if idle:
        page = idle.pop()
        page.goto("about:blank")
        page.unroute_all()
        if page.viewport_size != options.get("viewport", page.viewport_size):
            page.set_viewport_size(options["viewport"])
        page.mouse.move(0, 0)
    else:
        page = browser.new_context(**options).new_page()
    page.route("**/*", lambda route: route.abort())
    page.set_content(html)
    page.wait_for_selector("#view section")
    return Lent(page, idle), page


def drawn(page):
    """Two frames drawn and the tasks they queued run: what a click, a resize or a scroll changed is on the page. The
    sample's replies are promises already kept, so nothing waits on a clock."""
    page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(done))))")
