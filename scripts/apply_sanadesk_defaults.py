#!/usr/bin/env python3
"""Apply SanaDesk's server/key/port and Windows product defaults to a pinned source tree."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit("Usage: python apply_sanadesk_defaults.py <source-directory>")
root = Path(sys.argv[1]).resolve()

server_host = os.environ.get("SANADESK_SERVER_IP", "sanadesk.sanacosoft.com").strip()
if not server_host or len(server_host) > 253 or not re.fullmatch(r"[A-Za-z0-9.-]+", server_host):
    raise SystemExit(f"Invalid SANADESK_SERVER_IP: {server_host!r}")
server_endpoint = f"{server_host}:9950"
public_key = "O6BC7iQktLTrYsCQlYx4l5AcDtYfl3gHrzFByjRDzC4="

def patch(rel: str, old: str, new: str) -> None:
    path = root / rel
    if not path.is_file():
        raise SystemExit(f"ERROR: required source file not found: {path}")
    data = path.read_text(encoding="utf-8")
    count = data.count(old)
    if count != 1:
        raise SystemExit(f"ERROR: expected exactly one match in {rel}, found {count}: {old}")
    path.write_text(data.replace(old, new, 1), encoding="utf-8", newline="")
    print(f"PATCHED: {rel}")

patch(
    "libs/hbb_common/src/config.rs",
    'pub const RENDEZVOUS_SERVERS: &[&str] = &["rs-ny.rustdesk.com"];',
    f'pub const RENDEZVOUS_SERVERS: &[&str] = &["{server_endpoint}"];',
)
patch(
    "libs/hbb_common/src/config.rs",
    'pub const RS_PUB_KEY: &str = "OeVuKk5nlHiXp+APNn0Y3pC1Iwpwn44JGqrQCsWqmBw=";',
    f'pub const RS_PUB_KEY: &str = "{public_key}";',
)
for name, old_port, new_port in (
    ("RENDEZVOUS_PORT", 21116, 9950),
    ("RELAY_PORT", 21117, 9951),
    ("WS_RENDEZVOUS_PORT", 21118, 9952),
    ("WS_RELAY_PORT", 21119, 9953),
):
    patch(
        "libs/hbb_common/src/config.rs",
        f"pub const {name}: i32 = {old_port};",
        f"pub const {name}: i32 = {new_port};",
    )
patch(
    "libs/hbb_common/src/config.rs",
    'pub static ref APP_NAME: RwLock<String> = RwLock::new("RustDesk".to_owned());',
    'pub static ref APP_NAME: RwLock<String> = RwLock::new("SanaDesk".to_owned());',
)
# Windows resource metadata is handled by the branding phase.
for rel, old, new in (
    ("Cargo.toml", 'ProductName = "RustDesk"', 'ProductName = "SanaDesk"'),
    ("Cargo.toml", 'FileDescription = "RustDesk Remote Desktop"', 'FileDescription = "SanaDesk Remote Desktop"'),
    ("libs/portable/Cargo.toml", 'description = "RustDesk Remote Desktop"', 'description = "SanaDesk Remote Desktop"'),
    ("libs/portable/Cargo.toml", 'ProductName = "RustDesk"', 'ProductName = "SanaDesk"'),
    ("libs/portable/Cargo.toml", 'FileDescription = "RustDesk Remote Desktop"', 'FileDescription = "SanaDesk Remote Desktop"'),
):
    patch(rel, old, new)

# Keep the resource metadata patch in this defaults phase. Branding then validates
# these final values and only patches the remaining version-resource names.
patch(
    "flutter/windows/runner/Runner.rc",
    r'VALUE "FileDescription", "RustDesk Remote Desktop" "\0"',
    r'VALUE "FileDescription", "SanaDesk Remote Desktop" "\0"',
)
patch(
    "flutter/windows/runner/Runner.rc",
    r'VALUE "ProductName", "RustDesk" "\0"',
    r'VALUE "ProductName", "SanaDesk" "\0"',
)

config = (root / "libs/hbb_common/src/config.rs").read_text(encoding="utf-8")
required = [
    f'"{server_endpoint}"',
    f'"{public_key}"',
    "RENDEZVOUS_PORT: i32 = 9950",
    "RELAY_PORT: i32 = 9951",
    "WS_RENDEZVOUS_PORT: i32 = 9952",
    "WS_RELAY_PORT: i32 = 9953",
    'RwLock::new("SanaDesk".to_owned())',
]
missing = [item for item in required if item not in config]
if missing:
    raise SystemExit("ERROR: SanaDesk post-patch validation failed: " + "; ".join(missing))
print(f"SUCCESS: SanaDesk defaults verified; test server={server_endpoint}, relay port=9951.")
print("The public key is embedded in the client defaults; the private server key is never copied.")
