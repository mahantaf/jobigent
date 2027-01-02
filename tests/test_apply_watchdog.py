"""
The submit wait's deadline watchdog against the wait's own clock (docs/architecture.md §2.7; issue 1439). The watchdog
is a threading.Timer, which wakes on its own clock, and the wait reads time.monotonic(); where the two disagree, as a
timed lock wait on the wall clock can on macOS, the kill lands a moment before time.monotonic() reaches the deadline.
The wait then has to call it the deadline, never a window the user closed. No browser, no thread and no real clock: the
page calls the watchdog itself, at the instant the kill would land.
"""

import time

import pytest

from jobagent.agents import apply


class Gone:
    """The browser once the driver is killed: disconnected."""

    def is_connected(self):
        return False


class KilledMidCall:
    """A page whose next call is where the watchdog's kill lands, `before` the monotonic deadline: the kill runs, then
    the call fails, as a real call fails once its driver is gone."""

    url = "https://job-boards.greenhouse.io/acme/jobs/1"

    def __init__(self, fire):
        self.fire, self.killed = fire, False

    def is_closed(self):
        return self.killed                            # a page whose driver is gone reads closed only on the next pass

    def locator(self, selector):
        page = self

        class Call:
            def count(self):
                page.killed = True
                page.fire()                           # the watchdog's kill, from its own clock
                raise RuntimeError("Connection closed while reading from the driver")
        return Call()


def test_a_kill_that_lands_before_the_monotonic_deadline_still_ends_the_wait_timed_out():
    form = apply.Form(Gone(), None)
    form.driver_pid = None                            # nothing to signal: kill_browser runs whole, its os.kill skipped
    form.page = KilledMidCall(lambda: apply.kill_browser(form))
    deadline = time.monotonic() + 3600                # the wait's own clock says the deadline is an hour away
    assert apply.watch(form, deadline) == "timed_out"


@pytest.mark.parametrize("lands", ["between passes", "as a pass starts"])
def test_a_kill_with_no_call_running_ends_the_wait_timed_out(lands):
    """The kill lands while no call is out, so nothing raises and the next look at the page reads closed (issue 2008)."""
    form = apply.Form(Gone(), None)
    form.driver_pid = None

    class Page:
        url = KilledMidCall.url
        dead = False

        def is_closed(self):
            if lands == "as a pass starts":
                self.kill()
            return self.dead

        def locator(self, selector):
            return self

        def count(self):
            return 1

        def wait_for_timeout(self, ms):
            self.kill()

        def kill(self):
            self.dead = True
            apply.kill_browser(form)
    form.page = Page()
    assert apply.watch(form, time.monotonic() + 3600) == "timed_out"


def test_a_browser_gone_with_no_watchdog_kill_is_still_a_closed_window():
    form = apply.Form(Gone(), None)
    form.page = KilledMidCall(lambda: None)           # the driver ends with no watchdog: the user's window, closed
    assert apply.watch(form, time.monotonic() + 3600) == "closed"
