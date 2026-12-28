# Inventory and poster field mapping

The product inventory is the source of truth for the poster. The inventory
generator reads each project's `GRIP.yml` first and uses local repository
evidence to fill missing fields. The poster generator reads the inventory's
**Project metadata** table; it does not scan repositories or read `GRIP.yml`.
Neither generator contacts GitHub or tests website availability.

The GUI and `./run.sh poster` refresh the inventory before generating a poster.
To use the generators directly:

```sh
python3 generate_product_inventory.py --scan-dir ~/GitHub --output inventory.md
python3 generate-github-local-apps-poster.py --inventory inventory.md --output poster.html
```

Changing repository files after generating the inventory has no effect on a
poster until the inventory is regenerated. A missing, old-format, or malformed
inventory is reported as an error. Edits to the inventory's metadata table are
used by the poster, but will be overwritten by the next inventory refresh.

In the desktop app, **Edit metadata** shows a filterable project list from the
report. Selecting a project opens its form. Edited fields are checked
automatically; **Save selected** writes the checked fields together to the
project's `GRIP.yml` and refreshes the inventory once. Unsaved edits and checkmarks
remain available while switching projects. Saving an empty field
restores the fallback described below. The report records its scan root, which
must match the selected folder; regenerate older reports before using the
editor. Symlink projects are not editable.

The report records effective `GRIP.yml` field sources in a hidden metadata
comment. The editor displays those values in blue and fields saved during the
current editor session in red. After reopening, saved fields use their current
source color; empty declarations that fall back to harvested values are not
blue.
The project list instead shows blue for a regular `GRIP.yml` file, gray for a
project in `.out-of-the-way`, and red for a project saved in this editor
session, in decreasing precedence: red, gray, then blue. Symbolic-link metadata
files are not treated as regular files.

## Project metadata fields

The inventory contains one metadata row for each scanned project. Empty cells
mean no value was found. All five content fields below are copied directly from
the inventory into eligible poster blocks, except that an empty display name or
description is shown as a placeholder.

| Inventory field | `GRIP.yml` source and fallback | Poster destination |
| --- | --- | --- |
| **Project** | Relative project directory path; not configurable in `GRIP.yml`. | Block ID; used for saved browser edits and ordering. |
| **Display name** | `display_name`; otherwise a validated acronym expansion from the first 60 README lines, or an inventory-generator manual override. | Smaller heading above the banner; `(full name?)` if empty. |
| **Banner** | `banner`; otherwise the project directory name. | Large text in the block. The banner may differ from the directory name. |
| **Description** | `description`; otherwise the first README prose paragraph within the first 60 lines, with a leading name expansion removed. | Text below the banner; `(no description)` if empty. |
| **Homepage** | Valid `homepage`; otherwise the first detected website URL. A nonempty declared homepage overrides discovered website URLs. | URL below the description, when present. |
| **Status** | `status`; otherwise empty. This is a label, not a live check. | `Status: ...` below the description when a homepage is present. |
| **Purpose** | Optional `purpose`: exactly `app`, `r&d`, `website`, or `hybrid`; otherwise empty (unspecified). Invalid nonempty values are rejected when scanning or saving. The editor uses a dropdown with an Unspecified option for clearing. | Not displayed; does not affect poster eligibility or product detection. |
| **Poster** | `Yes` for a non-symlink, immediate child directory with a 2-10 uppercase ASCII-letter name and a `.git` entry; otherwise `No`. | Only `Yes` rows become blocks. |

Reports generated before Purpose was added remain readable; their purpose is
unspecified until the inventory is regenerated from updated metadata.

`display_name`, `banner`, and `description` are independent: a banner does not
declare an app, and the full name is never relegated to a `Name:` line. The old
`GRIP.yml` field `app` is no longer recognized; replace it with appropriate
`display_name` and `banner` values. App products are detected from local files.
The inventory's product names use the display name when one is known.

`GRIP.yml` is read by a simple line-based parser, not a full YAML parser. It
accepts top-level `key: value` or `key = value` settings. Only valid HTTP(S)
homepages are used; credentials and certain reserved hosts are rejected, and
query strings and fragments are removed. A nonempty but invalid declared
homepage does not fall back to another discovered URL.

## Product inventory details

Inventory scanning includes non-hidden immediate directories and symlink
entries under the selected folder and its `.out-of-the-way` subdirectory.
Symlink targets are not inspected. A project may have multiple product rows or
none. The poster is a narrower selection of the same inventory, and does not
need a detected App product to include an eligible repository.

| Inventory location | Sources |
| --- | --- |
| **All workspace entries: Project** | Relative directory path. |
| **Type / Product** | Websites from declared or discovered site evidence; apps from Xcode shared schemes, supported Python GUI entry points, or `pyproject.toml` scripts, in that order. When a display name is known it names detected products; otherwise the relevant scheme, title, command, or directory name is used. |
| **Website URL** | Declared homepage, or URLs discovered from CNAME, Hugo/Jekyll configuration, and qualifying README deployment references. A declared homepage suppresses discovered URLs; without one there may be multiple discovered websites. |
| **Evidence / notes** | Discovery source, optional declared homepage status, uncommitted tracked edits, uninspected symlink, or no product detected. |
| **Last updated** | Local Git HEAD committer date; otherwise newest eligible visible file modification time. Times use US Central time. |
| **Git remotes** | Locally configured fetch/push addresses, with credentials, query strings, and fragments removed. |
| **Shared products and checkouts** | Matches across projects by website host/path, normalized app name, or recognized GitHub origin; rows are ordered by recency. A match does not establish deployment. |
| Report header | Generation time, entry count, and GRIP version. |

The README search uses the first nonempty `README.md`, `readme.md`,
`README.markdown`, `README.txt`, `README`, or `README.rst`, reading at most
128 KiB. Website detection can use the full content read; name and description
harvesting use the first 60 lines.

## Poster-only presentation and browser state

Poster title, blocks per page, colors, layout, production timestamp, and footer
are presentation settings or generated values, not repository fields. Each
block renders the inventory's display name, banner, description, and optional
homepage/status in that order.

Block text edits, deleted blocks, and saved ordering persist in browser local
storage and can override a newer inventory. They do not update the inventory or
repository. **Reset Layout** removes those saved edits, deletions, and ordering.

## GRIP example

The project's [`GRIP.yml`](GRIP.yml) declares `display_name: "GitHub
Repository Inventory and Posters"`, `banner: "GRIP"`, and `purpose: "app"`.
The description is declared in that file, and the Flet app is detected from
`grip_gui.py`.

| Destination | Value |
| --- | --- |
| Inventory Project | `GRIP` |
| Inventory Display name and detected App Product | `GitHub Repository Inventory and Posters` |
| Inventory Banner | `GRIP` |
| Inventory Purpose | `app` |
| Poster heading | `GitHub Repository Inventory and Posters` |
| Poster large text | `GRIP` |
