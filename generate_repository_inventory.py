#!/usr/bin/env python3
"""Generate a print-ready HTML inventory of GitHub repositories."""

from __future__ import annotations

import argparse
import html
import json
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo


API_ROOT = "https://api.github.com"
CENTRAL = ZoneInfo("America/Chicago")
DEFAULT_OUTPUT = "DigitalGrinnell-Repository-Inventory-Print.html"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Create a print-ready HTML inventory of repositories accessible to "
            "the account authenticated by GitHub CLI."
        )
    )
    parser.add_argument("-o", "--output", type=Path, default=Path(DEFAULT_OUTPUT))
    parser.add_argument(
        "--owner",
        action="append",
        default=[],
        help="Include only this owner (repeatable, case-insensitive).",
    )
    parser.add_argument(
        "--title", default="DigitalGrinnell Repository Inventory"
    )
    return parser.parse_args()


def github_token() -> str:
    try:
        result = subprocess.run(
            ["gh", "auth", "token"],
            check=True,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as error:
        raise RuntimeError("GitHub CLI is required: https://cli.github.com/") from error
    except subprocess.CalledProcessError as error:
        raise RuntimeError("Run 'gh auth login' before generating the report.") from error

    token = result.stdout.strip()
    if not token:
        raise RuntimeError("GitHub CLI returned an empty authentication token.")
    return token


def fetch_repositories(token: str) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode(
        {
            "affiliation": "owner,collaborator,organization_member",
            "visibility": "all",
            "sort": "pushed",
            "direction": "desc",
            "per_page": 100,
        }
    )
    url: str | None = f"{API_ROOT}/user/repos?{query}"
    repositories: list[dict[str, Any]] = []

    while url:
        request = urllib.request.Request(
            url,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "User-Agent": "repository-inventory-generator",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        try:
            with urllib.request.urlopen(request) as response:
                page = json.load(response)
                repositories.extend(page)
                url = next_link(response.headers.get("Link", ""))
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"GitHub API returned HTTP {error.code}: {detail}") from error

    return repositories


def next_link(link_header: str) -> str | None:
    for link in link_header.split(","):
        parts = [part.strip() for part in link.split(";")]
        if len(parts) == 2 and parts[1] == 'rel="next"':
            return parts[0].strip("<>")
    return None


def format_timestamp(value: str | None) -> str:
    if not value:
        return "Never"
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return timestamp.astimezone(CENTRAL).strftime("%Y-%m-%d %H:%M %Z")


def repository_row(index: int, repository: dict[str, Any]) -> str:
    visibility = repository.get("visibility", "private" if repository.get("private") else "public")
    status = "archived" if repository.get("archived") else "active"
    origin = "fork" if repository.get("fork") else "source"
    metadata = [visibility, status, origin, repository.get("default_branch")]
    if repository.get("language"):
        metadata.append(repository["language"])

    return f"""            <tr>
                <td class="col-index">{index}</td>
                <td class="col-repo"><a href="{html.escape(repository['html_url'], quote=True)}">{html.escape(repository['name'])}</a></td>
                <td class="col-updated">{format_timestamp(repository.get('pushed_at'))}</td>
                <td class="col-details">
                    <div class="meta">{html.escape(' / '.join(str(item) for item in metadata if item))}</div>
                    <div class="description">{html.escape(repository.get('description') or '')}</div>
                </td>
            </tr>"""


def render_report(title: str, repositories: list[dict[str, Any]]) -> str:
    generated = datetime.now(CENTRAL).strftime("%Y-%m-%d %H:%M %Z")
    rows = "\n".join(
        repository_row(index, repository)
        for index, repository in enumerate(repositories, start=1)
    )
    escaped_title = html.escape(title)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{escaped_title}</title>
    <style>
        @page {{ size: landscape; margin: 0.45in; }}
        @media print {{
            a {{ color: #111827; }}
        }}
        * {{ box-sizing: border-box; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
            font-size: 10px;
            line-height: 1.25;
            color: #111827;
            margin: 0;
            background: #ffffff;
        }}
        h1 {{ font-size: 20px; margin: 0 0 6px; }}
        .summary {{ margin-bottom: 12px; font-size: 10px; color: #374151; }}
        .summary div {{ margin: 2px 0; }}
        table {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
        thead {{ display: table-header-group; }}
        tr {{ page-break-inside: avoid; }}
        th, td {{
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
        tbody tr:nth-child(even) {{ background: #f9fafb; }}
        a {{ color: #0f766e; text-decoration: none; font-weight: 600; }}
        .col-index {{ width: 4%; text-align: right; }}
        .col-repo {{ width: 26%; }}
        .col-updated {{ width: 14%; }}
        .col-details {{ width: 56%; }}
        .meta {{ color: #4b5563; font-size: 9px; margin-bottom: 3px; }}
        .description {{ color: #111827; }}
    </style>
</head>
<body>
    <h1>{escaped_title}</h1>
    <div class="summary">
        <div>Generated: {generated}</div>
        <div>Total repositories: {len(repositories)}</div>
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
{rows}
        </tbody>
    </table>
</body>
</html>
"""


def main() -> int:
    args = parse_args()
    try:
        repositories = fetch_repositories(github_token())
    except RuntimeError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    if args.owner:
        owners = {owner.casefold() for owner in args.owner}
        repositories = [
            repository
            for repository in repositories
            if repository["owner"]["login"].casefold() in owners
        ]

    repositories.sort(
        key=lambda repository: repository.get("pushed_at") or "",
        reverse=True,
    )
    args.output.write_text(
        render_report(args.title, repositories), encoding="utf-8"
    )
    print(f"Wrote {len(repositories)} repositories to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
