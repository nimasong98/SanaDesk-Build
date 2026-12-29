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

server_host = os.environ.get("SANADESK_SERVER_IP", "37.255.254.139").strip()
if not server_host or len(server_host) > 253 or not re.fullmatch(r"[A-Za-z0-9.-]+", server_host):
    raise SystemExit(f"Invalid SANADESK_SERVER_IP: {server_host!r}")
server_endpoint = f"{server_host}:9950"
primary_endpoint = "9950.sanacosoft.ir:9950"
public_key = "szSFCIbNPOTva22j1162DKbvJjk1kRiWMq4U3jBhKNU="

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
    f'pub const RENDEZVOUS_SERVERS: &[&str] = &["{primary_endpoint}", "{server_endpoint}"];',
)
patch(
    "libs/hbb_common/src/config.rs",
    'pub const RS_PUB_KEY: &str = "OeVuKk5nlHiXp+APNn0Y3pC1Iwpwn44JGqrQCsWqmBw=";',
    f'pub const RS_PUB_KEY: &str = "{public_key}";',
)

# SanaDesk uses a fixed DNS endpoint list compiled into the client. Ignore old
# per-profile custom server choices, executable metadata and cached latency
# selection so an IP move is handled by updating DNS, not by reinstalling clients.
patch(
    "libs/hbb_common/src/config.rs",
    """    pub fn get_rendezvous_server() -> String {
        let mut rendezvous_server = EXE_RENDEZVOUS_SERVER.read().unwrap().clone();
        if rendezvous_server.is_empty() {
            rendezvous_server = Self::get_option("custom-rendezvous-server");
        }
        if rendezvous_server.is_empty() {
            rendezvous_server = PROD_RENDEZVOUS_SERVER.read().unwrap().clone();
        }
        if rendezvous_server.is_empty() {
            rendezvous_server = CONFIG2.read().unwrap().rendezvous_server.clone();
        }
        if rendezvous_server.is_empty() {
            rendezvous_server = Self::get_rendezvous_servers()
                .drain(..)
                .next()
                .unwrap_or_default();
        }
        if !rendezvous_server.contains(':') {
            rendezvous_server = format!("{rendezvous_server}:{RENDEZVOUS_PORT}");
        }
        rendezvous_server
    }""",
    """    pub fn get_rendezvous_server() -> String {
        RENDEZVOUS_SERVERS.first().copied().unwrap_or("").to_owned()
    }""",
)
patch(
    "libs/hbb_common/src/config.rs",
    """    pub fn get_rendezvous_servers() -> Vec<String> {
        let s = EXE_RENDEZVOUS_SERVER.read().unwrap().clone();
        if !s.is_empty() {
            return vec![s];
        }
        let s = Self::get_option("custom-rendezvous-server");
        if !s.is_empty() {
            return vec![s];
        }
        let s = PROD_RENDEZVOUS_SERVER.read().unwrap().clone();
        if !s.is_empty() {
            return vec![s];
        }
        let serial_obsolute = CONFIG2.read().unwrap().serial > SERIAL;
        if serial_obsolute {
            let ss: Vec<String> = Self::get_option("rendezvous-servers")
                .split(',')
                .filter(|x| x.contains('.'))
                .map(|x| x.to_owned())
                .collect();
            if !ss.is_empty() {
                return ss;
            }
        }
        return RENDEZVOUS_SERVERS.iter().map(|x| x.to_string()).collect();
    }""",
    """    pub fn get_rendezvous_servers() -> Vec<String> {
        RENDEZVOUS_SERVERS.iter().map(|server| server.to_string()).collect()
    }""",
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

# SanaDesk uses one pinned self-hosted server identity. Ignore stale keys left in
# upgraded RustDesk profiles or executable metadata, which otherwise override
# RS_PUB_KEY and make the rendezvous server reject connections with LICENSE_MISMATCH.
common_path = root / "src/common.rs"
if not common_path.is_file():
    raise SystemExit(f"ERROR: required client key resolver not found: {common_path}")
common_text = common_path.read_text(encoding="utf-8")
new_get_key = """/// SanaDesk is pinned to one self-hosted rendezvous identity. Ignore stale
/// RustDesk/custom keys from upgraded profiles or executable metadata.
pub async fn get_key(_sync: bool) -> String {
    config::RS_PUB_KEY.to_owned()
}
"""
common_text, replacements = re.subn(
    r"pub async fn get_key\(sync: bool\) -> String \{.*?\n\}\n(?=\s*pub fn pk_to_fingerprint)",
    new_get_key + "\n",
    common_text,
    count=1,
    flags=re.S,
)
if replacements != 1:
    raise SystemExit(f"ERROR: expected one get_key resolver in src/common.rs, found {replacements}")
common_path.write_text(common_text, encoding="utf-8", newline="")
print("PATCHED: src/common.rs (force the pinned SanaDesk public key)")

# The open-source SanaDesk ID/Relay server does not expose RustDesk's Pro HTTP
# API. Never silently send account, address-book or audit requests to admin.rustdesk.com
# or to an inferred HTTP port beside the ID server. An explicitly configured,
# non-public API endpoint is still supported.
common_text = common_path.read_text(encoding="utf-8")
# Ignore Windows executable-license host overrides. SanaDesk's server address
# is the compiled DNS endpoint list; old EXE metadata must not redirect clients.
license_host_override = """    #[cfg(windows)]
    if let Ok(lic) = crate::platform::get_license_from_exe_name() {
        if !lic.host.is_empty() {
            a = lic.host;
        }
    }
"""
if common_text.count(license_host_override) != 1:
    raise SystemExit("ERROR: expected one Windows executable-host override in get_rendezvous_server")
common_text = common_text.replace(
    license_host_override,
    "    // SanaDesk always uses its compiled DNS endpoint list; ignore old executable host metadata.\n",
    1,
)
common_path.write_text(common_text, encoding="utf-8", newline="")
print("PATCHED: src/common.rs (ignore stale executable rendezvous-host override)")
new_api_resolver = """fn get_api_server_(api: String, _custom: String) -> String {
    #[cfg(windows)]
    if let Ok(lic) = crate::platform::windows::get_license_from_exe_name() {
        if !lic.api.is_empty() && !is_public(&lic.api) {
            return lic.api.clone();
        }
    }
    if !api.is_empty() && !is_public(&api) {
        return api;
    }
    String::new()
}
"""
common_text, api_replacements = re.subn(
    r"fn get_api_server_\(api: String, custom: String\) -> String \{.*?\n\}\n",
    new_api_resolver + "\n",
    common_text,
    count=1,
    flags=re.S,
)
if api_replacements != 1:
    raise SystemExit(f"ERROR: could not isolate the RustDesk API fallback resolver: {api_replacements}")
old_public_server = """pub fn using_public_server() -> bool {
    crate::get_custom_rendezvous_server(get_option("custom-rendezvous-server")).is_empty()
}"""
if common_text.count(old_public_server) != 1:
    raise SystemExit("ERROR: expected one public-server detection function")
common_text = common_text.replace(
    old_public_server,
    """pub fn using_public_server() -> bool {
    false
}""",
    1,
)
common_path.write_text(common_text, encoding="utf-8", newline="")
host_start = common_text.find("pub async fn get_rendezvous_server")
host_end = common_text.find("#[inline]", host_start)
host_body = common_text[host_start:host_end]
if host_start < 0 or host_end < 0 or "lic.host" in host_body or "get_license_from_exe_name" in host_body:
    raise SystemExit("ERROR: stale Windows executable host override remains active in SanaDesk")

api_start = common_text.find("fn get_api_server_")
api_end = common_text.find("pub fn is_public", api_start)
api_body = common_text[api_start:api_end]
if api_start < 0 or api_end < 0 or "admin.rustdesk.com" in api_body or "increase_port" in api_body:
    raise SystemExit("ERROR: RustDesk public API fallback or inferred ID-server API port remains active")
config_path = root / "libs/hbb_common/src/config.rs"
config_text = config_path.read_text(encoding="utf-8")
for obsolete in (
    "EXE_RENDEZVOUS_SERVER.read().unwrap().clone()",
    'Self::get_option("custom-rendezvous-server")',
    "CONFIG2.read().unwrap().rendezvous_server.clone()",
):
    if obsolete in config_text[config_text.find("pub fn get_rendezvous_server()"):config_text.find("pub fn reset_online()")]:
        raise SystemExit(f"ERROR: legacy rendezvous override remains active in SanaDesk client: {obsolete}")
if 'pub fn using_public_server() -> bool {\n    false\n}' not in common_text:
    raise SystemExit("ERROR: SanaDesk is still classified as using the public RustDesk server")
print("PATCHED: src/common.rs (disable implicit RustDesk Pro API/public-server fallback)")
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
    f'"{primary_endpoint}"',
    f'"{server_endpoint}"',
    f'"{public_key}"',
    "RENDEZVOUS_PORT: i32 = 9950",
    "RELAY_PORT: i32 = 9951",
    "WS_RENDEZVOUS_PORT: i32 = 9952",
    "WS_RELAY_PORT: i32 = 9953",
    "pub fn get_rendezvous_server() -> String {\n        RENDEZVOUS_SERVERS.first().copied().unwrap_or(\"\").to_owned()\n    }",
    "pub fn get_rendezvous_servers() -> Vec<String> {\n        RENDEZVOUS_SERVERS.iter().map(|server| server.to_string()).collect()\n    }",
    'RwLock::new("SanaDesk".to_owned())',
]
missing = [item for item in required if item not in config]
if missing:
    raise SystemExit("ERROR: SanaDesk post-patch validation failed: " + "; ".join(missing))
print(f"SUCCESS: SanaDesk endpoints verified; primary ID={primary_endpoint}, backup ID={server_endpoint}, relay port=9951.")
common = (root / "src/common.rs").read_text(encoding="utf-8")
start = common.find("pub async fn get_key")
end = common.find("pub fn pk_to_fingerprint", start)
if start < 0 or end < 0 or "config::RS_PUB_KEY.to_owned()" not in common[start:end] or 'Config::get_option("key")' in common[start:end]:
    raise SystemExit("ERROR: stale custom key override remains reachable in SanaDesk")

print("The public key is embedded in the client defaults; stale local keys are ignored and the private server key is never copied.")
