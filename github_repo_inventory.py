#!/usr/bin/env python3

"""Build a GitHub repository inventory ordered by most recent git activity.

This script is generic and can be reused for any GitHub user or organization.
It can:
1. Fetch all repositories for the target account.
2. Sort them by pushed_at descending.
3. Write Markdown and print-friendly HTML inventory files locally.
4. Optionally publish the Markdown inventory as a gist.

Authentication:
- Preferred: set GITHUB_TOKEN or GH_TOKEN.
- Fallback: use `gh auth token` if GitHub CLI is installed and authenticated.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, List, Optional, Union
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


API_ROOT = "https://api.github.com"
CENTRAL = ZoneInfo("America/Chicago")


@dataclass
class RepoRecord:
    name: str
    full_name: str
    html_url: str
    description: str
    visibility: str
    private: bool
    archived: bool
    fork: bool
    default_branch: str
    language: str
    pushed_at: str
    updated_at: str
    created_at: str
    size_kb: int


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a GitHub repository inventory sorted by most recent git activity."
    )
    parser.add_argument("owner", help="GitHub user or organization name")
    parser.add_argument(
        "--output-dir",
        default=".",
        help="Directory for the generated inventory file (default: current directory)",
    )
    parser.add_argument(
        "--filename",
        default=None,
        help="Override the output filename",
    )
    parser.add_argument(
        "--publish-inventory-gist",
        action="store_true",
        help="Publish the generated inventory file as a gist using GitHub CLI",
    )
    parser.add_argument(
        "--inventory-gist-description",
        default=None,
        help="Description to use when publishing the inventory gist",
    )
    parser.add_argument(
        "--public-gist",
        action="store_true",
        help="Publish the inventory gist publicly instead of secret",
    )
    return parser.parse_args()


def get_token() -> Optional[str]:
    for env_var in ("GITHUB_TOKEN", "GH_TOKEN"):
        token = os.environ.get(env_var)
        if token:
            return token

    gh_path = shutil_which("gh")
    if not gh_path:
        return None

    try:
        result = subprocess.run(
            [gh_path, "auth", "token"],
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None

    token = result.stdout.strip()
    return token or None


def shutil_which(command: str) -> Optional[str]:
    for path_entry in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(path_entry) / command
        if candidate.exists() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def api_request(path: str, token: Optional[str], query: Optional[dict] = None) -> Union[dict, list]:
    url = f"{API_ROOT}{path}"
    if query:
        url = f"{url}?{urlencode(query)}"

    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "github-repo-inventory-script",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    request = Request(url, headers=headers)

    try:
        with urlopen(request) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        payload = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub API error {error.code} for {url}: {payload}") from error
    except URLError as error:
        raise RuntimeError(f"Network error for {url}: {error}") from error


def detect_owner_type(owner: str, token: Optional[str]) -> str:
    result = api_request(f"/users/{owner}", token)
    owner_type = result.get("type", "")
    if owner_type == "Organization":
        return "org"
    if owner_type == "User":
        return "user"
    raise RuntimeError(f"Could not determine whether {owner} is a GitHub user or organization.")


def fetch_repositories(owner: str, token: Optional[str]) -> List[RepoRecord]:
    owner_type = detect_owner_type(owner, token)
    endpoint = f"/orgs/{owner}/repos" if owner_type == "org" else f"/users/{owner}/repos"

    repos: List[dict] = []
    page = 1

    while True:
        batch = api_request(
            endpoint,
            token,
            query={
                "sort": "pushed",
                "direction": "desc",
                "per_page": 100,
                "page": page,
                "type": "all",
            },
        )
        if not isinstance(batch, list):
            raise RuntimeError("Unexpected GitHub API response while fetching repositories.")
        if not batch:
            break

        repos.extend(batch)
        page += 1

    records = [
        RepoRecord(
            name=repo["name"],
            full_name=repo["full_name"],
            html_url=repo["html_url"],
            description=repo.get("description") or "",
            visibility=repo.get("visibility") or ("private" if repo.get("private") else "public"),
            private=bool(repo.get("private")),
            archived=bool(repo.get("archived")),
            fork=bool(repo.get("fork")),
            default_branch=repo.get("default_branch") or "",
            language=repo.get("language") or "",
            pushed_at=repo.get("pushed_at") or "",
            updated_at=repo.get("updated_at") or "",
            created_at=repo.get("created_at") or "",
            size_kb=int(repo.get("size") or 0),
        )
        for repo in repos
    ]

    records.sort(key=lambda repo: repo.pushed_at or "", reverse=True)
    return records


def format_timestamp(value: str) -> str:
    if not value:
        return ""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    return parsed.astimezone(CENTRAL).strftime("%Y-%m-%d %H:%M %Z")


def build_markdown(owner: str, repos: Iterable[RepoRecord]) -> str:
    generated_at = datetime.now(CENTRAL).strftime("%Y-%m-%d %H:%M %Z")
    rows = list(repos)

    lines = [
        f"# {owner} Repository Inventory",
        "",
        f"Generated: {generated_at}",
        f"Total repositories: {len(rows)}",
        "Ordered by most recent git activity (`pushed_at`, descending).",
        "",
        "| # | Repository | Visibility | Archived | Fork | Default Branch | Language | Last Push | Updated | Description |",
        "|---:|---|---|---|---|---|---|---|---|---|",
    ]

    for index, repo in enumerate(rows, start=1):
        description = repo.description.replace("|", "\\|").replace("\n", " ").strip()
        lines.append(
            "| {index} | [{name}]({url}) | {visibility} | {archived} | {fork} | {default_branch} | {language} | {last_push} | {updated} | {description} |".format(
                index=index,
                name=repo.name,
                url=repo.html_url,
                visibility=repo.visibility,
                archived="yes" if repo.archived else "no",
                fork="yes" if repo.fork else "no",
                default_branch=repo.default_branch or "",
                language=repo.language or "",
                last_push=format_timestamp(repo.pushed_at),
                updated=format_timestamp(repo.updated_at),
                description=description,
            )
        )

    return "\n".join(lines) + "\n"


def build_print_html(owner: str, repos: Iterable[RepoRecord]) -> str:
        generated_at = datetime.now(CENTRAL).strftime("%Y-%m-%d %H:%M %Z")
        rows = list(repos)

        body_rows = []
        for index, repo in enumerate(rows, start=1):
                meta = " / ".join(
                        value
                        for value in [
                                repo.visibility,
                                "archived" if repo.archived else "active",
                                "fork" if repo.fork else "source",
                                repo.default_branch or "",
                                repo.language or "",
                        ]
                        if value
                )
                description = html.escape((repo.description or "").replace("\n", " ").strip())
                repo_name = html.escape(repo.name)
                repo_url = html.escape(repo.html_url)
                updated = html.escape(format_timestamp(repo.updated_at))
                meta_text = html.escape(meta)

                body_rows.append(
                        """
                        <tr>
                            <td class="col-index">{index}</td>
                            <td class="col-repo"><a href="{repo_url}">{repo_name}</a></td>
                            <td class="col-updated">{updated}</td>
                            <td class="col-details">
                                <div class="meta">{meta_text}</div>
                                <div class="description">{description}</div>
                            </td>
                        </tr>
                        """.format(
                                index=index,
                                repo_url=repo_url,
                                repo_name=repo_name,
                                updated=updated,
                                meta_text=meta_text,
                                description=description,
                        ).strip()
                )

        return """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <title>{owner} Repository Inventory</title>
    <style>
        @page {{
            size: landscape;
            margin: 0.45in;
        }}

        * {{
            box-sizing: border-box;
        }}

        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
            font-size: 10px;
            line-height: 1.25;
            color: #111827;
            margin: 0;
            background: #ffffff;
        }}

        h1 {{
            font-size: 20px;
            margin: 0 0 6px 0;
        }}

        .summary {{
            margin-bottom: 12px;
            font-size: 10px;
            color: #374151;
        }}

        .summary div {{
            margin: 2px 0;
        }}

        table {{
            width: 100%;
            border-collapse: collapse;
            table-layout: fixed;
        }}

        thead {{
            display: table-header-group;
        }}

        tr {{
            page-break-inside: avoid;
        }}

        th,
        td {{
            border: 1px solid #d1d5db;
            padding: 5px 6px;
            vertical-align: top;
            word-wrap: break-word;
            overflow-wrap: anywhere;
        }}

        th {{
            background: #e5e7eb;
            text-align: left;
            font-size: 9px;
            letter-spacing: 0.02em;
            text-transform: uppercase;
        }}

        tbody tr:nth-child(even) {{
            background: #f9fafb;
        }}

        a {{
            color: #0f766e;
            text-decoration: none;
            font-weight: 600;
        }}

        .col-index {{ width: 4%; text-align: right; }}
        .col-repo {{ width: 26%; }}
        .col-updated {{ width: 14%; }}
        .col-details {{ width: 56%; }}

        .meta {{
            color: #4b5563;
            font-size: 9px;
            margin-bottom: 3px;
        }}

        .description {{
            color: #111827;
        }}
    </style>
</head>
<body>
    <h1>{owner} Repository Inventory</h1>
    <div class="summary">
        <div>Generated: {generated_at}</div>
        <div>Total repositories: {total}</div>
        <div>Ordered by most recent git activity (pushed_at descending).</div>
        <div>Print recommendation: Save or print as PDF in landscape mode.</div>
    </div>
    <table>
        <thead>
            <tr>
                <th class="col-index">#</th>
                <th class="col-repo">Repository</th>
                <th class="col-updated">Updated</th>
                <th class="col-details">Details</th>
            </tr>
        </thead>
        <tbody>
            {body_rows}
        </tbody>
    </table>
</body>
</html>
""".format(
                owner=html.escape(owner),
                generated_at=html.escape(generated_at),
                total=len(rows),
                body_rows="\n      ".join(body_rows),
        )


def publish_gist(file_path: Path, description: str, public: bool) -> str:
    gh_path = shutil_which("gh")
    if not gh_path:
        raise RuntimeError("GitHub CLI (`gh`) is required to publish gists.")

    command = [gh_path, "gist", "create", str(file_path), "--desc", description]
    if public:
        command.append("--public")

    try:
        result = subprocess.run(command, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as error:
        raise RuntimeError(error.stderr.strip() or "Failed to publish gist.") from error

    return result.stdout.strip()


def main() -> int:
    args = parse_args()
    token = get_token()
    output_dir = Path(args.output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    output_filename = args.filename or f"{args.owner}-Repository-Inventory.md"
    output_path = output_dir / output_filename
    html_output_path = output_dir / f"{output_path.stem}-Print.html"

    repos = fetch_repositories(args.owner, token)
    markdown = build_markdown(args.owner, repos)
    print_html = build_print_html(args.owner, repos)
    output_path.write_text(markdown, encoding="utf-8")
    html_output_path.write_text(print_html, encoding="utf-8")

    print(f"Inventory written to {output_path}")
    print(f"Print-friendly HTML written to {html_output_path}")

    if args.publish_inventory_gist:
        gist_description = (
            args.inventory_gist_description
            or f"{args.owner} Repository Inventory"
        )
        gist_url = publish_gist(output_path, gist_description, args.public_gist)
        print(f"Inventory gist: {gist_url}")

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as error:
        print(f"Error: {error}", file=sys.stderr)
        raise SystemExit(1)