"""The browser code: only HTML, CSS and plain JavaScript, no outside files, and every link inside it leads somewhere."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "frontend"
PAGES = sorted(SITE.glob("*.html"))
SCRIPTS = sorted((SITE / "js").rglob("*.js"))
STYLES = sorted((SITE / "css").rglob("*.css"))
SKIP = {".venv", "storage", ".git"}


def project_files() -> list[Path]:
    return [path for path in ROOT.rglob("*") if path.is_file() and not SKIP & set(path.relative_to(ROOT).parts)]


def test_no_framework_build_tool_or_container():
    names = {path.name.lower() for path in project_files()}
    assert not names & {"package.json", "package-lock.json", "yarn.lock", "tsconfig.json", "dockerfile", "docker-compose.yml",
                        "vite.config.js", "webpack.config.js", "angular.json"}
    assert not [path for path in project_files() if path.suffix in {".ts", ".tsx", ".jsx", ".vue", ".svelte"}]
    for path in [*PAGES, *SCRIPTS]:
        assert not re.search(r"\b(react|vue|angular|svelte|jquery|nextjs)\b", path.read_text(encoding="utf-8"), re.I), path


@pytest.mark.parametrize("page", PAGES, ids=lambda path: path.name)
def test_pages_hold_no_inline_code_and_all_their_files_exist(page):
    text = page.read_text(encoding="utf-8")
    assert "<style" not in text and not re.search(r"\sstyle\s*=", text) and not re.search(r"\son[a-z]+\s*=\s*[\"']", text)
    for tag in re.findall(r"<script\b[^>]*>", text):
        assert "src=" in tag, tag
    for address in re.findall(r"(?:href|src)=\"([^\"#?]+)", text):
        if not address.startswith("/api/"):
            assert (SITE / address.lstrip("/")).is_file() or address == "/", f"{page.name}: {address}"
    assert "<html lang=\"en" in text and "<title>" in text and 'name="viewport"' in text


@pytest.mark.parametrize("path", [*PAGES, *SCRIPTS, *STYLES], ids=lambda path: path.name)
def test_nothing_is_loaded_from_another_site(path):
    addresses = set(re.findall(r"(?:https?:)?//[a-z0-9][a-z0-9.-]+\.[a-z]{2,}", path.read_text(encoding="utf-8"), re.I))
    assert addresses <= {"http://www.w3.org"}


def exported(path: Path) -> set[str]:
    text = path.read_text(encoding="utf-8")
    names = set(re.findall(r"^export (?:async )?(?:function\*?|const|let|class) ([A-Za-z_$][\w$]*)", text, re.M))
    for group in re.findall(r"^export \{([^}]*)\}", text, re.M):
        names |= {part.split(" as ")[-1].strip() for part in group.split(",") if part.strip()}
    return names


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda path: f"{path.parent.name}-{path.name}")
def test_every_import_exists_and_is_used(path):
    text = path.read_text(encoding="utf-8")
    for names, source in re.findall(r"^import \{([^}]*)\} from \"([^\"]+)\";", text, re.M):
        target = (path.parent / source).resolve()
        assert target.is_file(), f"{source} is missing"
        for part in filter(None, (part.strip() for part in names.split(","))):
            name, _, alias = part.partition(" as ")
            assert name in exported(target), f"{source} has no {name}"
            used = alias or name
            assert len(re.findall(rf"(?:(?<![\w$.])|(?<=\.\.\.)){re.escape(used)}(?![\w$])", text)) > 1, f"{used} is imported but not used"
    assert "innerHTML" not in text and "eval(" not in text and "document.write" not in text, "data must go in as text, never as markup"


def test_every_colour_and_size_name_is_defined():
    css = "\n".join(path.read_text(encoding="utf-8") for path in STYLES)
    code = "\n".join(path.read_text(encoding="utf-8") for path in SCRIPTS)
    defined = set(re.findall(r"(--[\w-]+)\s*:", css)) | set(re.findall(r"[\"'](--[\w-]+)[\"']", code))
    without_fallback = set(re.findall(r"var\((--[\w-]+)\)", css))
    assert without_fallback <= defined, without_fallback - defined


def test_every_picture_exists_by_day_and_by_night():
    """The styles name whole files, the scripts leave a place for the time of day."""
    wanted = {(path.parent / name).resolve() for path in STYLES
              for name in re.findall(r"url\(\"([^\"]+)\"\)", path.read_text(encoding="utf-8")) if not name.startswith("data:")}
    for path in SCRIPTS:
        text = path.read_text(encoding="utf-8")
        for name in re.findall(r"`([^`]*\.webp)`", text) + re.findall(r"\"([^\"`]*\.webp)\"", text):
            wanted |= {SITE / "img" / re.sub(r"\$\{[^}]*\}", time, name) for time in ("day", "night")}
    assert len(wanted) > 15 and not [path for path in wanted if not path.is_file()]


def test_every_api_address_in_the_browser_code_is_answered(client):
    """Compares the fixed start of each address with the routes the server offers."""
    routes = [re.sub(r"\{[^}]+\}", "X", path).removeprefix("/api/") for path in client.app.openapi()["paths"]]
    for path in SCRIPTS:
        text = path.read_text(encoding="utf-8")
        for address in re.findall(r"\b(?:get|post|patch|remove|download)\((?:[\"`])((?:upi|aml|recon|history|jobs|info)\b[^\"`]*)", text):
            plain = re.sub(r"\$\{query\([^}]*\}\)?\}?|\?.*$", "", address)
            plain = re.sub(r"\$\{[^}]+\}", "X", plain)
            assert any(re.fullmatch(re.escape(plain).replace("X", "[^/]+"), route) or route == plain for route in routes), f"{path.name}: {address}"
