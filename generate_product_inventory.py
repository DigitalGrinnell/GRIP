#!/usr/bin/env python3
"""Inventory products from the local workspace without contacting their hosts."""

from __future__ import annotations

import argparse
import html
import os
import re
import subprocess
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from grip_version import get_version


ARCHIVE = ".out-of-the-way"
OUTPUT = "GitHub-Product-Inventory.md"
CENTRAL = ZoneInfo("America/Chicago")
HUGO_CONFIGS = (
    "hugo.toml", "hugo.yaml", "hugo.yml", "config.toml", "config.yaml", "config.yml",
    "config/_default/hugo.toml", "config/_default/hugo.yaml", "config/_default/hugo.yml",
    "config/_default/config.toml", "config/_default/config.yaml", "config/_default/config.yml",
)
SKIP_DIRS = {"node_modules", "vendor", "__pycache__", "public", "dist", "build"}
URL_PATTERN = r"""https?://[^\s<>"'`|)\]]+"""


@dataclass(frozen=True)
class Product:
    kind: str
    name: str
    url: str = ""
    evidence: str = ""

    @property
    def key(self) -> tuple[str, str] | None:
        if self.kind == "Website" and self.url:
            parts = urlsplit(self.url)
            return self.kind, parts.netloc + parts.path.rstrip("/")
        if self.kind == "App":
            return self.kind, " ".join(self.name.casefold().split())
        return None


@dataclass
class Project:
    path: str
    updated: datetime | None = None
    date_source: str = ""
    repo: str = ""
    remotes: str = ""
    products: list[Product] = field(default_factory=list)
    note: str = ""


def local_path(root: Path, relative: str) -> Path | None:
    path = root
    for part in Path(relative).parts:
        path = path / part
        if path.is_symlink():
            return None
    return path


def read(root: Path, relative: str) -> str:
    path = local_path(root, relative)
    if path is None or not path.is_file():
        return ""
    try:
        with path.open(encoding="utf-8", errors="replace") as file:
            return file.read(131072)
    except OSError:
        return ""


def setting(text: str, key: str) -> str:
    match = re.search(rf"^{re.escape(key)}[ \t]*[:=][ \t]*(.*)$", text, re.I | re.M)
    if not match:
        return ""
    value = match[1].strip()
    quoted = re.match(r"""^(['"])(.*?)\1(?:\s*(?:#.*)?)$""", value)
    return quoted[2] if quoted else re.split(r"\s+#", value, maxsplit=1)[0].strip()


def website_url(value: str) -> str:
    try:
        parts = urlsplit(value.strip().rstrip(".,;"))
        host = parts.hostname
        port = parts.port
    except ValueError:
        return ""
    if (
        parts.scheme not in {"http", "https"} or not host or parts.username is not None
        or not re.fullmatch(r"[a-z0-9.-]+\.[a-z0-9-]*[a-z][a-z0-9-]*", host)
        or host in {"example.com", "example.org", "example.net"}
        or host.endswith((".example", ".invalid", ".localhost", ".local", ".test"))
        or re.search(r"""[\s<>"'`|\\]""", parts.path)
    ):
        return ""
    if port in {None, 443 if parts.scheme == "https" else 80}:
        port = None
    netloc = f"{host}:{port}" if port else host
    return urlunsplit((parts.scheme, netloc, parts.path.rstrip("/") or "/", "", ""))


def readme_website(text: str, *, has_site: bool) -> str:
    frontmatter = re.match(r"\A---\s*\n(.*?)\n---(?:\n|$)", text, re.S)
    if has_site and frontmatter and (url := website_url(setting(frontmatter[1], "url"))):
        return url
    for line in text.splitlines():
        if re.search(r"\b(?:not (?:yet )?(?:live|deployed)|planned|retired|formerly)\b", line, re.I):
            continue
        deployment = re.search(r"\b(?:deployed to|deploys to|repo(?:sitory)? for\b.*\bwebsite)\b", line, re.I)
        own_site = re.match(r"^(?:[-*] )?(?:the|our|this project's) (?:live|production) (?:site|website|url)\b",
                            line.strip(), re.I)
        if deployment or (has_site and own_site):
            urls = {url for match in re.findall(URL_PATTERN, line) if (url := website_url(match))}
            if len(urls) == 1:
                return urls.pop()
    return ""


def site_products(root: Path, name: str, metadata: str, readme: str) -> list[Product]:
    sites: dict[tuple[str, str], Product] = {}
    cnames = []
    unknown = ""

    def add(value: str, evidence: str) -> None:
        product = Product("Website", name, website_url(value), evidence)
        if key := product.key:
            sites.setdefault(key, product)

    status = setting(metadata, "status")
    if setting(metadata, "homepage"):
        add(setting(metadata, "homepage"), ".grip.yml" + (f"; declared {status}" if status else ""))
    for prefix in ("", "site/", "hugo-site/", "website/"):
        directory = local_path(root, prefix)
        if directory is None or not directory.is_dir() or (prefix and (directory / ".git").exists()):
            continue
        for filename in ("CNAME", "static/CNAME", "docs/CNAME"):
            value = read(root, prefix + filename).strip()
            if re.fullmatch(r"[A-Za-z0-9.-]+", value):
                cnames.append((f"https://{value}/", prefix + filename))
        for filename in (*HUGO_CONFIGS, "_config.yml", "_config.yaml"):
            config = read(root, prefix + filename)
            if not config:
                continue
            if filename.startswith("_config"):
                origin = setting(config, "url")
                subpath = setting(config, "baseurl")
                value = origin.rstrip("/") + subpath if origin and subpath.startswith("/") else origin
            else:
                value = setting(config, "baseURL")
            if value:
                add(value, f"{prefix}{filename}; configured URL")
            if not unknown and (filename.startswith(("_config", "hugo", "config/_default"))
                                or re.search(r"^#?[ \t]*baseurl[ \t]*[:=]", config, re.I | re.M)):
                unknown = prefix + filename
        if not unknown and re.search(r"<(?:!doctype html|html)\b", read(root, prefix + "index.html"), re.I):
            unknown = prefix + "index.html"

    documented = readme_website(readme, has_site=bool(sites or cnames or unknown))
    if documented:
        add(documented, "Deployment documented in README")
    published_hosts = {urlsplit(site.url).netloc for site in sites.values()
                       if site.url == documented or site.evidence.startswith(".grip.yml")}
    for value, evidence in cnames:
        url = website_url(value)
        if not published_hosts or (url and urlsplit(url).netloc in published_hosts):
            add(url, f"{evidence}; configured hostname")
    if sites:
        return list(sites.values())
    if unknown:
        return [Product("Website", name, evidence=f"{unknown}; no deployment URL found")]
    return []


def python_app_name(source: str, fallback: str) -> str:
    title = re.search(r"""^[ \t]*(?:APP_TITLE|(?:self\.)?page\.title)[ \t]*=[ \t]*(['"])(.+?)\1[ \t]*(?:#.*)?$""",
                      source, re.M)
    return (title[2].strip() if title else "") or fallback


def app_products(root: Path, name: str, metadata: str) -> list[Product]:
    declared = setting(metadata, "app")
    if declared:
        return [Product("App", declared, evidence=".grip.yml")]

    schemes = []
    for project in sorted(root.glob("*.xcodeproj")):
        shared = local_path(root, f"{project.name}/xcshareddata/xcschemes")
        if shared and shared.is_dir():
            for scheme in sorted(shared.glob("*.xcscheme")):
                content = read(root, scheme.relative_to(root).as_posix())
                if re.search(r'BuildableName\s*=\s*"[^"]+\.app"', content):
                    schemes.append(Product("App", scheme.stem, evidence=f"{project.name} shared scheme"))
    if schemes:
        return schemes

    for filename in ("main.py", "app.py", "streamlit_app.py", "src/main.py", "src/app.py"):
        source = read(root, filename)
        for module, kind in (("flet", "Flet"), ("streamlit", "Streamlit"), ("tkinter", "Tkinter")):
            if re.search(rf"^\s*(?:import {module}\b|from {module}\b)", source, re.M):
                return [Product("App", python_app_name(source, name), evidence=f"{filename}; {kind}")]

    pyproject = read(root, "pyproject.toml")
    scripts = re.search(r"^\[project\.scripts\][ \t]*\n([^\[]*)", pyproject, re.M)
    if scripts:
        commands = re.findall(r"^([-\w]+)\s*=", scripts[1], re.M)
        return [Product("App", command, evidence="pyproject.toml; CLI entry point") for command in commands]
    return []


def git(root: Path, *args: str) -> str | None:
    try:
        return subprocess.run(
            ["git", "--no-optional-locks", "-C", str(root), *args],
            capture_output=True, text=True, timeout=10, check=True,
            env={**os.environ, "LC_ALL": "C"}, errors="replace",
        ).stdout.rstrip("\n")
    except (OSError, subprocess.SubprocessError):
        return None


def remote_address(address: str) -> str:
    if re.match(r"^[\w+-]+::", address):
        return "custom transport (address omitted)"
    if "://" not in address:
        return address or "no URL configured"
    try:
        parts = urlsplit(address)
        host = parts.netloc.rsplit("@", 1)[-1]
        if parts.scheme == "ssh" and parts.username == "git":
            host = f"git@{host}"
        return urlunsplit((parts.scheme, host, parts.path, "", ""))
    except ValueError:
        return "invalid URL (address omitted)"


def inspect_remotes(root: Path, project: Project) -> None:
    result = git(root, "remote", "-v")
    if result is None:
        project.remotes = "Unavailable"
        return
    endpoints: dict[tuple[str, str], set[str]] = defaultdict(set)
    origin = ""
    for line in result.splitlines():
        name, _, details = line.partition("\t")
        if match := re.fullmatch(r"(.*) \((fetch|push)\)", details):
            raw_address, role = match.groups()
            address = remote_address(raw_address)
            endpoints[name, address].add(role)
            if name == "origin" and role == "fetch" and not origin:
                origin = address
        elif line.endswith("\t"):
            endpoints[name, "no URL configured"] = set()
    project.remotes = "; ".join(
        f"{name}: {address}" + (f" ({'/'.join(sorted(roles))})" if roles else "")
        for (name, address), roles in endpoints.items()
    ) or "None configured"
    match = re.fullmatch(r"(?:https?://github\.com/|git@github\.com:|ssh://(?:git@)?github\.com/)"
                         r"([\w.-]+/[\w.-]+?)(?:\.git)?/?", origin, re.I)
    if match:
        project.repo = match[1]


def file_date(root: Path) -> datetime | None:
    latest = None
    for directory, dirs, files in os.walk(root):
        dirs[:] = [name for name in dirs if not name.startswith(".") and name not in SKIP_DIRS]
        for name in files:
            if name.startswith("."):
                continue
            path = Path(directory) / name
            try:
                if not path.is_symlink() and path.is_file():
                    timestamp = path.stat().st_mtime
                    latest = timestamp if latest is None else max(latest, timestamp)
            except OSError:
                continue
    return datetime.fromtimestamp(latest, timezone.utc) if latest is not None else None


def inspect(root: Path, path: str) -> Project:
    project = Project(path)
    if root.is_symlink():
        project.note = "Symbolic link; target not inspected"
        project.remotes = "Not inspected"
        return project
    if (root / ".git").exists():
        stamp = git(root, "log", "-1", "--format=%cI", "HEAD")
        if stamp:
            project.updated = datetime.fromisoformat(stamp)
            project.date_source = "Git HEAD commit"
        if git(root, "status", "--porcelain", "--untracked-files=no"):
            project.note = "Tracked edits not included in commit date"
        inspect_remotes(root, project)
    if project.updated is None:
        project.updated = file_date(root)
        project.date_source = "File mtime"
    metadata = read(root, ".grip.yml")
    readme = next((text for filename in ("README.md", "readme.md", "README", "README.rst")
                   if (text := read(root, filename))), "")
    name = setting(metadata, "display_name") or root.name
    project.products = site_products(root, name, metadata, readme) + app_products(root, name, metadata)
    if not project.products:
        project.note = "; ".join(filter(None, ("No product detected", project.note)))
    return project


def scan(root: Path, on_progress: Callable[[str], None] | None = None) -> list[Project]:
    projects = []
    for directory in (root, root / ARCHIVE):
        if directory.is_symlink() or not directory.is_dir():
            continue
        for entry in sorted(directory.iterdir(), key=lambda path: path.name.casefold()):
            if entry.name.startswith(".") or (not entry.is_symlink() and not entry.is_dir()):
                continue
            relative = entry.relative_to(root).as_posix()
            if on_progress is not None:
                on_progress(relative)
            projects.append(inspect(entry, relative))
    return projects


def cell(text: str) -> str:
    text = html.escape(" ".join(text.split()), quote=False)
    return re.sub(r"([\\|`*_\[\]])", r"\\\1", text)


def updated(project: Project) -> str:
    if project.updated is None:
        return "Unknown"
    stamp = project.updated.astimezone(CENTRAL).strftime("%Y-%m-%d %H:%M:%S %Z")
    return f"{stamp} ({project.date_source})"


def render(projects: list[Project]) -> str:
    now = datetime.now(CENTRAL).strftime("%Y-%m-%d %H:%M:%S %Z")
    groups: dict[tuple[str, str], dict[str, Project]] = defaultdict(dict)
    labels = {}
    for project in projects:
        for product in project.products:
            if key := product.key:
                groups[key][project.path] = project
                labels.setdefault(key, product.url or product.name)
        if project.repo:
            key = "GitHub origin", project.repo.casefold()
            groups[key][project.path] = project
            labels.setdefault(key, project.repo)

    lines = [
        "# GitHub Product Inventory", "", f"Generated: {now} · {len(projects)} workspace entries · GRIP v{cell(get_version())}", "",
        "Website evidence is local: a configured or documented URL is not proof that the site is live "
        "or that this checkout deploys it. No URLs were contacted.",
        "Updates use the local Git HEAD committer date (not push time or uncommitted edits), "
        "or the newest visible file timestamp when there is no commit. Symbolic links are not followed.", "",
        "## Shared products and checkouts", "",
        "Projects are ordered newest first within each group. Matching URLs, app names, or GitHub origins "
        "are leads for finding replacements, not proof of which project is deployed.", "",
        "| Match | Product or origin | Project | Last updated | Recency |",
        "| --- | --- | --- | --- | --- |",
    ]
    duplicate_count = 0
    for key, matches in sorted(groups.items()):
        if len(matches) < 2:
            continue
        duplicate_count += 1
        oldest = datetime.min.replace(tzinfo=timezone.utc)
        ordered = sorted(matches.values(), key=lambda p: p.updated or oldest, reverse=True)
        newest = ordered[0].updated
        tied = newest is not None and sum(p.updated == newest for p in ordered) > 1
        for project in ordered:
            if project.updated is None:
                recency = "Unknown"
            elif project.updated == newest:
                recency = "Tied for newest" if tied else "Newest"
            else:
                recency = "Older"
            lines.append(f"| {key[0]} | {cell(labels[key])} | {cell(project.path)} | {updated(project)} | {recency} |")
    if not duplicate_count:
        del lines[-2:]
        lines.append("No shared products or checkouts detected.")
    lines.extend([
        "", "## All workspace entries", "",
        "| Project | Type | Product | Website URL | Evidence / notes | Last updated | Git remotes |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ])
    for project in projects:
        for product in project.products or [Product("", "")]:
            values = (project.path, product.kind, product.name, product.url,
                      "; ".join(filter(None, (product.evidence, project.note))), updated(project), project.remotes)
            lines.append("| " + " | ".join(cell(value) or "—" for value in values) + " |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"GRIP v{get_version()}")
    parser.add_argument("--scan-dir", type=Path, default=Path.home() / "GitHub")
    parser.add_argument("-o", "--output", type=Path, default=Path(__file__).with_name(OUTPUT))
    parser.add_argument("--progress", action="store_true", help="Print each project as it is scanned")
    args = parser.parse_args()
    if not args.scan_dir.is_dir():
        parser.error(f"Scan directory does not exist: {args.scan_dir}")
    on_progress = (lambda path: print(f"Scanning: {path}", flush=True)) if args.progress else None
    projects = scan(args.scan_dir, on_progress=on_progress)
    args.output.write_text(render(projects), encoding="utf-8")
    print(f"Wrote {len(projects)} workspace entries to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
