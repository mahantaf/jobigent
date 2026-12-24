"""The prompts folder's names, listed once in a test process (issue 1599). A module's fixture:

    pytest_plugins = ("tests.settings_once",)
    pytestmark = pytest.mark.usefixtures("settings_once")

settings.prompts lists src/jobagent/prompts for every knob of every GET and PUT of the Settings page, some 5,000 times
in one test, and each listing goes to the network disk. Under the fixture settings.py's own `os.listdir` keeps that
folder's names under its times, so a file added, removed or renamed there is listed for real, as is any other folder;
no other module's `os` changes. A kept listing is still reported (`sys.audit`), so the test map gives a test the folder.
PYTEST_DONT_REWRITE: modules import it before pytest takes it as a plugin."""

import os
import sys

import pytest

from jobagent import llm, settings


class ListedOnce:
    """The os module as settings.py sees it: `folder`'s listing kept until the folder changes."""

    def __init__(self, folder):
        self.folder, self.stamp, self.names = str(folder), None, None

    def __getattr__(self, name):
        return getattr(os, name)

    def listdir(self, path="."):
        if str(path) != self.folder:
            return os.listdir(path)
        stat = os.stat(path)
        stamp = stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino
        if stamp != self.stamp:
            self.stamp, self.names = stamp, os.listdir(path)
        else:
            sys.audit("os.listdir", path)
        return list(self.names)


@pytest.fixture(scope="session")
def listed_once():
    return ListedOnce(llm.PROMPTS)


@pytest.fixture(scope="module")
def settings_once(listed_once):
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(settings, "os", listed_once)
        yield
