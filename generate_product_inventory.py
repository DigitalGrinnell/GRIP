#!/usr/bin/env python3
"""Inventory products from the local workspace without contacting their hosts."""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import stat
import subprocess
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from grip_version import get_version


ARCHIVE = ".out-of-the-way"
METADATA_FILE = "GRIP.yml"
OUTPUT = "GitHub-Product-Inventory.md"
CENTRAL = ZoneInfo("America/Chicago")
HUGO_CONFIGS = (
    "hugo.toml", "hugo.yaml", "hugo.yml", "config.toml", "config.yaml", "config.yml",
    "config/_default/hugo.toml", "config/_default/hugo.yaml", "config/_default/hugo.yml",
    "config/_default/config.toml", "config/_default/config.yaml", "config/_default/config.yml",
)
SKIP_DIRS = {"node_modules", "vendor", "__pycache__", "public", "dist", "build"}
URL_PATTERN = r"""https?://[^\s<>"'`|)\]]+"""
ACRONYM_RE = re.compile(r"^[A-Z]{2,10}$")
CONNECTORS = {"and", "of", "for", "the", "a", "an", "in", "to", "with"}
FULL_NAME_OVERRIDES: dict[str, str] = {}
PURPOSES = ("app", "r&d", "website", "hybrid")
POSTER_FIELDS = ("Project", "Display name", "Banner", "Description", "Homepage", "Status", "Purpose", "Poster")
EDITABLE_FIELDS = {
    "Display name": "display_name",
    "Banner": "banner",
    "Description": "description",
    "Homepage": "homepage",
    "Status": "status",
    "Purpose": "purpose",
}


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
    display_name: str = ""
    banner: str = ""
    description: str = ""
    homepage: str = ""
    status: str = ""
    purpose: str = ""
    poster: bool = False
    declared_fields: set[str] = field(default_factory=set)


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
    double_quoted = re.match(r'^("(?:[^"\\]|\\.)*")(?:\s*(?:#.*)?)$', value)
    if double_quoted:
        try:
            decoded = json.loads(double_quoted[1])
        except json.JSONDecodeError:
            pass
        else:
            return decoded
    quoted = re.match(r"""^(['"])(.*?)\1(?:\s*(?:#.*)?)$""", value)
    return quoted[2] if quoted else re.split(r"\s+#", value, maxsplit=1)[0].strip()


def editable_project_path(root: Path, relative: str) -> Path:
    parts = Path(relative).parts
    if (not parts or len(parts) > 2 or any(part in {".", ".."} for part in parts)
            or Path(relative).is_absolute()
            or (len(parts) == 2 and parts[0] != ARCHIVE)
            or parts[-1].startswith(".")):
        raise ValueError(f"Invalid project path: {relative}")
    path = root
    for part in parts:
        path /= part
        if path.is_symlink() or not path.is_dir():
            raise ValueError(f"Project is missing or is a symbolic link: {relative}")
    return path


def save_metadata_field(root: Path, relative: str, field_name: str, value: str) -> None:
    save_metadata_fields(root, relative, {field_name: value})


def validate_purpose(value: str) -> None:
    if value and value not in PURPOSES:
        raise ValueError(f"Invalid purpose {value!r}; choose {', '.join(PURPOSES)}, or leave empty.")


def save_metadata_fields(root: Path, relative: str, values: dict[str, str]) -> None:
    if not values:
        raise ValueError("Choose at least one metadata field to save.")
    for field_name, value in values.items():
        if field_name not in EDITABLE_FIELDS.values():
            raise ValueError(f"Unsupported metadata field: {field_name}")
        if any(char in value for char in "\r\n\0"):
            raise ValueError("Metadata values must be single-line text.")
        if field_name == "homepage" and value and not website_url(value):
            raise ValueError("Homepage must be a valid public HTTP(S) URL without credentials.")
        if field_name == "purpose":
            validate_purpose(value)
    project = editable_project_path(root, relative)
    target = project / METADATA_FILE
    if target.is_symlink():
        raise ValueError(f"Metadata file is a symbolic link: {target}")
    try:
        descriptor = os.open(target, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        content = ""
        original = None
    else:
        with os.fdopen(descriptor, encoding="utf-8", newline="") as file:
            original = os.fstat(file.fileno())
            if not stat.S_ISREG(original.st_mode):
                raise ValueError(f"Not a regular metadata file: {target}")
            content = file.read()

    for field_name, value in values.items():
        pattern = re.compile(rf"^{re.escape(field_name)}[ \t]*[:=][ \t]*(.*)$", re.I | re.M)
        matches = list(pattern.finditer(content))
        if len(matches) > 1:
            raise ValueError(f"Duplicate {field_name} settings in {target}; resolve them before saving.")
        encoded = json.dumps(value, ensure_ascii=False)
        if matches:
            match = matches[0]
            old_value = match.group(1).removesuffix("\r")
            if re.match(r"^[|>]", old_value.strip()):
                raise ValueError(f"Cannot safely replace multiline {field_name} in {target}.")
            if old_value.lstrip().startswith(("'", '"')):
                comment = re.match(r"""^\s*(?:"(?:[^"\\]|\\.)*"|'(?:[^']|'')*')(\s+#.*)$""", old_value)
            else:
                comment = re.search(r"(\s+#.*)$", old_value)
            suffix = comment.group(1) if comment else ""
            replacement = f"{field_name}: {encoded}{suffix}" + ("\r" if match.group(0).endswith("\r") else "")
            content = content[:match.start()] + replacement + content[match.end():]
        else:
            newline = "\r\n" if "\r\n" in content else "\n"
            if content and not content.endswith("\n"):
                content += newline
            content += f"{field_name}: {encoded}{newline}"

    if len(content.encode("utf-8")) > 131072:
        raise ValueError(f"{target} would exceed the inventory reader's 128 KiB limit.")
    fd, temporary = tempfile.mkstemp(prefix=".grip-", suffix=".tmp", dir=project)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as file:
            if original is not None:
                if hasattr(os, "fchmod"):
                    os.fchmod(file.fileno(), stat.S_IMODE(original.st_mode))
                else:
                    os.chmod(temporary, stat.S_IMODE(original.st_mode))
            file.write(content)
        try:
            current = target.lstat()
        except FileNotFoundError:
            current = None
        if ((original is None) != (current is None)
                or (original is not None and current is not None
                    and (original.st_ino, original.st_mtime_ns, original.st_size)
                    != (current.st_ino, current.st_mtime_ns, current.st_size))):
            raise RuntimeError(f"{target} changed while saving; reload and try again.")
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _acrostic(words: list[str], acronym: str) -> str:
    for start in range(len(words)):
        index = start
        taken: list[str] | None = []
        for letter in acronym:
            while taken and index < len(words) and words[index].lower() in CONNECTORS:
                taken.append(words[index])
                index += 1
            if index < len(words) and words[index][0].isupper() and words[index][0] == letter:
                taken.append(words[index])
                index += 1
            else:
                taken = None
                break
        if taken:
            return " ".join(taken)
    return ""


def extract_full_name(acronym: str, text: str, *, validate: bool = True) -> str:
    acro = re.escape(acronym)
    candidates = []
    pattern = rf"{acro}\s*(?::|\s[-–—])\s*(.+?)(?:\s+[-–—]\s+|[.;:(\"\n]|$)"
    candidates.extend(match.group(1).strip() for match in re.finditer(pattern, text))
    candidates.extend(match.group(1).strip() for match in re.finditer(
        rf"((?:[A-Z][\w'-]*[ \t]+)+)\({acro}\)", text
    ))
    for match in re.finditer(rf"{acro}\s*\(([^)]{{3,}})\)", text):
        candidate = match.group(1).strip()
        if _acrostic(re.findall(r"[A-Za-z][\w'-]*", candidate), acronym):
            candidates.append(candidate)
    match = re.search(rf"{acro}\s+stands\s+for\s+([^,.;\n]+)", text, re.IGNORECASE)
    if match:
        candidates.append(match.group(1).strip())
    candidates.append(_acrostic(re.findall(r"[A-Za-z][\w'-]*", text), acronym))
    for candidate in candidates:
        if candidate and (not validate or _acrostic(
            re.findall(r"[A-Za-z][\w'-]*", candidate), acronym
        )):
            return candidate
    return ""


def first_paragraph(readme_text: str) -> str:
    lines = readme_text.splitlines()
    if lines and lines[0].strip() == "---":
        for index in range(1, len(lines)):
            if lines[index].strip() == "---":
                lines = lines[index + 1:]
                break
    paragraph: list[str] = []
    for line in lines:
        stripped = re.sub(r"<[^>]+>", "", line)
        stripped = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", stripped)
        stripped = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", stripped)
        stripped = stripped.replace("**", "").replace("`", "").strip()
        if not stripped or stripped.startswith(("#", "```", "---", "|", ">")):
            if paragraph:
                break
            continue
        paragraph.append(stripped)
    return " ".join(paragraph)


def trim_description(acronym: str, full_name: str, description: str) -> str:
    if full_name:
        acro = re.escape(acronym)
        name = re.escape(full_name)
        patterns = (
            rf"^(?:{acro}\s*(?:[-–—:]\s*|is\s+|stands\s+for\s+)?)?(?:[Tt]he\s+)?"
            rf"{name}\s*(?:\({acro}\)\s*)?(?:is\s+)?[\s.,:–—-]*",
            rf"^{acro}\s*\(\s*{name}\s*\)[\s,:–—-]*(?:is\s+)?",
        )
        for pattern in patterns:
            trimmed = re.sub(pattern, "", description, count=1)
            if trimmed != description:
                return (trimmed[0].upper() + trimmed[1:]) if trimmed else ""
    return description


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
    if homepage := setting(metadata, "homepage"):
        add(homepage, METADATA_FILE + (f"; declared {status}" if status else ""))
        return list(sites.values())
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
                       if site.url == documented or site.evidence.startswith(METADATA_FILE)}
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


def app_products(root: Path, name: str, declared_name: str) -> list[Product]:
    schemes = []
    for project in sorted(root.glob("*.xcodeproj")):
        shared = local_path(root, f"{project.name}/xcshareddata/xcschemes")
        if shared and shared.is_dir():
            for scheme in sorted(shared.glob("*.xcscheme")):
                content = read(root, scheme.relative_to(root).as_posix())
                if re.search(r'BuildableName\s*=\s*"[^"]+\.app"', content):
                    schemes.append(Product("App", declared_name or scheme.stem,
                                           evidence=f"{project.name} shared scheme"))
    if schemes:
        return schemes

    gui_files = sorted(path.name for path in root.glob("*_gui.py"))
    for filename in ("main.py", "app.py", "streamlit_app.py", "src/main.py", "src/app.py", *gui_files):
        source = read(root, filename)
        for module, kind in (("flet", "Flet"), ("streamlit", "Streamlit"), ("tkinter", "Tkinter")):
            if re.search(rf"^\s*(?:import {module}\b|from {module}\b)", source, re.M):
                return [Product("App", declared_name or python_app_name(source, name),
                                evidence=f"{filename}; {kind}")]

    pyproject = read(root, "pyproject.toml")
    scripts = re.search(r"^\[project\.scripts\][ \t]*\n([^\[]*)", pyproject, re.M)
    if scripts:
        commands = re.findall(r"^([-\w]+)\s*=", scripts[1], re.M)
        return [Product("App", declared_name or command, evidence="pyproject.toml; CLI entry point")
                for command in commands]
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
    metadata = read(root, METADATA_FILE)
    readme = next((text for filename in
                   ("README.md", "readme.md", "README.markdown", "README.txt", "README", "README.rst")
                   if (text := read(root, filename))), "")
    declared_name = setting(metadata, "display_name")
    declared_banner = setting(metadata, "banner")
    declared_homepage = setting(metadata, "homepage")
    excerpt = "\n".join(readme.splitlines()[:60])
    project.display_name = (declared_name or FULL_NAME_OVERRIDES.get(root.name, "")
                            or extract_full_name(root.name, excerpt))
    project.banner = declared_banner or root.name
    description = setting(metadata, "description")
    project.description = description or trim_description(
        root.name, project.display_name, first_paragraph(excerpt)
    )
    project.status = setting(metadata, "status")
    project.purpose = setting(metadata, "purpose")
    validate_purpose(project.purpose)
    project.poster = "/" not in path and bool(ACRONYM_RE.fullmatch(root.name)) and (root / ".git").exists()
    name = project.display_name or root.name
    sites = site_products(root, name, metadata, readme)
    project.homepage = next((site.url for site in sites if site.url), "")
    project.declared_fields = {
        label for label, declared in (
            ("Display name", declared_name), ("Banner", declared_banner),
            ("Description", description),
            ("Homepage", website_url(declared_homepage) if declared_homepage else ""),
            ("Status", project.status),
            ("Purpose", project.purpose),
        ) if declared
    }
    project.products = sites + app_products(root, name, project.display_name)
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


def read_project_fields(path: Path) -> list[dict[str, str]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    heading = "## Project metadata"
    if lines.count(heading) != 1:
        raise ValueError(f"{path}: expected one {heading} section; regenerate the inventory")
    index = lines.index(heading) + 1
    while index < len(lines) and not lines[index].strip():
        index += 1
    for fields in (POSTER_FIELDS, tuple(field for field in POSTER_FIELDS if field != "Purpose")):
        header = "| " + " | ".join(fields) + " |"
        separator = "| " + " | ".join("---" for _ in fields) + " |"
        if lines[index:index + 2] == [header, separator]:
            break
    else:
        raise ValueError(f"{path}: invalid project metadata table; regenerate the inventory")

    projects = []
    seen = set()
    row_index = index + 2
    while row_index < len(lines) and lines[row_index].startswith("|"):
        line = lines[row_index]
        row_index += 1
        if not line.endswith("|"):
            raise ValueError(f"{path}: malformed project metadata row")
        cells = []
        current = ""
        escaped = False
        for char in line[1:-1]:
            if escaped:
                current += char
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == "|":
                cells.append(html.unescape(current.strip()))
                current = ""
            else:
                current += char
        if escaped:
            raise ValueError(f"{path}: malformed project metadata escape")
        cells.append(html.unescape(current.strip()))
        if len(cells) != len(fields) or cells[-1] not in {"Yes", "No"}:
            raise ValueError(f"{path}: invalid project metadata row")
        project = dict(zip(fields, cells))
        project.setdefault("Purpose", "")
        validate_purpose(project["Purpose"])
        if not project["Project"] or project["Project"] in seen:
            raise ValueError(f"{path}: missing or duplicate project in metadata")
        if project["Poster"] == "Yes" and not project["Banner"]:
            raise ValueError(f"{path}: poster-eligible project is missing its banner")
        seen.add(project["Project"])
        projects.append(project)
    while row_index < len(lines) and not lines[row_index].strip():
        row_index += 1
    if row_index == len(lines) or lines[row_index] != "## Shared products and checkouts":
        raise ValueError(f"{path}: incomplete project metadata table; regenerate the inventory")
    return projects


def read_poster_fields(path: Path) -> list[dict[str, str]]:
    return [project for project in read_project_fields(path) if project["Poster"] == "Yes"]


def read_metadata_sources(path: Path) -> dict[str, dict[str, str]]:
    prefix = "<!-- GRIP metadata sources: "
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith(prefix)]
    if len(lines) != 1 or not lines[0].endswith(" -->"):
        raise ValueError("Inventory has no valid metadata sources; regenerate it before editing.")
    try:
        sources = json.loads(lines[0][len(prefix):-4])
    except json.JSONDecodeError as error:
        raise ValueError("Invalid metadata sources; regenerate the inventory.") from error
    if not isinstance(sources, dict) or any(
        not isinstance(name, str) or not name or not isinstance(fields, dict)
        or any(label not in EDITABLE_FIELDS or not isinstance(value, str)
               for label, value in fields.items())
        for name, fields in sources.items()
    ):
        raise ValueError("Invalid metadata sources; regenerate the inventory.")
    return sources


def read_inventory_root(path: Path) -> Path:
    roots = [line.removeprefix("Scan root: ") for line in path.read_text(encoding="utf-8").splitlines()
             if line.startswith("Scan root: ")]
    if len(roots) != 1:
        raise ValueError("Inventory has no unique scan root; regenerate it before editing.")
    try:
        root = json.loads(roots[0])
    except json.JSONDecodeError as error:
        raise ValueError("Invalid inventory scan root; regenerate the inventory.") from error
    if not isinstance(root, str) or not Path(root).is_absolute():
        raise ValueError("Invalid inventory scan root; regenerate the inventory.")
    return Path(root)


def updated(project: Project) -> str:
    if project.updated is None:
        return "Unknown"
    stamp = project.updated.astimezone(CENTRAL).strftime("%Y-%m-%d %H:%M:%S %Z")
    return f"{stamp} ({project.date_source})"


def render(projects: list[Project], scan_root: Path | None = None) -> str:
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
        "## Project metadata", "",
        "| " + " | ".join(POSTER_FIELDS) + " |",
        "| " + " | ".join("---" for _ in POSTER_FIELDS) + " |",
    ]
    if scan_root is not None:
        lines[4:4] = [f"Scan root: {json.dumps(str(scan_root.resolve()), ensure_ascii=True)}", ""]
    sources = {}
    for project in projects:
        values = {
            "Display name": project.display_name, "Banner": project.banner,
            "Description": project.description, "Homepage": project.homepage, "Status": project.status,
            "Purpose": project.purpose,
        }
        if project.declared_fields:
            sources[project.path] = {
                name: " ".join(values[name].split()) for name in EDITABLE_FIELDS
                if name in project.declared_fields
            }
    encoded_sources = json.dumps(sources, ensure_ascii=True).replace("--", "\\u002d\\u002d")
    lines[4:4] = [f"<!-- GRIP metadata sources: {encoded_sources} -->", ""]
    for project in projects:
        values = (project.path, project.display_name, project.banner, project.description,
                  project.homepage, project.status, project.purpose, "Yes" if project.poster else "No")
        lines.append("| " + " | ".join(cell(value) for value in values) + " |")
    lines.extend([
        "", "## Shared products and checkouts", "",
        "Projects are ordered newest first within each group. Matching URLs, app names, or GitHub origins "
        "are leads for finding replacements, not proof of which project is deployed.", "",
        "| Match | Product or origin | Project | Last updated | Recency |",
        "| --- | --- | --- | --- | --- |",
    ])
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
    args.output.write_text(render(projects, args.scan_dir), encoding="utf-8")
    print(f"Wrote {len(projects)} workspace entries to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
