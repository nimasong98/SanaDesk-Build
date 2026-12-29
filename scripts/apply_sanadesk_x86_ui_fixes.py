#!/usr/bin/env python3
"""x86-only Sciter fixes for the SanaDesk legacy client."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else None
if ROOT is None or not ROOT.is_dir():
    raise SystemExit("Usage: python apply_sanadesk_x86_ui_fixes.py <source-directory>")

def read_text(rel: str) -> str:
    path = ROOT / rel
    if not path.is_file():
        raise SystemExit(f"ERROR: required Sciter source file missing: {rel}")
    return path.read_text(encoding="utf-8")

def write_text(rel: str, data: str) -> None:
    (ROOT / rel).write_text(data, encoding="utf-8", newline="")

# In this Sciter branch, common.css declares its palette on html.darktheme.
# Target the actual html element explicitly; relying only on the TIS self
# object can leave the class on a different document element in legacy builds.
index_tis = read_text("src/ui/index.tis")
old_theme = """function updateTheme() {
    var root_element = self;
    if (handler.get_option("allow-darktheme") == "Y") {
        // enable dark theme
        root_element.attributes.toggleClass("darktheme", true);
    } else {
        // disable dark theme
        root_element.attributes.toggleClass("darktheme", false);
    }
}"""
new_theme = """function updateTheme() {
    var enabled = handler.get_option("allow-darktheme") == "Y";
    var html_root = $(html);
    if (html_root) {
        html_root.attributes.toggleClass("darktheme", enabled);
    }
    // Keep the document script root in sync as well.
    self.attributes.toggleClass("darktheme", enabled);
}"""
if index_tis.count(new_theme) == 0:
    if index_tis.count(old_theme) != 1:
        raise SystemExit("ERROR: expected one untouched Sciter updateTheme() implementation")
    index_tis = index_tis.replace(old_theme, new_theme, 1)
    write_text("src/ui/index.tis", index_tis)

# Complete the legacy Home palette for controls that still use fixed light
# colors instead of the common.css variables. This does not alter functional
# SVG icons or the x64 Flutter interface.
index_css = read_text("src/ui/index.css")
theme_marker = "/* SanaDesk x86 dark-theme completion */"
if theme_marker not in index_css:
    index_css += """

/* SanaDesk x86 dark-theme completion */
html.darktheme body {
    background-color: color(bg);
    color: color(text);
}
html.darktheme .left-pane,
html.darktheme .card-connect,
html.darktheme div.remote-session-list,
html.darktheme div.remote-session .text,
html.darktheme div.sessions-tab span.active {
    background-color: color(bg);
    color: color(text);
}
html.darktheme .right-pane,
html.darktheme .right-content {
    background-color: color(gray-bg);
    color: color(text);
}
html.darktheme div.remote-session-list .name .username {
    color: color(lighter-text);
}
html.darktheme span.clear-input:hover {
    color: color(text);
}
"""
    write_text("src/ui/index.css", index_css)

# Build-time safeguards: verify the option still exists, the root CSS selector
# is present, and the x86 application icon assets produced by the branding
# step are available. Functional UI glyphs intentionally remain recognizable.
common_css = read_text("src/ui/common.css")
if "html.darktheme {" not in common_css:
    raise SystemExit("ERROR: Sciter dark-theme palette selector is missing")
if "allow-darktheme" not in index_tis or "html_root.attributes.toggleClass(" not in index_tis:
    raise SystemExit("ERROR: Sciter Dark Theme option is not wired to the html root")
if "const disable_change_id = true;" not in index_tis:
    raise SystemExit("ERROR: SanaDesk manual Change ID menu must remain disabled in Sciter")
for rel in ("res/icon.png", "res/icon.ico", "res/tray-icon.ico"):
    if not (ROOT / rel).is_file() or (ROOT / rel).stat().st_size < 256:
        raise SystemExit(f"ERROR: branded Windows/Sciter icon is missing or too small: {rel}")
if theme_marker not in index_css:
    raise SystemExit("ERROR: SanaDesk x86 dark-theme CSS overrides are missing")

print("SanaDesk x86 Sciter fixes validated:")
print(" - Dark Theme option toggles the html.darktheme root class")
print(" - Legacy Home light surfaces use the dark palette")
print(" - Branded application, window and tray icon assets are present")
print(" - No x64 Flutter sources or shared branding scripts were changed")
