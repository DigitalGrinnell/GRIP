#!/usr/bin/env python3

"""Generate a printable letter-size poster of acronym repos/apps.

Reads the generated product inventory and writes an HTML poster where
each app appears in its own full-width block:

    Full Name        (smaller font, on top)
    ACRONYM          (very large font)
    description      (much smaller font, below)

Blocks are draggable with the mouse so they can be rearranged before printing,
and all text is click-to-edit. Layout changes persist in the browser's
localStorage until "Reset Layout" is pressed. Toolbar and editing chrome are
hidden when printing.
Every printed page includes GRIP resource links and the production time in US Central time.
Screen-only instructions explain how to regenerate the poster.

Usage:
    python3 generate-github-local-apps-poster.py
    python3 generate-github-local-apps-poster.py --output poster.html
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from generate_product_inventory import read_poster_fields
from grip_version import get_version

# Dark, saturated colors that remain legible when printed; blocks cycle
# through these, and every element within a block shares its color.
BLOCK_COLORS = [
    "#1f3a93",  # navy
    "#9b1c1c",  # dark red
    "#1e6f3e",  # forest green
    "#5e2a84",  # purple
    "#0e6a7a",  # teal
    "#8e1a4a",  # raspberry
    "#9a5b00",  # dark amber
    "#3d4451",  # slate
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a printable poster from a GRIP product inventory."
    )
    parser.add_argument("--version", action="version", version=f"GRIP v{get_version()}")
    parser.add_argument(
        "--inventory",
        default=str(Path(__file__).with_name("GitHub-Product-Inventory.md")),
        help="Generated GRIP product inventory to use as the poster's source",
    )
    parser.add_argument(
        "--output",
        default="GitHub-Local-Apps-Poster.html",
        help="Output HTML poster filename",
    )
    parser.add_argument(
        "--title",
        default="GitHub Local Apps",
        help="Poster title (editable in the browser too)",
    )
    parser.add_argument(
        "--per-page",
        type=int,
        default=5,
        help="Maximum blocks per printed page; fonts are scaled to fill each page "
        "(default: 5)",
    )
    return parser.parse_args()


# Template placeholders are filled in by build_html.
HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>__TITLE__</title>
<style>
  :root {
    --page-w: 8.5in;
    --page-h: 11in;
    --pad-x: 0.4in;
    --pad-y: 0.35in;
    --scale: 1;
  }

  * { box-sizing: border-box; }

  body {
    margin: 0;
    background: #e8e8e8;
    font-family: "Helvetica Neue", Helvetica, Arial, sans-serif;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }

  #toolbar {
    position: sticky;
    top: 0;
    z-index: 200;
    display: flex;
    gap: 0.5rem;
    align-items: center;
    padding: 0.5rem 1rem;
    background: #333;
    color: #fff;
    font-size: 14px;
  }
  #toolbar button {
    font-size: 14px;
    padding: 0.3rem 0.8rem;
    cursor: pointer;
  }
  #toolbar .hint {
    opacity: 0.75;
    margin-left: auto;
  }

  .screen-only {
    max-width: 60rem;
    margin: 1rem auto;
    padding: 1rem;
    background: #fff;
    line-height: 1.4;
  }
  .screen-only pre { overflow-x: auto; }

  /* One .sheet per printed page; page breaks only ever fall between sheets. */
  .sheet {
    position: relative;
    width: var(--page-w);
    height: var(--page-h);
    margin: 1rem auto;
    padding: var(--pad-y) var(--pad-x);
    background: #fff;
    box-shadow: 0 2px 10px rgba(0,0,0,0.35);
    overflow: hidden;
    display: flex;
    flex-direction: column;
    justify-content: flex-start;
    align-items: stretch;
    gap: 6px;
  }
  .sheet-body {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 6px;
  }
  .sheet-body > * { flex-shrink: 0; }
  .production-footer {
    flex-shrink: 0;
    border-top: 1px solid #bbb;
    padding-top: 4px;
    color: #333;
    font-size: 7pt;
    line-height: 1.3;
    text-align: center;
    overflow-wrap: anywhere;
  }
  .production-footer a { color: inherit; }
  .sheet::after {
    content: "Page " attr(data-page);
    position: absolute;
    right: 6px;
    bottom: 4px;
    font-size: 9px;
    color: #d33;
  }

  #poster-title {
    width: 100%;
    text-align: center;
    font-size: calc(26pt * var(--scale));
    font-weight: 700;
    letter-spacing: 0.03em;
    line-height: 1.1;
    margin: 0;
  }

  .block {
    position: relative;
    width: 100%;
    padding: calc(0.05in * var(--scale)) 0.2in;
    border: 1px dashed;
    border-radius: 6px;
    background: #fff;
    text-align: center;
    cursor: grab;
    user-select: none;
  }
  .block.dragging {
    cursor: grabbing;
    box-shadow: 0 4px 14px rgba(0,0,0,0.25);
    background: #fafcff;
    outline: 2px solid currentColor;
  }

  .block .fullname {
    font-size: calc(14pt * var(--scale));
    font-weight: 600;
    line-height: 1.15;
  }
  .block .acronym {
    font-size: calc(54pt * var(--scale));
    font-weight: 800;
    line-height: 1.0;
    letter-spacing: 0.04em;
    margin: calc(0.02in * var(--scale)) 0;
  }
  .block .description, .block .metadata {
    font-size: calc(8pt * var(--scale));
    line-height: 1.3;
    overflow-wrap: anywhere;
  }

  .block [contenteditable] {
    cursor: text;
    user-select: text;
    outline: none;
    border-radius: 3px;
  }
  .block [contenteditable]:hover { background: #f2f7ff; }
  .block [contenteditable]:focus { background: #eaf2ff; }

  .block .delete {
    position: absolute;
    top: 2px;
    right: 4px;
    border: none;
    background: none;
    color: #c00;
    font-size: 12px;
    font-weight: 700;
    cursor: pointer;
    opacity: 0;
  }
  .block:hover .delete { opacity: 1; }

  @page { size: letter; margin: 0; }

  @media print {
    body { background: #fff; }
    #toolbar { display: none; }
    .screen-only { display: none !important; }
    .sheet {
      margin: 0;
      box-shadow: none;
      break-after: page;
      page-break-after: always;
    }
    .sheet:last-child {
      break-after: auto;
      page-break-after: auto;
    }
    .sheet::after { display: none; }
    .block { border-color: transparent; break-inside: avoid; }
    .block .delete { display: none; }
  }
</style>
</head>
<body>

<div id="toolbar">
  <button onclick="window.print()">Print</button>
  <button id="save-order" onclick="saveOrder()">Save Order</button>
  <button onclick="resetLayout()">Reset Layout</button>
  <span id="status"></span>
  <span class="hint">Drag a block to change its order &middot; click text to edit &middot; hover a block and press &times; to remove it &middot; Save Order keeps the arrangement</span>
</div>

<aside class="screen-only" aria-label="GRIP Production Instructions">
  <strong><a href="https://github.com/DigitalGrinnell/GRIP">GRIP</a>
  &mdash; GitHub Repository Inventory and Posters</strong>
  <p>Run <code>./run.sh</code> from the GRIP directory to open the desktop app,
  or <code>./run.sh poster</code> to regenerate this poster from local repositories
  in <code>~/GitHub</code>. No GitHub account or network connection is required.</p>
  <p>Edit text, drag blocks, and save order before printing on US Letter paper at 100%
  scale with browser headers/footers disabled and background graphics enabled.
  Browser edits stay in local storage, not in this file. Review reports before sharing.</p>
  <a href="https://github.com/DigitalGrinnell/GRIP#produce-a-new-poster">Full Instructions and Resources</a>
</aside>

<template id="production-footer-template">
  <footer class="production-footer">
    <div>GRIP v__GRIP_VERSION__ &mdash; GitHub Repository Inventory and Posters &middot;
    <a href="https://github.com/DigitalGrinnell/GRIP">github.com/DigitalGrinnell/GRIP</a></div>
    <div><a href="https://github.com/DigitalGrinnell/GRIP#produce-a-new-poster">Instructions and Resources: GRIP README</a>
    &middot; Produced: <time datetime="__PRODUCED_ISO__">__PRODUCED_AT__</time></div>
  </footer>
</template>

<div id="sheets"></div>

<script>
const BLOCKS = __BLOCKS_JSON__;

const STORAGE_KEY = "acronym-poster-layout-v4";
const PER_PAGE = __PER_PAGE__;
const MIN_GAP = 6;       // px between stacked items; must match .sheet gap
const MAX_SCALE = 4;
const sheetsEl = document.getElementById("sheets");

const titleEl = document.createElement("h1");
titleEl.id = "poster-title";
titleEl.contentEditable = "true";
titleEl.spellcheck = false;
titleEl.textContent = __TITLE_JSON__;

// Top-to-bottom order of block ids. Dragging only changes this order; blocks
// are always re-flowed into sheets of at most PER_PAGE blocks.
let order = [];
const blockEls = {};

function loadState() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY)) || {};
  } catch (e) {
    return {};
  }
}

function saveState(state) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
}

function resetLayout() {
  localStorage.removeItem(STORAGE_KEY);
  location.reload();
}

function render() {
  const state = loadState();
  const deleted = new Set(state.deleted || []);
  const live = BLOCKS.filter(b => !deleted.has(b.id));
  const liveIds = live.map(b => b.id);

  // Saved order first (ignoring stale ids), then any blocks it doesn't cover.
  order = (state.order || []).filter(id => liveIds.includes(id));
  liveIds.forEach(id => { if (!order.includes(id)) order.push(id); });

  live.forEach(b => {
    const el = document.createElement("div");
    el.className = "block";
    el.dataset.id = b.id;
    el.style.color = b.color;

    const texts = (state.texts || {})[b.id] || {};
    el.innerHTML = `
      <button class="delete" title="Remove this block">&times;</button>
      <div class="fullname" contenteditable="true" spellcheck="false"></div>
      <div class="acronym" contenteditable="true" spellcheck="false"></div>
      <div class="description" contenteditable="true" spellcheck="false"></div>
      <div class="metadata" contenteditable="true" spellcheck="false"></div>
    `;
    el.querySelector(".fullname").textContent = texts.fullName ?? b.fullName;
    el.querySelector(".acronym").textContent = texts.acronym ?? b.acronym;
    el.querySelector(".description").textContent = texts.description ?? b.description;
    const metadata = el.querySelector(".metadata");
    metadata.textContent = texts.metadata ?? b.metadata ?? "";
    metadata.hidden = !metadata.textContent;
    blockEls[b.id] = el;
  });

  paginate();
  fitScale();
}

function paginate() {
  // Distribute blocks, in order, onto sheets of at most PER_PAGE blocks.
  const pageCount = Math.max(1, Math.ceil(order.length / PER_PAGE));
  const sheets = [...sheetsEl.children];
  while (sheets.length < pageCount) {
    const sheet = document.createElement("div");
    sheet.className = "sheet";
    const body = document.createElement("div");
    body.className = "sheet-body";
    sheet.appendChild(body);
    sheet.appendChild(document.getElementById("production-footer-template").content.cloneNode(true));
    sheetsEl.appendChild(sheet);
    sheets.push(sheet);
  }
  while (sheets.length > pageCount) sheets.pop().remove();

  sheets.forEach((sheet, p) => {
    sheet.dataset.page = `${p + 1} of ${pageCount}`;
    const body = sheet.querySelector(".sheet-body");
    const wanted = (p === 0 ? [titleEl] : []).concat(
      order.slice(p * PER_PAGE, (p + 1) * PER_PAGE).map(id => blockEls[id])
    );
    // Only touch the DOM where it differs, so a dragged block keeps its pointer.
    wanted.forEach((el, i) => {
      if (body.children[i] !== el) body.insertBefore(el, body.children[i] || null);
    });
    while (body.children.length > wanted.length) body.lastChild.remove();
  });
}

function sheetsFit() {
  return [...sheetsEl.children].every(sheet => {
    const body = sheet.querySelector(".sheet-body");
    const avail = body.clientHeight;
    let used = 0;
    [...body.children].forEach((el, index) => {
      used += el.offsetHeight + (index ? MIN_GAP : 0);
    });
    return used <= avail;
  });
}

function fitScale() {
  // Largest common font scale for which every sheet's content still fits.
  const root = document.documentElement.style;
  let lo = 0.3, hi = MAX_SCALE;
  for (let i = 0; i < 18; i++) {
    const mid = (lo + hi) / 2;
    root.setProperty("--scale", mid);
    if (sheetsFit()) lo = mid; else hi = mid;
  }
  root.setProperty("--scale", lo);
  const pages = sheetsEl.children.length;
  document.getElementById("status").textContent =
    `${order.length} blocks · ${pages} page${pages === 1 ? "" : "s"} · fonts ×${lo.toFixed(2)}`;
}

function saveOrder() {
  const state = loadState();
  state.order = order.slice();
  saveState(state);
  const button = document.getElementById("save-order");
  button.textContent = "Saved ✓";
  setTimeout(() => { button.textContent = "Save Order"; }, 1500);
}

function persistText(blockEl, field) {
  const state = loadState();
  state.texts = state.texts || {};
  const keys = {fullname: "fullName", acronym: "acronym", description: "description", metadata: "metadata"};
  const key = keys[field.className];
  if (!key) return;
  state.texts[blockEl.dataset.id] = state.texts[blockEl.dataset.id] || {};
  state.texts[blockEl.dataset.id][key] = field.textContent;
  saveState(state);
}

function persistDelete(id) {
  const state = loadState();
  state.deleted = state.deleted || [];
  if (!state.deleted.includes(id)) state.deleted.push(id);
  saveState(state);
}

// --- dragging: changes order only ---
let dragId = null;

sheetsEl.addEventListener("pointerdown", (ev) => {
  const block = ev.target.closest(".block");
  if (!block) return;
  if (ev.target.isContentEditable || ev.target.classList.contains("delete")) return;
  dragId = block.dataset.id;
  block.classList.add("dragging");
  ev.preventDefault();
});

document.addEventListener("pointermove", (ev) => {
  if (!dragId) return;
  // Insert the dragged block before the first other block whose centre is below the pointer.
  const others = order.filter(id => id !== dragId);
  let index = others.length;
  for (let i = 0; i < others.length; i++) {
    const r = blockEls[others[i]].getBoundingClientRect();
    if (ev.clientY < r.top + r.height / 2) { index = i; break; }
  }
  others.splice(index, 0, dragId);
  if (others.join() !== order.join()) {
    order = others;
    paginate();
  }
});

document.addEventListener("pointerup", () => {
  if (!dragId) return;
  blockEls[dragId].classList.remove("dragging");
  dragId = null;
  fitScale(); // a different block mix per page can change the best fit
});

sheetsEl.addEventListener("click", (ev) => {
  if (!ev.target.classList.contains("delete")) return;
  const block = ev.target.closest(".block");
  persistDelete(block.dataset.id);
  order = order.filter(id => id !== block.dataset.id);
  block.remove();
  delete blockEls[block.dataset.id];
  paginate();
  fitScale();
});

sheetsEl.addEventListener("focusout", (ev) => {
  if (!ev.target.isContentEditable) return;
  const block = ev.target.closest(".block");
  if (block) persistText(block, ev.target);
  fitScale(); // edits can change heights
});

window.addEventListener("beforeprint", fitScale);
render();
</script>

</body>
</html>
"""


def build_html(repos: list[dict[str, str]], title: str, per_page: int) -> str:
    if per_page < 1:
        raise ValueError("per_page must be at least 1")
    blocks = []
    for index, repo in enumerate(repos):
        metadata = []
        if repo["Homepage"]:
            metadata.append(repo["Homepage"])
            if repo["Status"]:
                metadata.append(f'Status: {repo["Status"]}')
        blocks.append(
            {
                "id": repo["Project"],
                "acronym": repo["Banner"],
                "fullName": repo["Display name"] or "(full name?)",
                "description": repo["Description"] or "(no description)",
                "metadata": " | ".join(metadata),
                "color": BLOCK_COLORS[index % len(BLOCK_COLORS)],
            }
        )

    blocks_json = json.dumps(blocks, indent=2).replace("<", "\\u003c")
    safe_title = html.escape(title)
    produced = datetime.now(ZoneInfo("America/Chicago"))
    replacements = {
        "__TITLE__": safe_title,
        "__TITLE_JSON__": json.dumps(title).replace("<", "\\u003c"),
        "__PER_PAGE__": str(per_page),
        "__BLOCKS_JSON__": blocks_json,
        "__GRIP_VERSION__": html.escape(get_version()),
        "__PRODUCED_ISO__": produced.isoformat(timespec="seconds"),
        "__PRODUCED_AT__": produced.strftime("%Y-%m-%d %H:%M:%S %Z"),
    }

    return re.sub(
        "|".join(re.escape(key) for key in replacements),
        lambda match: replacements[match.group(0)],
        HTML_TEMPLATE,
    )


def main() -> int:
    args = parse_args()
    if args.per_page < 1:
        print("ERROR: --per-page must be at least 1", file=sys.stderr)
        return 1

    inventory = Path(args.inventory).expanduser()
    try:
        repos = read_poster_fields(inventory)
    except (OSError, UnicodeError, ValueError) as error:
        print(f"ERROR: cannot read inventory: {error}", file=sys.stderr)
        return 1

    if not repos:
        print("ERROR: no poster-eligible projects found in inventory.", file=sys.stderr)
        return 1

    output_path = Path(args.output)
    output_path.write_text(build_html(repos, args.title, args.per_page), encoding="utf-8")

    print(f"Found {len(repos)} poster-eligible projects:")
    for repo in repos:
        print(f"  {repo['Project']:<10} {repo['Display name'] or '(full name not found)'}")
    print(f"\nWrote poster: {output_path.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
