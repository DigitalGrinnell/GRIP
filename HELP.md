Inventory scans the selected directory and its `.out-of-the-way` folder.
Posters include acronym-named Git repositories directly in the selected directory.
Relative paths use `~/GRIP-data` in the packaged app, or the launch directory in
source mode. The side-by-side viewer creates a Desktop shortcut and will not
replace an unrelated item.

## Edit project metadata

Generate the inventory, then choose **Edit metadata** for a filterable list of
projects. Select one to open its display name, banner, description, homepage,
status, and purpose in a separate form. Editing a field automatically checks its **Save**
box; uncheck fields you want to leave unsaved. **Save selected** writes the checked
fields together to the project's `GRIP.yml`, creating the file if needed, then
refreshes the entire inventory once. The editor is disabled during that scan;
grouping fields avoids repeating the scan for every edit. If any checked field is
invalid, none are written.
Long descriptions wrap in the form; line breaks are converted to spaces when saved.
Unsaved edits and checkmarks remain available while switching projects; closing asks before
discarding them. Clear a field and save to use its normal fallback.
Purpose uses a dropdown restricted to `app`, `r&d`, `website`, and `hybrid`;
select **Unspecified** to clear it.
Symbolic-link projects are not editable. Regenerate an old report or one
created from a different scan directory before editing.
Blue text comes from `GRIP.yml`; red text marks fields saved during this editor
session. Reopening the editor restores source-based colors.
In the project list, blue means the project has a regular `GRIP.yml` file,
gray means it is in `.out-of-the-way`, and red means it was saved in this
session. Red overrides gray, and gray overrides blue.

## GRIP.yml project metadata

Place an optional `GRIP.yml` file in a project's top-level folder, such as
`~/GitHub/MYAPP/GRIP.yml`, to supply authoritative details for the inventory.
Rename existing `.grip.yml` files to `GRIP.yml`; the old filename is no longer
read.
The poster reads those fields from the generated inventory, not from the
repository. It still includes only
acronym-named Git repositories directly in the selected folder. Use simple
top-level `key: value` lines; include only the fields you need.

- `display_name`: full project name, used for the poster heading and detected products
- `banner`: large poster text (defaults to the repository directory name)
- `description`: project description (otherwise harvested from the README)
- `homepage`: website's published HTTP(S) URL, overriding detected site URLs
- `status`: descriptive label, such as active
- `purpose`: optional classification: exactly `app`, `r&d`, `website`, or `hybrid`;
  missing or empty means unspecified. Other values are rejected when scanning or
  saving. Purpose appears in the inventory, not on the poster, and does not change
  product detection or poster selection.

Without a declared display name, GRIP tries to extract an acronym expansion from
the README. App products are detected from repository files; `banner` does not
declare an app. The old `app` field is no longer used. Browser-saved poster
edits can override regenerated text; use **Reset Layout** to discard them.

Example:

```yaml
display_name: "Gallery"
banner: "GALLERY"
description: "A local gallery tool."
homepage: "https://gallery.example.org/"
status: "active"
purpose: "hybrid"
```
