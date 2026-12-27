# GRIP — GitHub Repository Inventory and Posters

GRIP inventories GitHub repositories and their locally discoverable products,
and produces editable, printable posters of acronym-named apps. It uses
Python's standard library; no pip packages or Azure services are required.

## Requirements

- Python 3.10 or newer.
- Git for scanning local clones.
- [GitHub CLI](https://cli.github.com/) authenticated with `gh auth login`
  for remote repository inventories and descriptions, not the product inventory.
- A modern browser for editing and printing the standalone HTML poster.

## Produce a New Poster

For a poster of local acronym-named repositories only, run:

```sh
./run.sh
```

This writes `GitHub-Local-Apps-Poster.html` next to the script and opens it.
It scans `~/GitHub` and does not require a GitHub inventory; local README files
are used for descriptions when available.

To generate the poster and open a responsive side-by-side browser view with a
shortcut on the macOS Desktop, run:

```sh
./run.sh desktop
```

The Desktop shortcut is named `GRIP-Poster-Reference.html`. The viewer is saved
beside the source poster as `GitHub-Local-Apps-Poster-Side-by-Side.html`. To make
the viewer for an already-generated poster, run `./display-poster-side-by-side.py`.

To include repositories from a fresh GitHub inventory, run:

```sh
git clone https://github.com/DigitalGrinnell/GRIP.git ~/GitHub/GRIP
git clone https://github.com/DigitalGrinnell/GRIP.git ~/GitHub/GRIP
cd ~/GitHub/GRIP
python3 github_repo_inventory.py DigitalGrinnell
python3 generate-github-local-apps-poster.py \
  --scan-dir ~/GitHub \
  --inventory DigitalGrinnell-Repository-Inventory.md \
  --output GitHub-Local-Apps-Poster.html
open GitHub-Local-Apps-Poster.html
```

`Digital-Grinnell` is the GitHub user or organization name passed as the inventory
script's required owner argument; that command adds repositories owned by it.

The inventory command writes Markdown and landscape print-ready HTML ordered
by most recent push. The poster merges acronym-named local clones with the
Markdown inventory, preferring local README expansions and repository descriptions.
An existing inventory is optional; use `--inventory ""` for local clones only.
Local clones without an accessible GitHub description use their README instead.

Drag poster blocks to rearrange them, click text to edit, remove unwanted blocks,
then select **Save Order**. Browser-local edits and ordering are not written back
to the HTML file. **Reset Layout** discards saved browser state.
The screen-only GRIP panel contains regeneration commands. Every printed page
has a GRIP/resources footer with the HTML production date/time in US Central time.
Reprinting does not change that timestamp.

Print using US Letter paper, 100% scale, no browser headers/footers, and background
graphics enabled. The default is five blocks per page; adjust with `--per-page 4`.
Fonts scale to fit the pages. Review print preview after edits.

## Included Tools

| File | Purpose |
|---|---|
| `generate-github-local-apps-poster.py` | Main editable, paginated acronym poster generator |
| `generate_product_inventory.py` | Local website and app inventory in Markdown |
| `github_repo_inventory.py` | Owner inventory in Markdown and print-ready HTML; optional gist publication |
| `GitHub-Repository-Inventory.py` | Original Markdown-only owner inventory and optional gist publication |
| `generate_repository_inventory.py` | Print-ready inventory of all repositories accessible to the authenticated CLI account; repeat `--owner` to filter |

Each script supports `--help`. The scripts were moved from the parent GitHub
workspace into GRIP; filenames remain unchanged for compatibility.
The poster generator's default scan directory remains `~/GitHub`; inventory and
output paths are relative to the current working directory.
Report and poster timestamps use America/Chicago time, including daylight saving
time (CST or CDT).

## Local Product Inventory

Every `./run.sh` and `./run.sh desktop` run refreshes
`GitHub-Product-Inventory.md` next to the script. Run `./run.sh inventory` to
refresh just that report without opening a browser. The generator also accepts
`--scan-dir` and `--output`.

GRIP looks at projects directly under `~/GitHub` and `~/GitHub/.out-of-the-way`.
The archive is a container, not a project. The report lists
uninspected symlinks and entries where no product was found. Git projects use the
local HEAD commit date and flag uncommitted tracked edits; non-Git projects fall
back to file modification times. Shared URLs, app names, and GitHub origins are
listed newest first so you can compare possible successors. Newest does not mean
currently deployed.

Each project also lists its named Git remotes, including distinct fetch and push
addresses. Remote addresses come from local Git configuration; URL user
credentials, query strings, and fragments are omitted.

GRIP infers products from local evidence such as CNAME files, Hugo/Jekyll
configuration, deployment notes in READMEs, Xcode app schemes, and Python app
entry points. A declared or documented deployment hostname takes precedence
over a conflicting CNAME. GRIP does not contact GitHub or test website uptime. If inference
misses a product, declare it in the project's `.grip.yml` using these top-level
scalar fields (omit fields that don't apply):

```yaml
display_name: "Example Project"
homepage: "https://project.example.org/"
status: "active"
app: "Example Desktop App"
```

Use the same `app` name in projects that produce the same app. The generated
report is local and ignored by Git.

## Public Examples and Private Reports

[The sample poster](examples/Sample-Poster.html) is generated solely from
[synthetic repository metadata](examples/Sample-Inventory.md):

```sh
python3 generate-github-local-apps-poster.py \
  --scan-dir examples \
  --inventory examples/Sample-Inventory.md \
  --output examples/Sample-Poster.html \
  --title "GRIP Sample Apps"
```

The original `GitHub-Local-Apps-Poster.html` remains local and is ignored by Git.
Generated inventories and posters are ignored by default because they may include
private repository names or descriptions. Only synthetic examples are tracked.
Review report contents before distributing HTML, PDFs, or gists.
No automatic publication or deployment is configured.

## Validation

```sh
python3 -m unittest discover -s tests -v
```

## Resources

- [GRIP Source](https://github.com/DigitalGrinnell/GRIP)
- [Production Instructions](https://github.com/DigitalGrinnell/GRIP#produce-a-new-poster)
- [Digital-Grinnell Repositories](https://github.com/Digital-Grinnell?tab=repositories)
- [GitHub CLI Authentication](https://cli.github.com/manual/gh_auth_login)
