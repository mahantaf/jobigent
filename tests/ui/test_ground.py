"""
Proof's ground, read from its sources with no build (docs/architecture.md §6, Proof, the new interface; issue 330):
nothing in ui/ names the live or the dev API's port, the dev server has no proxy, the name is in one place and is the
page's title, and the lock agrees with package.json. In the default run.
"""

import json
import re

from tests.ui.conftest import UI

BUILT = ("node_modules",)                                # what npm installs; the builds are every dist* folder
TOOLS = ("scripts",)     # the build session's Python (issue 405): serve_copy.py names 8000 and 8001 to refuse them
BINARY = (".woff2", ".png")   # the fonts under ui/src/fonts/ (issue 460) and the icons under ui/public/icons/ (issue 486)


def ui_sources():
    """Every file under ui/ but the built and installed folders and the build's tools, which are never walked (issue 406:
    node_modules grew), and no __pycache__."""
    tops = [t for t in UI.iterdir() if t.name not in BUILT + TOOLS and not t.name.startswith("dist")]
    yield from sorted(p for t in tops for p in ([t] if t.is_file() else t.rglob("*"))
                      if p.is_file() and "__pycache__" not in p.relative_to(UI).parts)


def without_comments(text: str) -> str:
    return re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", text, flags=re.S))


def test_nothing_in_ui_names_the_api_ports():
    named = [p.relative_to(UI).as_posix() for p in ui_sources() if p.suffix not in BINARY
             and re.search(r"(?<![\w+/=])800[01](?![\w+/=])", p.read_text(encoding="utf-8"))]
    assert not named, f"files under ui/ naming port 8000 or 8001: {named}"


def test_the_sources_are_read_at_all():
    names = {p.relative_to(UI).as_posix() for p in ui_sources()}
    assert {"vite.config.ts", "index.html", "package.json", "package-lock.json", "src/main.tsx"} <= names


def test_vite_config_sets_no_proxy():
    config = (UI / "vite.config.ts").read_text(encoding="utf-8")
    assert "proxy" not in without_comments(config).lower()
    assert re.search(r"""base:\s*["']\./["']""", config)
    assert re.search(r"""target:\s*\[\s*["']safari16\.4["'],\s*["']chrome111["']\s*\]""", config)


def test_the_brand_is_the_pages_title():
    (name,) = re.findall(r"""export const NAME = ["']([^"']+)["'];""", (UI / "src" / "brand.ts").read_text(encoding="utf-8"))
    (title,) = re.findall(r"<title>([^<]*)</title>", (UI / "index.html").read_text(encoding="utf-8"))
    assert name == title == "Proof"
    main = (UI / "src" / "main.tsx").read_text(encoding="utf-8")
    assert "document.title = NAME" in main and '"Proof"' not in main


def test_index_html_holds_the_language_and_the_viewport():
    html = (UI / "index.html").read_text(encoding="utf-8")
    assert '<html lang="en">' in html
    (viewport,) = re.findall(r'<meta name="viewport" content="([^"]*)"', html)
    assert "viewport-fit=cover" in viewport


def test_the_lock_exists_and_agrees_with_package_json():
    package = json.loads((UI / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((UI / "package-lock.json").read_text(encoding="utf-8"))
    root = lock["packages"][""]
    for group in ("dependencies", "devDependencies"):
        assert root.get(group, {}) == package.get(group, {}), f"package-lock.json's {group} differ from package.json's"
        for name, version in package.get(group, {}).items():
            assert lock["packages"][f"node_modules/{name}"]["version"] == version, f"{name} is locked at another version"
    assert lock["name"] == package["name"] and lock["lockfileVersion"] >= 3


def test_package_json_is_the_issues_shape():
    package = json.loads((UI / "package.json").read_text(encoding="utf-8"))
    assert package["private"] is True and package["type"] == "module" and package["engines"] == {"node": ">=26"}
    assert package["scripts"] == {"build": "tsc --noEmit && vite build", "dev": "vite", "test": "vitest run"}   # issue 406
    assert set(package["dependencies"]) == {"react", "react-dom", "react-router", "@tanstack/react-query",  # issue 460
                                            "@radix-ui/react-tabs", "@radix-ui/react-switch",               # issue 462
                                            "pdfjs-dist"}                                                   # issue 468
    assert set(package["devDependencies"]) == {"vite", "@vitejs/plugin-react", "typescript", "@types/react",
                                               "@types/react-dom", "openapi-typescript", "vitest", "jsdom",   # issue 406
                                               "axe-core",                                                    # issue 460
                                               "@testing-library/react", "@testing-library/dom",              # issue 462
                                               "@testing-library/user-event", "@testing-library/jest-dom"}


def test_npm_runs_no_install_scripts():
    settings = dict(line.split("=", 1) for line in (UI / ".npmrc").read_text(encoding="utf-8").split())
    assert settings == {"ignore-scripts": "true", "save-exact": "true", "fund": "false", "audit": "false",
                        "update-notifier": "false"}


def test_the_typescript_is_strict():
    assert json.loads((UI / "tsconfig.json").read_text(encoding="utf-8"))["compilerOptions"]["strict"] is True
