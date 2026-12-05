#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml>=6"]
# ///
"""pov.py - evidence gatherer and body composer for a projects-overview bundle.

The bundle (see `~/devel/projects-overview`) is an OKF bundle whose entries are
written by `sb` as placeholders:

    ## Overview
    _Not written yet._

This script fills those bodies from sources that can be pointed at, never from
guesses. It keeps the same split `docs-agent` uses for docs drift -
deterministic checks prove, the agent only fixes what the checks prove:

  1. gather  -> collect evidence per entry into .ctx/pov/evidence.json
  2. compose -> render a draft body per entry into .ctx/pov/drafts.json
  3. apply   -> write the draft bodies into project.md (bodies + empty tags)

Commands
    gather   collect evidence for every entry (git, files, sessions)
    compose  render bodies from the evidence
    apply    write bodies + tags into the bundle (--dry-run to preview)
    check    verify the bundle invariants; exit 1 on any violation
    status   counts by archetype and confidence
    show     print the evidence and draft for one entry
    refresh  list entries that changed since their body was written

Evidence hierarchy (first usable match wins; nothing is invented)

    Overview  AGENTS.md/CLAUDE.md descriptive section
              -> README lead (paragraph, bullet intro or tagline)
              -> manifest description (composer.json, package.json, pyproject.toml, pubspec.yaml)
              -> path + layout + stack only
    Goals     _ai/VISION.md, GOALS.md, README "Goals" section
              -> AGENTS.md "Scope" section
              -> active plans / epics (as "in flight")
    Notes     git history and recent subjects, _ai artifacts,
              local chat sessions (session-recall index), upstream URL, layout

Exit codes: 0 = ok, 1 = check found violations, 2 = bad invocation.
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures
import datetime as dt
import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - the uv shebang installs it
    sys.stderr.write("pov.py needs PyYAML: run it as `uv run --script pov.py ...`\n")
    raise SystemExit(2)

# --------------------------------------------------------------------------- #
# constants
# --------------------------------------------------------------------------- #

# owners whose repos this bundle treats as "ours": the body describes the repo
# itself rather than an upstream project.
OWN_OWNERS = {
    "marcbln",
    "local",
    "root",
    "topdata",
    "topdata-software-gmbh",
    "marc_christenfeldt",
}

PLACEHOLDER = "_Not written yet._"
SECTIONS = ("Overview", "Goals", "Notes")
FOOTER_RE = re.compile(r"^_Updated (\d{4}-\d{2}-\d{2}) · sources: (.+?)\._\s*$", re.MULTILINE)

MANIFESTS = [
    ("composer.json", "PHP"),
    ("package.json", "Node.js"),
    ("pyproject.toml", "Python"),
    ("go.mod", "Go"),
    ("Cargo.toml", "Rust"),
    ("pubspec.yaml", "Dart"),
    ("Gemfile", "Ruby"),
    ("pom.xml", "Java"),
]

LANG_TAGS = {
    "PHP": "php",
    "Python": "python",
    "Node.js": "node",
    "TypeScript": "typescript",
    "JavaScript": "javascript",
    "Go": "go",
    "Rust": "rust",
    "Dart": "dart",
    "Java": "java",
    "Ruby": "ruby",
    "Shell": "shell",
    "Vue": "vue",
    "Twig": "twig",
    "Laravel": "laravel",
    "Symfony": "symfony",
    "Sylius": "sylius",
    "Shopware": "shopware",
    "React": "react",
    "Svelte": "svelte",
    "Textual": "tui",
    "Typer": "cli",
    "Click": "cli",
    "FastAPI": "web",
    "FastMCP": "mcp-server",
}

EXT_LANG = {
    ".php": "PHP",
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".js": "JavaScript",
    ".vue": "Vue",
    ".go": "Go",
    ".rs": "Rust",
    ".dart": "Dart",
    ".java": "Java",
    ".rb": "Ruby",
    ".sh": "Shell",
    ".twig": "Twig",
}

# dependency name -> (stack pin, project tag)
DEP_HINTS = [
    ("shopware/core", "Shopware", "shopware"),
    ("shopware/platform", "Shopware", "shopware"),
    ("laravel/framework", "Laravel", "laravel"),
    ("symfony/framework-bundle", "Symfony", "symfony"),
    ("sylius/sylius", "Sylius", "sylius"),
    ("prestashop", "PrestaShop", "prestashop"),
    ("thirtybees", "thirty bees", "thirtybees"),
    ("textual", "Textual", "tui"),
    ("typer", "Typer", "cli"),
    ("fastapi", "FastAPI", "web"),
    ("pydantic-ai", "Pydantic AI", "ai-agent"),
    ("fastmcp", "FastMCP", "mcp-server"),
    ("@modelcontextprotocol/sdk", "MCP SDK", "mcp-server"),
]

PURPOSE_HEADINGS = (
    "purpose",
    "what this repo is",
    "what this is",
    "what it does",
    "project overview",
    "overview",
    "about",
)
GOAL_HEADINGS = ("goals", "objectives", "prime directives", "mission", "what it does")
SCOPE_HEADINGS = ("scope", "non-goals", "out of scope")

ACRONYMS = {
    "ai": "AI",
    "api": "API",
    "cli": "CLI",
    "tui": "TUI",
    "csv": "CSV",
    "http": "HTTP",
    "ssh": "SSH",
    "url": "URL",
    "json": "JSON",
    "yaml": "YAML",
    "php": "PHP",
    "sql": "SQL",
    "ui": "UI",
    "mcp": "MCP",
    "okf": "OKF",
    "sw6": "SW6",
    "tty": "TTY",
}

GENERIC_PURPOSE = re.compile(
    r"(?i)^(guidelines? for ai agents|instructions for ai|this (file|document)|"
    r"agents working in|readme|documentation index|see `?readme)"
)
INSTRUCTIONAL = re.compile(
    r"(?i)^(settings?\b|configuration\b|step \d|open |click |go to |navigate|select |"
    r"add the |enable |disable |install |run |execute |make sure|note:)"
)
BANNED_PURPOSE = re.compile(r"(?i)(do not edit|don't edit|generated by|see `|see the |run `)")

STUB_PARA = re.compile(
    r"(?i)^(a brief description|add a (short )?description|description here|"
    r"project description|your project|todo\b|lorem ipsum|placeholder|"
    r"welcome to\b|this is the .{0,40}skeleton|this document contains|how to download)"
)
CODEISH = re.compile(
    r"(?i)(^\s*[$>]\s|\bnpm (i|install)\b|\bcomposer require\b|\bgit clone\b|"
    r"\bpip install\b|\bdocker (run|compose) (up|down|build|exec|pull|-)|"
    r"\byarn (install|add)\b|\buv (venv|pip)\b)"
)

TOP_IGNORE = {
    "node_modules",
    "vendor",
    ".venv",
    "venv",
    "dist",
    "build",
    ".git",
    ".idea",
    ".vscode",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "tmp",
}


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #


def read_text(path: Path, limit: int = 400_000) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return ""


def split_frontmatter(text: str) -> tuple[dict, str, str]:
    """Return (frontmatter dict, raw frontmatter text, body)."""
    if not text.startswith("---\n"):
        return {}, "", text
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, "", text
    raw = text[4:end]
    try:
        fm = yaml.safe_load(raw) or {}
    except yaml.YAMLError:
        fm = {}
    return fm, raw, text[end + 5 :]


def one_line(text: str, limit: int = 240) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(",;:-") + "…"
    return text


def plural(count: int, word: str, many: str | None = None) -> str:
    if count == 1:
        return f"{count} {word}"
    return f"{count} {many or word + 's'}"


def strip_markdown(text: str) -> str:
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    text = re.sub(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)", "", text)  # badge links
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)  # images
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)  # links -> text
    text = re.sub(r"<[^>\n]+>", "", text)  # inline html
    text = re.sub(r"^\s*[-*+]\s+\[[ xX]\]\s*", "", text, flags=re.MULTILINE)  # task boxes
    text = text.replace("**", "").replace("__", "").replace("`", "")
    return text


def sentences(text: str, count: int = 3, limit: int = 420) -> str:
    parts = re.split(r"(?<=[.!?])\s+", one_line(text, 2000))
    out: list[str] = []
    for part in parts:
        if not part:
            continue
        if out and (len(" ".join([*out, part])) > limit or len(out) >= count):
            break
        out.append(part)
    return " ".join(out).strip()


def humanise_stem(stem: str) -> str:
    """Turn `261203_1627__PLAN__legal-pages` into `Legal pages (2026-12-03)`."""
    date = ""
    match = re.match(r"^(\d{6})(?:[_-]\d{1,4})?__", stem)
    if match:
        stamp = match.group(1)
        date = f"20{stamp[:2]}-{stamp[2:4]}-{stamp[4:6]}"
        stem = stem[match.end() :]
    stem = re.sub(r"^(\d{4}-\d{2}-\d{2}__)", "", stem)
    stem = re.sub(r"^(ADR|PLAN|EPIC|DESIGN_HANDOFF|IMPLEMENTATION_PLAN|IMPLEMENTATION_REPORT|SPEC)__", "", stem)
    if not date:
        inner = re.match(r"^(\d{6})(?:[_-]\d{1,4})?__", stem)
        if inner:
            stamp = inner.group(1)
            date = f"20{stamp[:2]}-{stamp[2:4]}-{stamp[4:6]}"
            stem = stem[inner.end() :]
    stem = re.sub(r"^\d{3,4}[-_]", "", stem)  # specs/001-feature
    title = stem.replace("__", ": ").replace("_", " ").replace("-", " ")
    title = re.sub(r"\s+", " ", title).strip(" .")
    title = re.sub(r"\b([A-Za-z][A-Za-z0-9]*)\b", lambda m: ACRONYMS.get(m.group(1).lower(), m.group(1)), title)
    title = title[:1].upper() + title[1:] if title else stem
    return f"{title} ({date})" if date else title


def humanise_artifact(rel: str) -> str:
    name = Path(rel).name
    stem = name.removesuffix(".md")
    return humanise_stem(stem)


# --------------------------------------------------------------------------- #
# markdown section extraction
# --------------------------------------------------------------------------- #


def sections_of(text: str) -> list[tuple[str, str]]:
    """Split markdown into (heading, body) pairs, dropping heading levels."""
    out: list[tuple[str, str]] = []
    cur_head, cur_lines = "", []
    for line in text.splitlines():
        match = re.match(r"^(#{1,4})\s+(.*?)\s*$", line)
        if match:
            if cur_head or any(x.strip() for x in cur_lines):
                out.append((cur_head, "\n".join(cur_lines).strip()))
            cur_head, cur_lines = match.group(2).strip(), []
        else:
            cur_lines.append(line)
    if cur_head or any(x.strip() for x in cur_lines):
        out.append((cur_head, "\n".join(cur_lines).strip()))
    return out


def section_body(text: str, headings: tuple[str, ...]) -> str:
    for head, body in sections_of(text):
        low = head.lower().strip(" .:")
        if any(low == h or low.startswith(h) for h in headings) and body.strip():
            return body
    return ""


def paragraphs(text: str) -> list[str]:
    blocks, cur = [], []
    for line in text.splitlines():
        if not line.strip():
            if cur:
                blocks.append("\n".join(cur))
                cur = []
        else:
            cur.append(line)
    if cur:
        blocks.append("\n".join(cur))
    return blocks


def _setext_title(block: str) -> str:
    """Return the text of a setext H1/H2 block, else ''."""
    lines = block.splitlines()
    if len(lines) >= 2 and re.fullmatch(r"[=\-]{3,}", lines[1].strip() or "-"):
        return lines[0].strip()
    return ""


def lead_paragraph(text: str, repo: str, limit: int = 300) -> str:
    """Extract the first paragraph that plausibly describes the project."""
    skip_headings = re.compile(
        r"(?i)^(table of contents|contents|license|licence|installation|install|"
        r"usage|requirements|screenshots?|demo|changelog|contributing|"
        r"badges?|status|note to|disclaimer|getting started|quick ?start)\b"
    )
    tagline = ""
    # A heading line ends the preceding block; "# Title\nTagline" is a tagline,
    # not a heading to be skipped.
    text = "\n".join("" if re.match(r"^#{1,6}\s", line) else line for line in text.splitlines())
    for block in paragraphs(text):
        stripped = block.lstrip()
        if not stripped or stripped.startswith("```"):
            continue
        setext = _setext_title(block)
        if setext:
            clean = strip_markdown(setext).strip()
            if len(clean) >= 15 and repo.lower() not in clean.lower() and not tagline:
                tagline = clean
            continue
        if stripped.startswith(("#", "|", "<")):
            continue
        bullet_lines = [line for line in block.splitlines() if line.strip() and re.match(r"^\s*([-*+]|\d+\.)\s+", line)]
        if bullet_lines and len(bullet_lines) != len([line for line in block.splitlines() if line.strip()]):
            continue  # mixed list/prose: usually a guideline or config dump
        if bullet_lines:
            # bullet intro: join the first two items ("uses monolog ...")
            items = [
                strip_markdown(re.sub(r"^\s*([-*+]|\d+\.)\s+", "", line)).strip()
                for line in block.splitlines()
                if line.strip()
            ]
            items = [i for i in items if len(i) >= 12][:2]
            if items and not tagline:
                tagline = "; ".join(items)
            continue
        if stripped.startswith(">"):
            continue
        clean = strip_markdown(block).strip()
        if len(clean) < 24 or skip_headings.match(clean) or STUB_PARA.match(clean):
            continue
        if CODEISH.search(clean) or CONFIG_NOISE.search(clean) or "http" in clean or clean.count(" - ") >= 2:
            continue
        clean = re.sub(rf"^{re.escape(repo)}\s*[:—-]\s*", "", clean, flags=re.IGNORECASE)
        if INSTRUCTIONAL.match(clean):
            continue
        return sentences(clean, count=3, limit=limit)
    if (
        tagline
        and not STUB_PARA.match(tagline)
        and not INSTRUCTIONAL.match(tagline)
        and "http" not in tagline
        and tagline.count(" - ") < 2
    ):
        return sentences(tagline, count=3, limit=limit)
    return ""


def bullets_from(body: str, limit: int = 4) -> list[str]:
    out: list[str] = []
    for line in body.splitlines():
        match = re.match(r"^\s*(?:[-*+]|\d+\.)\s+(?:\[[ xX]\]\s+)?(.*\S)\s*$", line)
        if match:
            text = one_line(strip_markdown(match.group(1)), 220)
            if len(text) >= 12:
                out.append(text)
        if len(out) >= limit:
            break
    if not out:
        for block in paragraphs(body):
            clean = sentences(strip_markdown(block), count=2, limit=260)
            if len(clean) >= 40:
                out.append(clean)
            if len(out) >= limit:
                break
    return out


# --------------------------------------------------------------------------- #
# git
# --------------------------------------------------------------------------- #


def git(path: str, *args: str, timeout: int = 25) -> str:
    try:
        res = subprocess.run(
            ["git", "-C", path, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return res.stdout.strip() if res.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def git_facts(path: str) -> dict:
    last = git(path, "log", "-1", "--format=%cs")
    if not last:
        return {"ok": False}
    count_raw = git(path, "rev-list", "--count", "HEAD")
    recent_raw = git(path, "rev-list", "--count", "--since=90.days", "HEAD")
    subjects = [s for s in git(path, "log", "-14", "--no-merges", "--format=%s").splitlines() if s]
    roots = git(path, "rev-list", "--max-parents=0", "HEAD").splitlines()
    first = git(path, "show", "-s", "--format=%cs", roots[-1]) if roots else ""
    return {
        "ok": True,
        "last_commit": last,
        "first_commit": first,
        "commits": int(count_raw) if count_raw.isdigit() else 0,
        "commits_90d": int(recent_raw) if recent_raw.isdigit() else 0,
        "recent_subjects": subjects[:10],
    }


def tracked_files(path: str) -> list[str]:
    return git(path, "ls-files", timeout=40).splitlines()


def remote_url(path: str) -> str:
    url = git(path, "remote", "get-url", "origin")
    if not url:
        url = git(path, "config", "--get", "remote.origin.url")
    match = re.match(r"^git@([^:]+):(.+?)(?:\.git)?$", url)
    if match:
        url = f"https://{match.group(1)}/{match.group(2)}"
    return url.removesuffix(".git")


# --------------------------------------------------------------------------- #
# stack / framework detection
# --------------------------------------------------------------------------- #


def load_json_file(path: Path) -> dict:
    raw = read_text(path, 200_000)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def manifest_description(path: Path) -> tuple[str, str]:
    """Return (description, source filename) from a package manifest."""
    for name in ("composer.json", "package.json"):
        data = load_json_file(path / name)
        desc = data.get("description")
        if isinstance(desc, str) and len(desc.strip()) >= 12:
            return one_line(desc.strip(), 260), name
    for name, pattern in (("pyproject.toml", r'^description\s*=\s*"(.*?)"'), ("pubspec.yaml", r"^description:\s*(.+)$")):
        raw = read_text(path / name, 60_000)
        if not raw:
            continue
        match = re.search(pattern, raw, re.MULTILINE)
        if match:
            desc = match.group(1).strip().strip('"')
            if len(desc) >= 12:
                return one_line(desc, 260), name
    return "", ""


def detect_stack(path: Path, files: list[str]) -> tuple[list[str], set[str]]:
    """Return (languages, tags)."""
    langs: list[str] = []
    tags: set[str] = set()
    for name, lang in MANIFESTS:
        if (path / name).is_file() and lang not in langs:
            langs.append(lang)

    def add_deps(name: str, keys: tuple[str, ...]) -> None:
        data = load_json_file(path / name)
        for key in keys:
            block = data.get(key) or {}
            if not isinstance(block, dict):
                continue
            for dep, pin, tag in DEP_HINTS:
                if any(dep in key_name for key_name in block):
                    if pin not in langs:
                        langs.append(pin)
                    tags.add(tag)

    add_deps("package.json", ("dependencies", "devDependencies"))
    add_deps("composer.json", ("require", "require-dev"))

    pyproject = read_text(path / "pyproject.toml", 60_000).lower()
    for dep, pin, tag in DEP_HINTS:
        if dep in pyproject:
            if pin not in langs:
                langs.append(pin)
            tags.add(tag)

    if not langs and files:
        counts = collections.Counter()
        for name in files:
            lang = EXT_LANG.get(os.path.splitext(name)[1].lower())
            if lang:
                counts[lang] += 1
        langs = [lang for lang, _ in counts.most_common(3)]

    if any(name.startswith("src/Resources/app/") for name in files) or any(name.endswith("plugin.xml") for name in files):
        tags.add("shopware-plugin")
    if (path / "SKILL.md").is_file():
        tags.add("skill")
    if (path / "Dockerfile").is_file() or (path / "docker-compose.yml").is_file():
        tags.add("docker")
    tags.update(t for t in (LANG_TAGS.get(lang, "") for lang in langs) if t)
    return langs[:3], tags


# --------------------------------------------------------------------------- #
# session-recall index
# --------------------------------------------------------------------------- #


def load_sessions(db: Path) -> dict[str, list[dict]]:
    if not db.is_file():
        return {}
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        rows = con.execute(
            "select directory, title, time_updated from sessions "
            "where directory is not null and parent_id is null "
            "order by time_updated desc"
        ).fetchall()
        con.close()
    except sqlite3.Error:
        return {}
    out: dict[str, list[dict]] = collections.defaultdict(list)
    for directory, title, ts in rows:
        if not directory:
            continue
        out[directory.rstrip("/")].append(
            {"title": (title or "").strip(), "date": dt.datetime.fromtimestamp((ts or 0) / 1000).strftime("%Y-%m-%d")}
        )
    return dict(out)


def sessions_for(path: str, sessions: dict[str, list[dict]]) -> dict:
    path = (path or "").rstrip("/")
    if not path:
        return {"count": 0, "last": "", "titles": []}
    hits = list(sessions.get(path, []))
    for directory, items in sessions.items():
        if directory.startswith(path + "/"):
            hits.extend(items)
    hits.sort(key=lambda hit: hit["date"], reverse=True)
    titles: list[str] = []
    for hit in hits:
        title = one_line(hit["title"], 80)
        if not title or title.lower() in {"new session", "untitled"}:
            continue
        if any(title.lower()[:40] == other.lower()[:40] for other in titles):
            continue
        titles.append(title)
        if len(titles) >= 3:
            break
    return {"count": len(hits), "last": hits[0]["date"] if hits else "", "titles": titles}


# --------------------------------------------------------------------------- #
# path resolution for moved repos
# --------------------------------------------------------------------------- #


def repo_key(url: str) -> tuple[str, str] | None:
    match = re.search(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?/?$", (url or "").strip())
    if not match:
        return None
    return match.group(1).lower(), match.group(2).lower()


def resolve_missing(wanted: set[tuple[str, str]]) -> dict[tuple[str, str], str]:
    """Find moved repos by matching `origin` remotes under the usual roots."""
    found: dict[tuple[str, str], str] = {}
    if not wanted:
        return found
    roots = [Path.home() / "devel", Path("/topdata"), Path.home() / "Syncthing"]
    for root in roots:
        if not root.is_dir():
            continue
        for dirpath, dirnames, _ in os.walk(root):
            depth = len(Path(dirpath).relative_to(root).parts)
            if depth >= 3:
                dirnames[:] = []
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in TOP_IGNORE]
            if not (Path(dirpath) / ".git").exists():
                continue
            key = repo_key(remote_url(dirpath))
            if key and key in wanted and key not in found:
                found[key] = dirpath
            if len(found) == len(wanted):
                return found
    return found


def load_aliases(bundle: Path, extra: str | None) -> dict[str, str]:
    """Explicit slug -> path map for repos renamed beyond remote matching."""
    aliases: dict[str, str] = {}
    for candidate in [bundle / ".ctx" / "pov" / "aliases.json"] + ([Path(extra)] if extra else []):
        try:
            data = json.loads(candidate.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            aliases.update({str(k): str(v) for k, v in data.items()})
    return aliases


# --------------------------------------------------------------------------- #
# evidence gathering
# --------------------------------------------------------------------------- #


def collect_files(path: Path) -> dict:
    names = {"readme": "", "agents": "", "changelog": "", "license": "", "vision": "", "goals": ""}
    for candidate in ("README.md", "README.rst", "readme.md", "README"):
        if (path / candidate).is_file():
            names["readme"] = candidate
            break
    for candidate in ("AGENTS.md", "CLAUDE.md"):
        if (path / candidate).is_file():
            names["agents"] = candidate
            break
    for candidate in ("CHANGELOG.md", "CHANGELOG", "HISTORY.md"):
        if (path / candidate).is_file():
            names["changelog"] = candidate
            break
    for candidate in ("LICENSE", "LICENSE.md", "LICENSE.txt"):
        if (path / candidate).is_file():
            names["license"] = candidate
            break
    for candidate in ("_ai/VISION.md", "VISION.md"):
        if (path / candidate).is_file():
            names["vision"] = candidate
            break
    for candidate in ("GOALS.md", "_ai/GOALS.md"):
        if (path / candidate).is_file():
            names["goals"] = candidate
            break
    dirs = {name: (path / name).is_dir() for name in ("_ai", "docs", "specs", "tests", "src")}
    return {"names": names, "dirs": dirs}


def list_artifacts(path: Path, rel: str, patterns: tuple[str, ...], limit: int = 3) -> list[str]:
    base = path / rel
    if not base.is_dir():
        return []
    items = [
        item
        for item in base.glob("*.md")
        if item.is_file() and item.stem.lower() not in {"readme", "index"} and not item.name.startswith(".")
    ]
    items.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    return [f"{rel}/{item.name}" for item in items[:limit]]


def collect_artifacts(path: Path) -> dict:
    plans = list_artifacts(path, "_ai/backlog/active", ("*",), 3)
    if not plans:
        specs = path / "specs"
        if specs.is_dir():
            features = [
                item
                for item in specs.iterdir()
                if item.is_dir() and (item / "spec.md").is_file() and not item.name.startswith(".")
            ]
            features.sort(key=lambda item: item.stat().st_mtime, reverse=True)
            plans = [f"specs/{item.name}" for item in features[:2]]
    if not plans:
        plans = [p for p in list_artifacts(path, "specs", ("*",), 2) if not p.endswith(("spec.md", "plan.md", "tasks.md"))]
    epics = list_artifacts(path, "_ai/backlog/epics", ("*",), 2)
    adrs: list[str] = []
    for rel in ("_ai/technical_decisions", "docs/decisions", "adr"):
        base = path / rel
        if not base.is_dir():
            continue
        items = [i for i in base.glob("*ADR*.md") if i.is_file()]
        items.sort(key=lambda item: item.stat().st_mtime, reverse=True)
        adrs = [f"{rel}/{item.name}" for item in items[:2]]
        if adrs:
            break
    return {"plans": plans, "epics": epics, "adrs": adrs}


def top_dirs(path: Path, limit: int = 6) -> list[str]:
    try:
        entries = [
            item.name
            for item in path.iterdir()
            if item.is_dir() and not item.name.startswith(".") and item.name not in TOP_IGNORE
        ]
    except OSError:
        return []
    return sorted(entries)[:limit]


def extract_purpose(path: Path, names: dict, repo: str) -> tuple[str, str]:
    """Descriptive paragraph from AGENTS.md/CLAUDE.md, if it is specific."""
    if not names["agents"]:
        return "", ""
    text = read_text(path / names["agents"])
    body = section_body(text, PURPOSE_HEADINGS)
    if not body:
        first = next((b for b in paragraphs(text) if not b.lstrip().startswith(("#", "```", "|"))), "")
        if first and not GENERIC_PURPOSE.match(strip_markdown(first).strip()):
            body = first
    if re.search(r"^\s*([-*+]|\d+\.)\s+", body or "", re.MULTILINE):
        return "", ""  # a list of rules is not a purpose statement
    clean = sentences(strip_markdown(body), count=2, limit=340) if body else ""
    if not clean or len(clean) < 24 or GENERIC_PURPOSE.match(clean):
        return "", ""
    if INSTRUCTIONAL.match(clean) or BANNED_PURPOSE.search(clean) or CONFIG_NOISE.search(clean):
        return "", ""
    return clean, f"{names['agents']} §Purpose"


def extract_goals(path: Path, names: dict) -> list[dict]:
    goals: list[dict] = []
    for key, headings in (("vision", ("goals", "objectives", "prime directives", "mission")), ("goals", ("goals", "objectives", "purpose"))):
        if not names[key] or len(goals) >= 4:
            continue
        text = read_text(path / names[key])
        body = section_body(text, headings) or text
        for item in bullets_from(body, limit=4 - len(goals)):
            goals.append({"text": item, "source": names[key]})
    if not goals and names["readme"]:
        body = section_body(read_text(path / names["readme"]), GOAL_HEADINGS)
        for item in bullets_from(body, limit=3):
            goals.append({"text": item, "source": names["readme"]})
    if not goals and names["agents"]:
        body = section_body(read_text(path / names["agents"]), SCOPE_HEADINGS)
        for item in bullets_from(body, limit=2):
            goals.append({"text": item, "source": names["agents"]})
    return goals


CONFIG_NOISE = re.compile(
    r"(?i)(api (key|user|salt)|credentials?\b|login\b|password|token\b|"
    r"settings?\b|configuration\b|\.env\b|set up your|after install)"
)
ABS_PATH = re.compile(r"(?:^|\s)(?:/[A-Za-z0-9._-]+){2,}")


def choose_lead(purpose: str, purpose_src: str, readme: str, readme_name: str, manifest: str, manifest_src: str) -> tuple[str, str]:
    """Pick the sentence that best identifies the project, and name its source."""
    candidates: list[tuple[int, int, str, str]] = []
    if purpose and len(purpose) >= 40 and not ABS_PATH.search(purpose):
        candidates.append((3, 0, purpose, purpose_src))
    if readme and len(readme) >= 60 and not CONFIG_NOISE.search(readme):
        candidates.append((2, 1, readme, readme_name))
    if manifest and len(manifest) >= 20:
        candidates.append((2, 2, manifest, manifest_src))
    if readme and not CONFIG_NOISE.search(readme):
        candidates.append((1, 1, readme, readme_name))
    if purpose and not CONFIG_NOISE.search(purpose):
        candidates.append((1, 0, purpose, purpose_src))
    if manifest:
        candidates.append((0, 2, manifest, manifest_src))
    if not candidates:
        return "", ""
    candidates.sort(key=lambda item: (-item[0], item[1]))
    return candidates[0][2], candidates[0][3]


def gather_entry(entry: dict, sessions: dict, resolved: dict, aliases: dict, today: str) -> dict:
    recorded = entry["path"]
    owner, repo = entry["owner"], entry["repo"]
    ev: dict = {
        "slug": entry["slug"],
        "owner": owner,
        "repo": repo,
        "scope": entry["scope"],
        "resource": entry["resource"],
        "description": entry["description"],
        "recorded_path": recorded,
        "path": recorded,
        "exists": False,
        "resolved": False,
        "internal": owner.lower() in OWN_OWNERS,
        "today": today,
    }

    path = Path(recorded) if recorded else None
    exists = bool(path and path.is_dir())
    if not exists:
        alt = aliases.get(entry["slug"]) or resolved.get((owner.lower(), repo.lower()))
        if alt and Path(alt).is_dir():
            path, exists, ev["resolved"] = Path(alt), True, True
            ev["path"] = alt
    if not exists or path is None:
        ev.update(
            {
                "archetype": "unresolved",
                "confidence": "low",
                "git": {"ok": False},
                "stack": [],
                "tags": [],
                "upstream": "",
                "sessions": sessions_for(recorded, sessions),
            }
        )
        return ev

    ev["exists"] = True
    files = tracked_files(str(path))
    langs, tags = detect_stack(path, files)
    names = collect_files(path)
    info = git_facts(str(path))
    purpose, purpose_src = extract_purpose(path, names["names"], repo)
    readme_lead = lead_paragraph(read_text(path / names["names"]["readme"]), repo) if names["names"]["readme"] else ""
    manifest_desc, manifest_src = manifest_description(path)
    goals = extract_goals(path, names["names"])
    lead, lead_source = choose_lead(
        purpose,
        purpose_src,
        readme_lead,
        names["names"]["readme"],
        manifest_desc,
        manifest_src,
    )

    recent_scopes = []
    for subject in info.get("recent_subjects", []):
        match = re.match(r"^\w+(?:\(([^)]+)\))?!?:", subject)
        if match and match.group(1):
            recent_scopes.append(match.group(1).split(",")[0].strip())

    ev.update(
        {
            "git": info,
            "stack": langs,
            "tags": sorted(tags),
            "files": names,
            "purpose": purpose,
            "purpose_source": purpose_src,
            "readme_lead": readme_lead,
            "manifest_description": manifest_desc,
            "manifest_source": manifest_src,
            "lead": lead,
            "lead_source": lead_source,
            "goals": goals,
            "artifacts": collect_artifacts(path),
            "top_dirs": top_dirs(path),
            "recent_focus": [s for s, _ in collections.Counter(recent_scopes).most_common(4)],
            "sessions": sessions_for(str(path), sessions),
            "upstream": remote_url(str(path)),
        }
    )

    last = info.get("last_commit", "")
    if not ev["internal"]:
        ev["archetype"] = "external"
    elif not info.get("ok"):
        ev["archetype"] = "unversioned"
    elif last >= "2025-01-01":
        ev["archetype"] = "own-active"
    else:
        ev["archetype"] = "own-dormant"

    strength = (
        (2 if purpose else 0)
        + (1 if readme_lead else 0)
        + (1 if manifest_desc else 0)
        + (1 if goals else 0)
        + (1 if info.get("ok") else 0)
    )
    ev["confidence"] = "high" if strength >= 4 else "medium" if strength >= 2 else "low"
    return ev


def load_entries(bundle: Path) -> list[dict]:
    entries = []
    for scope_dir in sorted(bundle.iterdir()):
        if not scope_dir.is_dir() or scope_dir.name.startswith((".", "_")):
            continue
        for entry in sorted(scope_dir.glob("*/project.md")):
            fm, _, body = split_frontmatter(read_text(entry))
            if not fm:
                continue
            rel = entry.relative_to(bundle)
            entries.append(
                {
                    "slug": str(rel.parent),
                    "file": entry,
                    "scope": fm.get("scope") or scope_dir.name,
                    "owner": fm.get("owner") or "",
                    "repo": fm.get("repo") or rel.parent.name.split("__")[-1],
                    "path": fm.get("path") or "",
                    "resource": fm.get("resource") or "",
                    "description": fm.get("description") or "",
                    "tags": fm.get("tags") or [],
                    "title": fm.get("title") or "",
                    "body": body,
                    "generated": fm.get("generated") or {},
                }
            )
    return entries


# --------------------------------------------------------------------------- #
# composition
# --------------------------------------------------------------------------- #


def normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def stack_phrase(ev: dict) -> str:
    langs = [lang for lang in ev.get("stack", []) if lang]
    if not langs:
        return ""
    if len(langs) == 1:
        return langs[0]
    return ", ".join(langs[:-1]) + " and " + langs[-1]


def state_sentence(ev: dict) -> str:
    info = ev.get("git") or {}
    if not info.get("ok"):
        return "Not a git repository locally."
    last = info.get("last_commit", "")
    recent = info.get("commits_90d", 0)
    if last >= "2025-01-01":
        if recent >= 2:
            return f"Active — last commit {last}, {plural(recent, 'commit')} in the last 90 days."
        return f"Active — last commit {last}."
    return f"Dormant — last commit {last}."


def compose_overview(ev: dict) -> str:
    if not ev.get("exists"):
        recorded = ev.get("recorded_path") or "(no path recorded)"
        parts = [f"Not present locally — the recorded path `{recorded}` does not exist."]
        origin = ev.get("resource") or ""
        if re.match(r"^(https?://|git@|ssh://)", origin):
            parts.append(f"Recorded origin: {origin}.")
        return " ".join(parts)

    parts: list[str] = []
    if not ev.get("internal"):
        origin = ev.get("upstream") or ev.get("resource") or ""
        if origin:
            parts.append(f"Upstream `{ev['owner']}/{ev['repo']}` — {origin}.")
        else:
            parts.append(f"Upstream `{ev['owner']}/{ev['repo']}`.")
    elif ev.get("resolved"):
        parts.append(f"Located at `{ev['path']}`; the recorded path `{ev['recorded_path']}` no longer exists.")

    lead = ev.get("lead") or ""
    if lead:
        lead = sentences(lead, count=2 if not ev.get("internal") else 3, limit=300).rstrip()
        parts.append(lead if lead.endswith((".", "!", "?")) else lead + ".")
    elif ev.get("internal"):
        parts.append(f"Local project `{ev['owner']}/{ev['repo']}` at `{ev.get('path')}`.")

    if ev.get("internal"):
        stack = stack_phrase(ev)
        if stack and not any(stack.lower() in part.lower() for part in parts):
            parts.append(f"Built with {stack}.")
        parts.append(state_sentence(ev))
    elif (ev.get("git") or {}).get("ok"):
        parts.append(f"Local clone last updated {ev['git']['last_commit']}.")
    return " ".join(part for part in parts if part).strip()


def compose_goals(ev: dict) -> list[str]:
    if not ev.get("exists"):
        return []
    lines: list[str] = []
    seen = normalise(compose_overview(ev))
    for goal in ev.get("goals", [])[:4]:
        key = normalise(goal["text"])
        if len(key) > 30 and key[:60] in seen:
            continue  # already the overview sentence
        lines.append(f"- {goal['text']} _({goal['source']})_")
    if not lines and ev.get("internal"):
        active = ev.get("git", {}).get("last_commit", "") >= "2025-01-01"
        titles = list(dict.fromkeys(humanise_artifact(p) for p in (ev.get("artifacts") or {}).get("plans", [])))
        for title in titles[:2] if active else []:
            lines.append(f"- In flight: {title}.")
        for title in dict.fromkeys(humanise_artifact(e) for e in (ev.get("artifacts") or {}).get("epics", [])):
            lines.append(f"- Epic: {title}.")
        focus = ev.get("recent_focus") or []
        if not lines and active and len(focus) >= 2:
            lines.append("- Current focus, observed from commit scopes: " + ", ".join(f"`{f}`" for f in focus[:4]) + ".")
    return lines


def compose_notes(ev: dict, plans_in_goals: bool = False, epics_in_goals: bool = False) -> list[str]:
    notes: list[str] = []
    info = ev.get("git") or {}
    if not ev.get("exists"):
        notes.append("- **State**: repository not present locally; nothing to inspect.")
    elif not ev.get("internal"):
        if ev.get("upstream"):
            notes.append(f"- **Upstream**: {ev['upstream']}")
        if info.get("ok"):
            clone = f"- **Local clone**: last updated {info.get('last_commit')}"
            if info.get("first_commit"):
                clone += f", {plural(info.get('commits', 0), 'commit')} since {info['first_commit']}"
            notes.append(clone + ".")

    else:
        if info.get("ok"):
            history = f"- **History**: {plural(info.get('commits', 0), 'commit')}"
            if info.get("first_commit"):
                history += f" since {info['first_commit']}"
            if info.get("last_commit"):
                history += f", last {info['last_commit']}"
            notes.append(history + ".")
            subjects = [s for s in info.get("recent_subjects", []) if s][:3]
            if subjects:
                label = "Recent work" if info.get("last_commit", "") >= "2025-01-01" else "Last commits"
                notes.append(f"- **{label}**: " + "; ".join(one_line(s, 95) for s in subjects) + ".")
            focus = ev.get("recent_focus") or []
            if len(focus) >= 2:
                notes.append("- **Recent focus**: " + ", ".join(f"`{f}`" for f in focus) + ".")
        artifacts = ev.get("artifacts") or {}
        for label, key, limit in (("Decisions", "adrs", 2), ("Plans", "plans", 2), ("Epics", "epics", 2)):
            if (key == "plans" and plans_in_goals) or (key == "epics" and epics_in_goals):
                continue
            titles = list(dict.fromkeys(humanise_artifact(item) for item in artifacts.get(key, [])))[:limit]
            if titles:
                notes.append(f"- **{label}**: " + "; ".join(titles) + ".")

    sess = ev.get("sessions") or {}
    if sess.get("count"):
        titles = "; ".join(f"“{t}”" for t in sess.get("titles", []))
        last = f" (last {sess['last']})" if sess.get("last") else ""
        notes.append(
            f"- **Chats**: {plural(sess['count'], 'local session')}{last}" + (f", e.g. {titles}." if titles else ".")
        )

    if ev.get("internal") and ev.get("top_dirs"):
        notes.append("- **Layout**: " + ", ".join(f"`{d}/`" for d in ev["top_dirs"]) + ".")
    return notes


def used_sources(ev: dict) -> list[str]:
    sources: list[str] = []
    lead_source = ev.get("lead_source") or ""
    if lead_source:
        sources.append(lead_source.split(" §")[0])
    if (ev.get("git") or {}).get("ok"):
        sources.append("git log")
    if (ev.get("sessions") or {}).get("count"):
        sources.append("opencode sessions")
    if any((ev.get("artifacts") or {}).values()):
        sources.append("_ai notes")
    if ev.get("goals"):
        sources.extend(goal["source"] for goal in ev["goals"])
    if not ev.get("exists"):
        sources = ["bundle frontmatter"] + (["opencode sessions"] if (ev.get("sessions") or {}).get("count") else [])
    if not sources:
        sources = ["filesystem"]
    return list(dict.fromkeys(s for s in sources if s))


def compose_body(ev: dict, today: str) -> str:
    overview = compose_overview(ev)
    goals = compose_goals(ev)
    notes = compose_notes(
        ev,
        plans_in_goals=any("In flight:" in line for line in goals),
        epics_in_goals=any(line.startswith("- Epic:") for line in goals),
    )

    if goals:
        goals_text = "\n".join(goals)
    elif not ev.get("exists"):
        goals_text = "_Unknown — the repository is not present locally._"
    else:
        goals_text = "_Not stated in the sources._"

    notes_text = "\n".join(notes) if notes else "- **State**: no local evidence beyond the bundle entry."
    footer = f"_Updated {today} · sources: {', '.join(used_sources(ev))}._"

    return (
        "## Overview\n\n"
        f"{overview}\n\n"
        "## Goals\n\n"
        f"{goals_text}\n\n"
        "## Notes\n\n"
        f"{notes_text}\n\n"
        f"{footer}\n"
    )


# --------------------------------------------------------------------------- #
# body replacement
# --------------------------------------------------------------------------- #

HEAD_H1 = re.compile(r"^(# .+?)\s*$", re.MULTILINE)


def replace_body(original: str, new_body: str, tags: list[str] | None = None) -> str:
    fm, raw, body = split_frontmatter(original)
    if not fm:
        raise ValueError("entry has no frontmatter")

    head = ""
    match = HEAD_H1.search(body)
    if match:
        head = match.group(1).strip()

    out_fm = raw
    if tags and not fm.get("tags"):
        rendered = ", ".join(json.dumps(tag) for tag in tags)
        if re.search(r"^tags:\s*\[\]\s*$", out_fm, re.MULTILINE):
            out_fm = re.sub(r"^tags:\s*\[\]\s*$", f"tags: [{rendered}]", out_fm, count=1, flags=re.MULTILINE)
        else:
            out_fm = out_fm.rstrip() + f"\ntags: [{rendered}]"

    prefix = f"{head}\n\n" if head else ""
    return f"---\n{out_fm}\n---\n\n{prefix}{new_body}"


# --------------------------------------------------------------------------- #
# commands
# --------------------------------------------------------------------------- #


def resolve_bundle(value: str | None) -> Path:
    if value:
        return Path(value).expanduser().resolve()
    env = os.environ.get("PROJECTS_OVERVIEW")
    if env:
        return Path(env).expanduser().resolve()
    candidate = Path.home() / "devel" / "projects-overview"
    if candidate.is_dir():
        return candidate
    sys.stderr.write("cannot locate the bundle; pass --bundle\n")
    raise SystemExit(2)


def state_dir(bundle: Path) -> Path:
    target = bundle / ".ctx" / "pov"
    target.mkdir(parents=True, exist_ok=True)
    return target


def load_state(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return default


def session_db() -> Path:
    return Path(os.environ.get("SESSION_RECALL_INDEX", Path.home() / ".local/share/opencode/session-search/index.db"))


def cmd_gather(args) -> int:
    bundle = resolve_bundle(args.bundle)
    entries = load_entries(bundle)
    today = dt.date.today().isoformat()
    db = session_db()
    sessions = load_sessions(db)

    missing = [e for e in entries if not Path(e["path"]).is_dir()]
    wanted = {(e["owner"].lower(), e["repo"].lower()) for e in missing}
    resolved = resolve_missing(wanted)
    aliases = load_aliases(bundle, args.aliases)

    results: dict[str, dict] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(gather_entry, e, sessions, resolved, aliases, today): e for e in entries}
        for future in concurrent.futures.as_completed(futures):
            entry = futures[future]
            try:
                results[entry["slug"]] = future.result()
            except Exception as exc:  # noqa: BLE001 - one bad repo must not stop the other 404
                results[entry["slug"]] = {
                    "slug": entry["slug"],
                    "owner": entry["owner"],
                    "repo": entry["repo"],
                    "scope": entry["scope"],
                    "recorded_path": entry["path"],
                    "path": entry["path"],
                    "exists": False,
                    "internal": True,
                    "archetype": "error",
                    "confidence": "low",
                    "error": f"{type(exc).__name__}: {exc}",
                    "git": {"ok": False},
                    "stack": [],
                    "tags": [],
                    "today": today,
                }

    payload = {
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "bundle": str(bundle),
        "session_index": str(db) if db.is_file() else "",
        "aliases": aliases,
        "entries": dict(sorted(results.items())),
    }
    out = state_dir(bundle) / "evidence.json"
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    print(f"evidence: {len(results)} entries -> {out}")
    return 0


def cmd_compose(args) -> int:
    bundle = resolve_bundle(args.bundle)
    evidence = load_state(state_dir(bundle) / "evidence.json", None)
    if not evidence:
        sys.stderr.write("no evidence yet; run `pov.py gather` first\n")
        return 2
    today = dt.date.today().isoformat()
    drafts = {}
    for slug, ev in evidence["entries"].items():
        if args.only and not re.search(args.only, slug):
            continue
        drafts[slug] = {
            "body": compose_body(ev, today),
            "tags": sorted(ev.get("tags") or [])[:6],
            "archetype": ev.get("archetype"),
            "confidence": ev.get("confidence"),
            "sources": used_sources(ev),
        }
    path = state_dir(bundle) / "drafts.json"
    path.write_text(json.dumps({"generated_at": today, "entries": drafts}, indent=2, ensure_ascii=False) + "\n")
    print(f"drafts: {len(drafts)} entries -> {path}")
    return 0


def cmd_apply(args) -> int:
    bundle = resolve_bundle(args.bundle)
    drafts = load_state(state_dir(bundle) / "drafts.json", None)
    if not drafts:
        sys.stderr.write("no drafts yet; run `pov.py compose` first\n")
        return 2

    written = skipped = selected = 0
    for slug, draft in sorted(drafts["entries"].items()):
        if args.only and not re.search(args.only, slug):
            continue
        entry_path = bundle / slug / "project.md"
        if not entry_path.is_file():
            continue
        original = read_text(entry_path)
        _, _, body = split_frontmatter(original)
        if PLACEHOLDER not in body and not args.force:
            skipped += 1
            continue
        updated = replace_body(original, draft["body"], None if args.no_tags else draft.get("tags"))
        if updated == original:
            skipped += 1
            continue
        selected += 1
        if args.dry_run:
            if written < args.preview:
                print(f"\n===== {slug} ({draft.get('archetype')}/{draft.get('confidence')}) =====")
                print(draft["body"])
            continue
        entry_path.write_text(updated)
        written += 1

    if args.dry_run:
        print(f"\n(dry run) would write {selected} entries, {skipped} already written")
    else:
        print(f"applied {written} entries, skipped {skipped} already written")
    return 0


def cmd_status(args) -> int:
    bundle = resolve_bundle(args.bundle)
    evidence = load_state(state_dir(bundle) / "evidence.json", None)
    if not evidence:
        sys.stderr.write("no evidence yet; run `pov.py gather` first\n")
        return 2
    entries = evidence["entries"]
    archetypes = collections.Counter(e.get("archetype") for e in entries.values())
    confidence = collections.Counter(e.get("confidence") for e in entries.values())
    print(f"entries: {len(entries)}")
    for key, count in archetypes.most_common():
        print(f"  archetype  {key:<14} {count}")
    for key, count in confidence.most_common():
        print(f"  confidence {key:<14} {count}")
    print(f"  with chats {sum(1 for e in entries.values() if (e.get('sessions') or {}).get('count')):<15}")
    if args.verbose:
        for label, predicate in (("low confidence", lambda e: e.get("confidence") == "low"), ("unresolved", lambda e: e.get("archetype") == "unresolved")):
            slugs = [slug for slug, entry in entries.items() if predicate(entry)]
            if slugs:
                print(f"\n{label}:")
                for slug in slugs:
                    print("  ", slug)
    print("\nby scope:")
    for key, count in collections.Counter(e.get("scope") for e in entries.values()).most_common():
        print(f"  {key:<10} {count}")
    return 0


def cmd_show(args) -> int:
    bundle = resolve_bundle(args.bundle)
    evidence = load_state(state_dir(bundle) / "evidence.json", {}).get("entries", {})
    drafts = load_state(state_dir(bundle) / "drafts.json", {}).get("entries", {})
    match = [slug for slug in evidence if re.search(args.slug, slug)]
    if len(match) != 1:
        print(f"{len(match)} entries match {args.slug!r}: {match[:5]}")
        return 1
    slug = match[0]
    ev = evidence[slug]
    print(f"# {slug}\n")
    print(f"- archetype: {ev.get('archetype')}  confidence: {ev.get('confidence')}")
    print(f"- path: {ev.get('path')}  exists: {ev.get('exists')}  resolved: {ev.get('resolved')}")
    print(f"- stack: {ev.get('stack')}  tags: {sorted(ev.get('tags') or [])}")
    print(f"- git: {ev.get('git')}")
    print(f"- purpose: {one_line(ev.get('purpose') or '', 400)}")
    print(f"- readme lead: {one_line(ev.get('readme_lead') or '', 400)}")
    print(f"- manifest: {one_line(ev.get('manifest_description') or '', 300)}")
    print(f"- sessions: {ev.get('sessions')}")
    if args.evidence:
        print("\n```json\n" + json.dumps(ev, indent=2, ensure_ascii=False) + "\n```")
    if slug in drafts:
        print("\n--- draft body ---\n")
        print(drafts[slug]["body"])
    return 0


def cmd_check(args) -> int:
    bundle = resolve_bundle(args.bundle)
    errors: list[str] = []
    warnings: list[str] = []

    entries = load_entries(bundle)
    if not entries:
        print("no entries found — is --bundle right?")
        return 2

    placeholders = 0
    for entry in entries:
        body = entry["body"]
        if PLACEHOLDER in body:
            placeholders += 1
            if args.strict:
                errors.append(f"{entry['slug']}: still a placeholder")
        for section in SECTIONS:
            if f"## {section}" not in body:
                errors.append(f"{entry['slug']}: missing section {section}")
        if args.strict and not FOOTER_RE.search(body):
            warnings.append(f"{entry['slug']}: no `_Updated … sources: …_` footer")
        tags = entry["tags"]
        if tags:
            if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
                errors.append(f"{entry['slug']}: tags must be a list of strings")
            elif len(tags) > 6:
                warnings.append(f"{entry['slug']}: {len(tags)} tags (cap is 6)")
            else:
                for tag in tags:
                    if not re.fullmatch(r"[a-z0-9][a-z0-9+.-]*", tag):
                        warnings.append(f"{entry['slug']}: tag {tag!r} is not lowercase ascii")

    for entry in entries:
        rel = f"{entry['slug']}/project.md"
        try:
            head = subprocess.run(
                ["git", "-c", "core.quotepath=false", "-C", str(bundle), "show", f"HEAD:{rel}"],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        if not head:
            continue
        head_fm, _, _ = split_frontmatter(head)
        current = {
            "title": entry["title"],
            "owner": entry["owner"],
            "repo": entry["repo"],
            "scope": entry["scope"],
            "path": entry["path"],
            "resource": entry["resource"],
            "generated": entry["generated"],
        }
        for key, value in head_fm.items():
            if key == "tags":
                continue
            if key in current and current[key] != value:
                errors.append(f"{entry['slug']}: frontmatter {key!r} changed")
        if head_fm.get("generated") and entry["generated"] != head_fm["generated"]:
            errors.append(f"{entry['slug']}: `generated` provenance changed")

    try:
        diff = subprocess.run(
            ["git", "-c", "core.quotepath=false", "-C", str(bundle), "diff", "--name-only"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        ).stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        diff = []
    # The tool's lane: project.md bodies. Protected files are sb-owned; anything
    # else that changed is reported but does not fail the run.
    protected = re.compile(r"(^|/)index\.md$|(^|/)log\.md$|^registry/")
    editorial = re.compile(r"^(private|topdata)/[^/]+/project\.md$|^\.gitignore$|^AGENTS\.md$|^CHANGELOG\.md$|^README\.md$")
    for name in diff:
        if protected.search(name):
            errors.append(f"protected file modified: {name}")
        elif not editorial.match(name):
            warnings.append(f"unexpected modified file: {name}")

    print(f"entries: {len(entries)}  placeholders: {placeholders}")
    for warning in warnings[:20]:
        print(f"warn: {warning}")
    if len(warnings) > 20:
        print(f"warn: … {len(warnings) - 20} more")
    for error in errors[:40]:
        print(f"error: {error}")
    if len(errors) > 40:
        print(f"error: … {len(errors) - 40} more")

    if errors or (args.strict and warnings):
        print(f"FAIL: {len(errors)} error(s), {len(warnings)} warning(s)")
        return 1
    print(f"OK: {len(errors)} errors, {len(warnings)} warnings")
    return 0


def cmd_refresh(args) -> int:
    bundle = resolve_bundle(args.bundle)
    evidence = load_state(state_dir(bundle) / "evidence.json", None)
    if not evidence:
        sys.stderr.write("no evidence yet; run `pov.py gather` first\n")
        return 2
    stale = []
    for slug, ev in evidence["entries"].items():
        entry_path = bundle / slug / "project.md"
        if not entry_path.is_file():
            continue
        _, _, body = split_frontmatter(read_text(entry_path))
        if PLACEHOLDER in body:
            stale.append((slug, "placeholder"))
            continue
        match = FOOTER_RE.search(body)
        if not match:
            stale.append((slug, "no footer date"))
            continue
        written = match.group(1)
        last = (ev.get("git") or {}).get("last_commit") or ""
        chat = (ev.get("sessions") or {}).get("last") or ""
        if last > written:
            stale.append((slug, f"commit {last} newer than body {written}"))
        elif chat > written:
            stale.append((slug, f"session {chat} newer than body {written}"))
    for slug, reason in stale:
        print(f"{slug}\t{reason}")
    print(f"\n{len(stale)} of {len(evidence['entries'])} entries are stale")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Evidence-driven writer for a projects-overview bundle.")
    parser.add_argument("--bundle", help="bundle directory (default: $PROJECTS_OVERVIEW or ~/devel/projects-overview)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("gather", help="collect evidence for every entry")
    p.add_argument("--aliases", help="extra aliases.json (slug -> path) for renamed repos")
    p.set_defaults(func=cmd_gather)

    p = sub.add_parser("compose", help="render draft bodies from evidence")
    p.add_argument("--only", help="regex filter on entry slug")
    p.set_defaults(func=cmd_compose)

    p = sub.add_parser("apply", help="write draft bodies into the bundle")
    p.add_argument("--only", help="regex filter on entry slug")
    p.add_argument("--force", action="store_true", help="overwrite already-written bodies")
    p.add_argument("--dry-run", action="store_true", help="print instead of writing")
    p.add_argument("--preview", type=int, default=3, help="bodies to print in a dry run")
    p.add_argument("--no-tags", action="store_true", help="do not fill empty frontmatter tags")
    p.set_defaults(func=cmd_apply)

    p = sub.add_parser("check", help="verify bundle invariants")
    p.add_argument("--strict", action="store_true", help="fail on lints (footers, tag hygiene)")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("status", help="summarise evidence by archetype and confidence")
    p.add_argument("-v", "--verbose", action="store_true", help="list low-confidence and unresolved entries")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("show", help="print evidence and draft for one entry")
    p.add_argument("slug", help="regex matching one entry slug")
    p.add_argument("--evidence", action="store_true", help="dump the full evidence JSON")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("refresh", help="list entries that changed since their body was written")
    p.set_defaults(func=cmd_refresh)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
