# GRIP — GitHub Repository Inventory and Posters

GRIP inventories local repositories and their locally discoverable products,
and produces editable, printable posters of acronym-named apps. The command-line
tools use Python's standard library. The optional desktop interface uses Flet;
no Azure services are required.

## Requirements

- Python 3.10 or newer.
- Git for the local product inventory.
- A modern browser for editing and printing the standalone HTML poster.
- For the desktop interface, install the Flet dependencies as shown below.

## Desktop Interface

Install the GUI dependencies once, then start the app:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-gui.txt
./run.sh
```

The interface provides a folder chooser, local scan directory, inventory and poster output
paths, poster title, and blocks per page. Generate the inventory alone, or
generate a poster and open it normally or in the side-by-side viewer. Both
poster actions refresh the product inventory first. Use **Save settings** to
store the fields in `~/GRIP-data/settings.json`; errors and help are shown in the app.
**View inventory** opens the selected Markdown report inside GRIP and is enabled
when that report exists.
**Edit metadata** opens a filterable project list from that report. Select a
project to open its form. Edited fields are checked automatically; uncheck any
you want to leave unsaved, then use **Save selected** to write the checked fields
together to its `GRIP.yml`. The Purpose dropdown offers `app`, `r&d`, `website`,
and `hybrid`, plus Unspecified to clear it. GRIP creates the file when needed and refreshes the
entire inventory once per group, rather than once per field. The editor remains
disabled during this scan. If any selected field is invalid, none are written.
Unsaved field edits and checkmarks remain available when switching projects.
Clearing a field restores its normal inventory fallback. Regenerate older
inventories before editing; the report must belong to the selected scan
directory. Symbolic-link projects are not editable.
In the editor, blue text comes from `GRIP.yml`; red marks fields saved during
the current editor session. Reopening the editor restores source-based colors.
In the project list, blue identifies a regular `GRIP.yml` file, gray identifies
projects in `.out-of-the-way`, and red marks projects saved in this session.
Red takes precedence over gray, which takes precedence over blue.
The status and log show each project as the inventory scan runs.
Edit [HELP.md](HELP.md) to change the in-app Help; close and reopen Help to
reload it. The packaged app in this project's `dist` folder reads that same
file. A standalone copy outside the project uses its bundled Help.
The side-by-side viewer and Desktop shortcut require macOS.
The desktop header displays the GRIP logo from `assets/grip-icon.png`.
On macOS, `./run.sh` opens the packaged app when `dist/GRIP.app` exists;
otherwise it runs the source GUI, which uses Flet's Dock icon.

## macOS App

The packaged app has its own GRIP Dock icon and works without a separate Python
installation. Open it with:

```sh
open dist/GRIP.app
```

In the packaged app, default reports and relative paths are under `~/GRIP-data`.
Previously saved settings are still used. To build on macOS:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-macos-build.txt
.venv/bin/python build-macos.py
```

The build is ad-hoc signed for local use, not notarized for distribution.
It refuses to overwrite an existing `dist/GRIP.app`; move the old app elsewhere
before rebuilding. The separate CLI commands remain available.

## Produce a New Poster from the Command Line

For a poster of local acronym-named repositories only, run:

```sh
./run.sh poster
```

This writes `GitHub-Local-Apps-Poster.html` next to the script and opens it.
It scans `~/GitHub`, uses local README files for descriptions, and does not
contact GitHub or require an account or inventory.

To generate the poster and open a responsive side-by-side browser view with a
shortcut on the macOS Desktop, run:

```sh
./run.sh desktop
```

The Desktop shortcut is named `GRIP-Poster-Reference.html`. The viewer is saved
beside the source poster as `GitHub-Local-Apps-Poster-Side-by-Side.html`. To make
the viewer for an already-generated poster, run `./display-poster-side-by-side.py`.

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
The separate owner and authenticated-account inventory tools access GitHub and
require an authenticated [GitHub CLI](https://cli.github.com/); they are not
used by `./run.sh`.
The poster generator's default scan directory remains `~/GitHub`; its output
path is relative to the current working directory.
Report and poster timestamps use America/Chicago time, including daylight saving
time (CST or CDT).

## Versioning

The root [VERSION.md](VERSION.md) is GRIP's single source of truth for its
version. Run `./run.sh --version` to display it. New posters and local product
inventories record the version used to generate them. Unlike BIND's file, this
file is named `VERSION.md`.

## Local Product Inventory

Every `./run.sh poster` and `./run.sh desktop` run refreshes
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
entry points. A declared homepage overrides discovered website URLs; otherwise,
a documented hostname takes precedence over a conflicting CNAME. GRIP does not
contact GitHub or test website uptime. Supply authoritative values in the
project's `GRIP.yml` using these top-level scalar fields (omit fields that
don't apply):

Rename existing `.grip.yml` files to `GRIP.yml`; the old filename is no longer
read.

```yaml
display_name: "Example Project"
banner: "EXAMPLE"
description: "A short project description."
homepage: "https://project.example.org/"
status: "active"
purpose: "hybrid"
```

`display_name` is the project full name and names detected products; `banner`
is the poster's large text and defaults to the directory name. Missing values
are filled from local evidence where available. GRIP detects whether an app
exists from repository files; neither `display_name` nor `banner` declares an
app. The former `app` setting is no longer recognized and must be migrated.
The generated report is local and ignored by Git.

`purpose` optionally classifies a project as exactly `app`, `r&d`, `website`, or
`hybrid`. Other nonempty values are rejected when scanning or saving. Missing or
empty values mean unspecified; purpose is not inferred and does not change product
detection, poster eligibility, or poster text. It appears in the inventory's
**Purpose** column and is editable in the GUI.

The inventory's **Project metadata** table is the source for poster blocks.
The GUI and launcher refresh the inventory before producing a poster. When
running the poster generator directly, first generate an inventory and pass it
with `--inventory`; the default is the inventory beside the scripts.
Previously saved browser edits override regenerated text; **Reset Layout**
discards those edits.

See [DATA-FIELD-MAPPING.md](DATA-FIELD-MAPPING.md) for the current sources,
precedence rules, and destinations in both reports.

## Public Examples and Private Reports

[The sample poster](examples/Sample-Poster.html) contains only
[synthetic repository metadata](examples/Sample-Inventory.md).

The original `GitHub-Local-Apps-Poster.html` remains local and is ignored by Git.
Generated inventories and posters are ignored by default because they may include
private repository names or descriptions. Only synthetic examples are tracked.
Review report contents before distributing HTML, PDFs, or gists.
No automatic publication or deployment is configured.

## Validation

```sh
python3 -m unittest discover -s tests -v
```

With the GUI dependencies installed, run `.venv/bin/python -m unittest discover -s tests -v`
to include the GUI tests.

## Resources

- [GRIP Source](https://github.com/DigitalGrinnell/GRIP)
- [Production Instructions](https://github.com/DigitalGrinnell/GRIP#produce-a-new-poster)
