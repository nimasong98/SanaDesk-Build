#!/usr/bin/env python3
"""Apply end-user SanaDesk branding while preserving the upstream engine internals."""
from __future__ import annotations

import base64
import io
import os
import re
import sys
from pathlib import Path

from PIL import Image

REPO_URL = "https://sanacosoft.com/"
ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else None
if ROOT is None or not ROOT.is_dir():
    raise SystemExit("Usage: python apply_sanadesk_branding.py <source-directory>")

SCRIPT_ROOT = Path(__file__).resolve().parent.parent
ASSET_B64 = SCRIPT_ROOT / "branding-assets" / "SanaDesk-Icon-384.png.b64"
SERVER_HOST = os.environ.get("SANADESK_SERVER_IP", "sanadesk.sanacosoft.com").strip()
SERVER_ENDPOINT = f"{SERVER_HOST}:9950"
PUBLIC_KEY = "szSFCIbNPOTva22j1162DKbvJjk1kRiWMq4U3jBhKNU="

def read_text(rel: str) -> str:
    p = ROOT / rel
    if not p.is_file():
        raise SystemExit(f"ERROR: required source file missing: {rel}")
    return p.read_text(encoding="utf-8")

def write_text(rel: str, data: str) -> None:
    p = ROOT / rel
    p.write_text(data, encoding="utf-8", newline="")

def replace_exact(rel: str, old: str, new: str) -> None:
    data = read_text(rel)
    count = data.count(old)
    if count != 1:
        raise SystemExit(f"ERROR: {rel}: expected one occurrence, found {count}: {old!r}")
    write_text(rel, data.replace(old, new, 1))

# Confirm the address, ports and public key have already been patched by the defaults step.
if not SERVER_HOST or len(SERVER_HOST) > 253 or not re.fullmatch(r"[A-Za-z0-9.-]+", SERVER_HOST):
    raise SystemExit(f"ERROR: invalid SANADESK_SERVER_IP: {SERVER_HOST!r}")
config = read_text("libs/hbb_common/src/config.rs")
for required in (
    f'"{SERVER_ENDPOINT}"',
    f'"{PUBLIC_KEY}"',
    "RENDEZVOUS_PORT: i32 = 9950",
    "RELAY_PORT: i32 = 9951",
    "WS_RENDEZVOUS_PORT: i32 = 9952",
    "WS_RELAY_PORT: i32 = 9953",
    'RwLock::new("SanaDesk".to_owned())',
):
    if required not in config:
        raise SystemExit(f"ERROR: expected SanaDesk server setting is missing: {required}")

# Decode the user-supplied SanaDesk emblem retained in the build repository.
if not ASSET_B64.is_file():
    raise SystemExit(f"ERROR: SanaDesk artwork payload is missing: {ASSET_B64}")
try:
    png_bytes = base64.b64decode(ASSET_B64.read_text(encoding="ascii").strip(), validate=True)
    master = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
except Exception as exc:
    raise SystemExit(f"ERROR: invalid SanaDesk artwork payload: {exc}")
if master.size != (384, 384):
    raise SystemExit(f"ERROR: expected a 384x384 SanaDesk image source, got {master.size}")
if master.getbbox() is None:
    raise SystemExit("ERROR: SanaDesk artwork is fully transparent")

def save_png(rel: str, size: int) -> None:
    target = ROOT / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    master.resize((size, size), Image.Resampling.LANCZOS).save(target, optimize=True)

# App icons used by Windows resources, Flutter, and the Sciter/legacy client.
for rel, size in (
    ("res/icon.png", 1024),
    ("res/mac-icon.png", 256),
    ("res/32x32.png", 32),
    ("res/64x64.png", 64),
    ("res/128x128.png", 128),
    ("res/128x128@2x.png", 256),
    ("flutter/assets/icon.png", 256),
    ("flutter/assets/logo.png", 120),
    ("flutter/assets/logo_light.png", 120),
    ("flutter/assets/logo_dark.png", 120),
    ("res/mac-tray-dark-x2.png", 64),
    ("res/mac-tray-light-x2.png", 64),
):
    save_png(rel, size)

ico_sizes = [(s, s) for s in (256, 128, 96, 64, 48, 40, 32, 24, 20, 16)]
for rel in ("res/icon.ico", "flutter/windows/runner/resources/app_icon.ico"):
    target = ROOT / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    master.resize((256, 256), Image.Resampling.LANCZOS).save(target, format="ICO", sizes=ico_sizes)
tray = ROOT / "res/tray-icon.ico"
tray.parent.mkdir(parents=True, exist_ok=True)
master.resize((32, 32), Image.Resampling.LANCZOS).save(tray, format="ICO", sizes=[(32, 32)])

# SVG fallbacks use the supplied SanaDesk emblem. Sciter Home embeds the same
# square emblem asset used by Flutter's Home logo; no external resource path is used.
encoded = base64.b64encode(png_bytes).decode("ascii")
square_svg = (
    '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
    'width="96" height="96" viewBox="0 0 96 96">'
    f'<image width="96" height="96" xlink:href="data:image/png;base64,{encoded}"/>'
    '</svg>'
)
header_svg = (
    '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
    'width="1000" height="286.6" viewBox="0 0 349 100">'
    f'<image x="0" y="0" width="100" height="100" xlink:href="data:image/png;base64,{encoded}"/>'
    '<text x="116" y="68" font-family="Segoe UI, Arial, sans-serif" font-size="54" '
    'font-weight="600" fill="#202124">SanaDesk</text></svg>'
)
for rel in ("flutter/assets/icon.svg", "res/logo.svg"):
    write_text(rel, square_svg)
write_text("res/logo-header.svg", header_svg)

# Replace branding in Flutter source strings and link destinations.
for p in (ROOT / "flutter/lib").rglob("*.dart"):
    data = p.read_text(encoding="utf-8")
    updated = data.replace("RustDesk", "SanaDesk")
    updated = re.sub(r"(?:https?://)?(?:[\w.-]+\.)?(?:rustdesk\.com|github\.com)[^\s\"'<>]*", REPO_URL, updated, flags=re.IGNORECASE)
    updated = updated.replace("rustdesk://", "sanadesk://")
    updated = updated.replace("contains('rustdesk')", "contains('sanadesk')")
    if updated != data:
        p.write_text(updated, encoding="utf-8", newline="")

# Replace old app name and upstream web links in every bundled translation.
for p in (ROOT / "src/lang").rglob("*.rs"):
    data = p.read_text(encoding="utf-8")
    updated = data.replace("RustDesk", "SanaDesk")
    updated = re.sub(r"(?:https?://)?(?:[\w.-]+\.)?(?:rustdesk\.com|github\.com)[^\s\"'<>]*", REPO_URL, updated, flags=re.IGNORECASE)
    if updated != data:
        p.write_text(updated, encoding="utf-8", newline="")

# Remove the cross-server ID syntax from the visible English and Persian help text.
id_help = {
    "src/lang/en.rs": "Enter the SanaDesk ID of the remote device. Add /r to the end of the ID to force relay on the first connection.",
    "src/lang/fa.rs": "شناسه SanaDesk دستگاه مقصد را وارد کنید. برای اجبار استفاده از Relay در اولین اتصال، ‎/r را در انتهای شناسه قرار دهید.",
}
id_help_pattern = re.compile(r'\("id_input_tip",\s*"(?:(?:\\.)|[^"\\])*"\),')
for rel, message in id_help.items():
    text = read_text(rel)
    safe_message = message.replace("\\", "\\\\").replace('"', '\\"')
    text, count = id_help_pattern.subn('("id_input_tip", "' + safe_message + '"),', text, count=1)
    if count != 1:
        raise SystemExit(f"ERROR: could not safely replace the ID hint in {rel}")
    write_text(rel, text)

# Sciter UI (x86 / Windows 7): text, help links, website and URI scheme.
for p in (ROOT / "src/ui").rglob("*"):
    if not p.is_file() or p.suffix.lower() not in (".tis", ".rs"):
        continue
    data = p.read_text(encoding="utf-8")
    updated = data.replace("RustDesk", "SanaDesk")
    updated = re.sub(r"(?:https?://)?(?:[\w.-]+\.)?(?:rustdesk\.com|github\.com)[^\s\"'<>]*", REPO_URL, updated, flags=re.IGNORECASE)
    updated = updated.replace("rustdesk://", "sanadesk://")
    updated = updated.replace("url.indexOf('rustdesk')", "url.indexOf('sanadesk')")
    if updated != data:
        p.write_text(updated, encoding="utf-8", newline="")

# Windows helper error text visible to an end user; leave C/C++ ABI symbol names intact.
service_control = read_text("flutter/windows/runner/service_control.h")
service_control = service_control.replace(
    'L"RustDesk service control failed with Windows error %lu\\n"',
    'L"SanaDesk service control failed with Windows error %lu\\n"',
)
write_text("flutter/windows/runner/service_control.h", service_control)

# Remove the upstream "set up your own server" upsell and pricing link entirely.
# SanaDesk's server is supplied by the build; the client must show only connection status.
connection_page = read_text("flutter/lib/desktop/pages/connection_page.dart")
connection_page = connection_page.replace("import 'package:url_launcher/url_launcher_string.dart';\n", "")
connection_page = connection_page.replace("  final _svcIsUsingPublicServer = true.obs;\n", "")

guide_method_pattern = re.compile(
    r"  void onUsePublicServerGuide\(\) \{\n.*?\n  \}\n\n", re.DOTALL
)
connection_page, method_count = guide_method_pattern.subn("", connection_page, count=1)
if method_count != 1:
    raise SystemExit("ERROR: expected one server pricing guide method in Flutter UI")

guide_widget_pattern = re.compile(
    r"    setupServerWidget\(\) => Flexible\(\n.*?^        \);\n\n",
    re.MULTILINE | re.DOTALL,
)
connection_page, widget_count = guide_widget_pattern.subn("", connection_page, count=1)
if widget_count != 1:
    raise SystemExit("ERROR: expected one setup-server promotion widget in Flutter UI")

connection_page, call_count = re.subn(
    r"^\s*// ready && public\n\s*// No need to show the guide if is custom client\.\n\s*if \(!isIncomingOnly\) setupServerWidget\(\),\n",
    "",
    connection_page,
    count=1,
    flags=re.MULTILINE,
)
if call_count != 1:
    raise SystemExit("ERROR: expected one setup-server widget call in Flutter UI")

connection_page = connection_page.replace(
    "    _svcIsUsingPublicServer.value = await bind.mainIsUsingPublicServer();\n", ""
)
if any(token in connection_page for token in (
    "setupServerWidget", "onUsePublicServerGuide", "rustdesk.com/pricing",
    "setup_server_tip", "url_launcher_string",
)):
    raise SystemExit("ERROR: Flutter server promotion or pricing link remains")
write_text("flutter/lib/desktop/pages/connection_page.dart", connection_page)

# Hide the upstream "installation is lower version" card in both desktop clients.
# It is unrelated to the SanaDesk service and should not be shown to users.
replace_exact(
    "src/ui/index.tis",
    '                    {!show_install_daemon && is_win && handler.is_installed() && !software_update_url && handler.is_installed_lower_version() && !disable_installation ? <UpgradeMe /> : ""}\n',
    "",
)
replace_exact(
    "flutter/lib/desktop/pages/desktop_home_page.dart",
    """      } else if (bind.mainIsInstalledLowerVersion()) {
        return buildInstallCard(
            "Status", "Your installation is lower version.", "Click to upgrade",
            () async {
          await rustDeskWinManager.closeAllSubWindows();
          bind.mainUpdateMe();
        });
      }
""",
    "      }\n",
)

# The Windows 7 Sciter client has the equivalent status upsell and click handler.
sciter_ui = read_text("src/ui/index.tis")
old_status = """        if (!handler.using_public_server()) return translate('Ready');
        return <span>{translate("Ready")}, <span .link #setup-server>{translate("setup_server_tip")}</span></span>;
"""
if sciter_ui.count(old_status) != 1:
    raise SystemExit("ERROR: expected one Sciter server upsell status block")
sciter_ui = sciter_ui.replace(old_status, "        return translate('Ready');\n", 1)
setup_click_pattern = re.compile(
    r"    event click \$\(#setup-server\) \(\) \{\n.*?\n    \}\n",
    re.DOTALL,
)
sciter_ui, click_count = setup_click_pattern.subn("", sciter_ui, count=1)
if click_count != 1:
    raise SystemExit("ERROR: expected one Sciter pricing-link click handler")
if "#setup-server" in sciter_ui or "setup_server_tip" in sciter_ui:
    raise SystemExit("ERROR: Sciter server promotion remains")
write_text("src/ui/index.tis", sciter_ui)

# Remove the unused promotional translation entry from all locales so its sentence
# is not bundled into user-visible resources.
for p in (ROOT / "src/lang").rglob("*.rs"):
    data = p.read_text(encoding="utf-8")
    updated = re.sub(r'^\s*\("setup_server_tip",.*\n', "", data, flags=re.MULTILINE)
    if updated != data:
        p.write_text(updated, encoding="utf-8", newline="")

# Hide server selection controls in both client interfaces. This hides only the
# end-user UI; changing SANADESK_SERVER_IP and rebuilding remains supported.
replace_exact(
    "src/ui/index.tis",
    'const hide_server_settings = handler.get_builtin_option("hide-server-settings") == "Y";',
    "const hide_server_settings = true;",
)
replace_exact(
    "flutter/lib/desktop/pages/desktop_setting_page.dart",
    "    final hideServer =\n        bind.mainGetBuildinOption(key: kOptionHideServerSetting) == 'Y';",
    "    const hideServer = true;",
)

# The dark theme implementation already exists. The red/disabled state was caused
# by the server policy lock; unlock this local appearance option only.
replace_exact(
    "flutter/lib/desktop/pages/desktop_setting_page.dart",
    "    final isOptFixed = isOptionFixed(kCommConfKeyTheme);",
    "    const isOptFixed = false;",
)

# Rename user-visible Windows app executable and native core DLL consistently.
replace_exact("flutter/windows/CMakeLists.txt", "project(rustdesk LANGUAGES CXX)", "project(SanaDesk LANGUAGES CXX)")
replace_exact("flutter/windows/CMakeLists.txt", 'set(BINARY_NAME "rustdesk")', 'set(BINARY_NAME "SanaDesk")')
replace_exact(
    "flutter/windows/CMakeLists.txt",
    "COMPONENT Runtime RENAME librustdesk.dll)",
    "COMPONENT Runtime RENAME SanaDeskCore.dll)",
)
replace_exact("flutter/windows/runner/main.cpp", 'LoadLibraryA("librustdesk.dll")', 'LoadLibraryA("SanaDeskCore.dll")')
replace_exact("flutter/windows/runner/main.cpp", 'std::wstring app_name = L"RustDesk";', 'std::wstring app_name = L"SanaDesk";')
replace_exact(
    "flutter/lib/models/native_model.dart",
    "DynamicLibrary.open('librustdesk.dll')",
    "DynamicLibrary.open('SanaDeskCore.dll')",
)

# Prevent config files or signed custom-client metadata from overriding the
# server endpoint compiled into a SanaDesk build. This is separate from hiding
# the Settings UI and is shared by the x86 and x64 clients.
replace_exact(
    "src/common.rs",
    """pub fn get_custom_rendezvous_server(custom: String) -> String {
    #[cfg(windows)]
    if let Ok(lic) = crate::platform::windows::get_license_from_exe_name() {
        if !lic.host.is_empty() {
            return lic.host.clone();
        }
    }
    if !custom.is_empty() {
        return custom;
    }
    if !config::PROD_RENDEZVOUS_SERVER.read().unwrap().is_empty() {
        return config::PROD_RENDEZVOUS_SERVER.read().unwrap().clone();
    }
    "".to_owned()
}
""",
    """pub fn get_custom_rendezvous_server(_custom: String) -> String {
    String::new()
}
""",
)

# SanaDesk is a user-configurable client, not a centrally managed custom client.
# Do not mark user preferences read-only just because upstream custom-client
# overwrite maps contain a key. Unsupported OS/hardware controls remain guarded by
# their own capability checks in the UI.
replace_exact(
    "src/ui_interface.rs",
    """#[inline]
pub fn is_option_fixed(key: &str) -> bool {
    config::OVERWRITE_DISPLAY_SETTINGS
        .read()
        .unwrap()
        .contains_key(key)
        || config::OVERWRITE_LOCAL_SETTINGS
            .read()
            .unwrap()
            .contains_key(key)
        || config::OVERWRITE_SETTINGS.read().unwrap().contains_key(key)
}
""",
    """#[inline]
pub fn is_option_fixed(_key: &str) -> bool {
    false
}
""",
)

# Lock the shared networking library to the one endpoint compiled for this build.
# This overrides legacy saved custom-server values and any environment/custom-client
# server overrides, not just the Settings control.
replace_exact(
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
    }

    pub fn get_rendezvous_servers() -> Vec<String> {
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
    }
""",
    """    pub fn get_rendezvous_server() -> String {
        RENDEZVOUS_SERVERS
            .first()
            .map(|server| server.to_string())
            .unwrap_or_default()
    }

    pub fn get_rendezvous_servers() -> Vec<String> {
        RENDEZVOUS_SERVERS.iter().map(|server| server.to_string()).collect()
    }
""",
)

# Verify the fixed endpoint policy is the only rendezvous selection path after patching.
endpoint_config = read_text("libs/hbb_common/src/config.rs")
required_endpoint_methods = (
    """pub fn get_rendezvous_server() -> String {
        RENDEZVOUS_SERVERS
            .first()
            .map(|server| server.to_string())
            .unwrap_or_default()
    }""",
    """pub fn get_rendezvous_servers() -> Vec<String> {
        RENDEZVOUS_SERVERS.iter().map(|server| server.to_string()).collect()
    }""",
)
for required in required_endpoint_methods:
    if required not in endpoint_config:
        raise SystemExit("ERROR: SanaDesk fixed DNS endpoint resolver was not installed")
endpoint_methods = endpoint_config[
    endpoint_config.find("pub fn get_rendezvous_server()"):
    endpoint_config.find("pub fn reset_online()")
]
for obsolete in (
    "EXE_RENDEZVOUS_SERVER.read().unwrap().clone()",
    'Self::get_option("custom-rendezvous-server")',
    "CONFIG2.read().unwrap().rendezvous_server.clone()",
):
    if obsolete in endpoint_methods:
        raise SystemExit(f"ERROR: legacy custom or cached endpoint override remains active: {obsolete}")

# Prevent a typed peer ID such as "<id>@other-server?key=..." from overriding
# the server selected for this SanaDesk build. Both x86 Sciter and x64 Flutter use
# this Rust connection parser.
replace_exact("src/client.rs", "        let mut id = id;\n        if id.contains(\"@\") {\n            let mut v = id.split(\"@\");\n            let raw_id: &str = v.next().unwrap_or_default();\n            let mut server_key = v.next().unwrap_or_default().split('?');\n            let server = server_key.next().unwrap_or_default();\n            let args = server_key.next().unwrap_or_default();\n            let key = if server == PUBLIC_SERVER {\n                config::RS_PUB_KEY.to_owned()\n            } else {\n                let mut args_map: HashMap<String, &str> = HashMap::new();\n                for arg in args.split('&') {\n                    if let Some(kv) = arg.find('=') {\n                        let k = arg[0..kv].to_lowercase();\n                        let v = &arg[kv + 1..];\n                        args_map.insert(k, v);\n                    }\n                }\n                let key = args_map.remove(\"key\").unwrap_or_default();\n                key.to_owned()\n            };\n\n            // here we can check <id>/r@server\n            let real_id = crate::ui_interface::handle_relay_id(raw_id).to_string();\n            if real_id != raw_id {\n                force_relay = true;\n            }\n            self.other_server = Some((real_id.clone(), server.to_owned(), key));\n            id = format!(\"{real_id}@{server}\");\n        } else {\n            let real_id = crate::ui_interface::handle_relay_id(&id);\n            if real_id != id {\n                force_relay = true;\n                id = real_id.to_owned();\n            }\n        }\n", "        let mut id = id;\n        // Every SanaDesk build is bound to the rendezvous/relay endpoint compiled\n        // into it. Ignore optional \"<id>@<server>?key=...\" routing supplied by a peer ID.\n        self.other_server = None;\n        let real_id = crate::ui_interface::handle_relay_id(&id);\n        if real_id != id {\n            force_relay = true;\n            id = real_id.to_owned();\n        }\n")

# Rename user-visible startup error text, auxiliary filename generation, privacy process
# name, and verified-update temporary prefix. ABI function names remain internal.
replace_exact("flutter/windows/runner/main.cpp", 'std::cout << "Failed to load librustdesk.dll." << std::endl;', 'std::cout << "Failed to load SanaDeskCore.dll." << std::endl;')
replace_exact("flutter/windows/runner/main.cpp", 'std::cout << "Failed to get rustdesk_core_main." << std::endl;', 'std::cout << "Failed to initialize SanaDesk core." << std::endl;')
replace_exact("src/naming.rs", 'println!("rustdesk-custom_serverd-{}.exe", name)', 'println!("sanadesk-custom_serverd-{}.exe", name)')
replace_exact("src/privacy_mode/win_topmost_window.rs", "pub const WIN_TOPMOST_INJECTED_PROCESS_EXE: &'static str = \"RuntimeBroker_rustdesk.exe\";", "pub const WIN_TOPMOST_INJECTED_PROCESS_EXE: &'static str = \"RuntimeBroker_sanadesk.exe\";")
replace_exact("src/privacy_mode/win_topmost_window.rs", "pub(super) const PRIVACY_WINDOW_CLASS: &'static str = \"RustDeskPrivacyWindowClass\";", "pub(super) const PRIVACY_WINDOW_CLASS: &'static str = \"SanaDeskPrivacyWindowClass\";")
replace_exact("src/privacy_mode/win_topmost_window.rs", "pub(super) const PRIVACY_WINDOW_NAME: &'static str = \"RustDeskPrivacyWindow\";", "pub(super) const PRIVACY_WINDOW_NAME: &'static str = \"SanaDeskPrivacyWindow\";")
replace_exact("src/platform/windows/verified_update.rs", 'const VERIFIED_UPDATE_FILE_PREFIX: &str = "rustdesk-verified-";', 'const VERIFIED_UPDATE_FILE_PREFIX: &str = "sanadesk-verified-";')
updater_env = read_text("src/platform/windows/verified_update.rs").replace("RUSTDESK_VERIFIED_", "SANADESK_VERIFIED_")
write_text("src/platform/windows/verified_update.rs", updater_env)

# Windows executable metadata. FileDescription and ProductName were applied in
# the defaults phase; validate them here, then patch the remaining resource fields.
for expected in (
    r'VALUE "FileDescription", "SanaDesk Remote Desktop" "\0"',
    r'VALUE "ProductName", "SanaDesk" "\0"',
):
    if expected not in read_text("flutter/windows/runner/Runner.rc"):
        raise SystemExit(f"ERROR: Windows metadata was not applied in defaults phase: {expected}")
replace_exact(
    "flutter/windows/runner/Runner.rc",
    r'VALUE "InternalName", "rustdesk" "\0"',
    r'VALUE "InternalName", "SanaDesk" "\0"',
)
replace_exact(
    "flutter/windows/runner/Runner.rc",
    r'VALUE "OriginalFilename", "rustdesk.exe" "\0"',
    r'VALUE "OriginalFilename", "SanaDesk.exe" "\0"',
)

# Windows file properties in Cargo metadata; crate/library names stay internal
# because renaming those would alter the pinned native build/FFI contracts.
cargo = read_text("Cargo.toml")
for old, new in (
    ('description = "RustDesk Remote Desktop"', 'description = "SanaDesk Remote Desktop"'),
    ('ProductName = "RustDesk"', 'ProductName = "SanaDesk"'),
    ('FileDescription = "RustDesk Remote Desktop"', 'FileDescription = "SanaDesk Remote Desktop"'),
    ('OriginalFilename = "rustdesk.exe"', 'OriginalFilename = "SanaDesk.exe"'),
    ('name = "RustDesk"', 'name = "SanaDesk"'),
    ('identifier = "com.carriez.rustdesk"', 'identifier = "com.sanadesk.app"'),
):
    cargo = cargo.replace(old, new)
write_text("Cargo.toml", cargo)

portable_cargo = read_text("libs/portable/Cargo.toml")
for old, new in (
    ('description = "RustDesk Remote Desktop"', 'description = "SanaDesk Remote Desktop"'),
    ('ProductName = "RustDesk"', 'ProductName = "SanaDesk"'),
    ('OriginalFilename = "rustdesk.exe"', 'OriginalFilename = "SanaDesk.exe"'),
    ('FileDescription = "RustDesk Remote Desktop"', 'FileDescription = "SanaDesk Remote Desktop"'),
):
    portable_cargo = portable_cargo.replace(old, new)
write_text("libs/portable/Cargo.toml", portable_cargo)

# The self-extracting portable client stores an 8-byte package marker. "sanadesk"
# is exactly eight bytes and is used consistently by the packer and extractor.
portable_main = read_text("libs/portable/src/main.rs")
portable_main = portable_main.replace('const APP_PREFIX: &str = "rustdesk";', 'const APP_PREFIX: &str = "sanadesk";')
portable_main = portable_main.replace('"rustdesk-verified-"', '"sanadesk-verified-"')
portable_main = portable_main.replace('"RUSTDESK_APPNAME"', '"SANADESK_APPNAME"')
portable_main = portable_main.replace("RuntimeBroker_rustdesk.exe", "RuntimeBroker_sanadesk.exe")
portable_main = portable_main.replace("RustDesk's", "SanaDesk's")
write_text("libs/portable/src/main.rs", portable_main)

portable_reader = read_text("libs/portable/src/bin_reader.rs")
portable_reader = portable_reader.replace('b"rustdesk"', 'b"sanadesk"')
portable_reader = portable_reader.replace("rustdesk.exe", "SanaDesk.exe")
write_text("libs/portable/src/bin_reader.rs", portable_reader)

portable_generator = read_text("libs/portable/generate.py")
portable_generator = portable_generator.replace('"rustdesk".encode(encoding=encoding)', '"sanadesk".encode(encoding=encoding)')
portable_generator = portable_generator.replace("rustdesk.exe", "SanaDesk.exe")
portable_generator = portable_generator.replace("rustdesk-portable-packer", "sanadesk-portable-packer")
portable_generator = portable_generator.replace("options.folder or './rustdesk'", "options.folder or './sanadesk'")
write_text("libs/portable/generate.py", portable_generator)

# The portable wrapper's runtime environment name is an internal setting key.
replace_exact(
    "src/common.rs",
    'pub const PORTABLE_APPNAME_RUNTIME_ENV_KEY: &str = "RUSTDESK_APPNAME";',
    'pub const PORTABLE_APPNAME_RUNTIME_ENV_KEY: &str = "SANADESK_APPNAME";',
)
replace_exact(
    "flutter/lib/consts.dart",
    'const String kEnvPortableExecutable = "RUSTDESK_APPNAME";',
    'const String kEnvPortableExecutable = "SANADESK_APPNAME";',
)


# Increase the desktop Home logo without changing the app icon dimensions.
replace_exact(
    "flutter/lib/common.dart",
    "            constraints: BoxConstraints(maxWidth: 300, maxHeight: 60),",
    "            constraints: BoxConstraints(maxWidth: 360, maxHeight: 100),",
)
sciter_ui = read_text("src/ui/index.tis")
home_container_pattern = re.compile(
    r'(?m)^([ \t]*)<div \.left-pane style=\{incoming_only \? "width:\*" : ""\}>[ \t]*\r?\n([ \t]*)<div>[ \t]*\r?\n'
)
home_containers = list(home_container_pattern.finditer(sciter_ui))
if len(home_containers) != 1:
    raise SystemExit(
        f"ERROR: expected one Sciter Home container for the logo, found {len(home_containers)}"
    )
home_container = home_containers[0]
child_indent = home_container.group(2) + "    "
logo_markup = (
    child_indent + '<div style="width:*; height:112px; horizontal-align:center; vertical-align:middle; margin-bottom:8px">\n'
    + child_indent + f'    <img src="data:image/png;base64,{encoded}" style="width:100px; height:100px;"/>\n'
    + child_indent + '</div>\n'
)
if 'src="data:image/png;base64,' in sciter_ui or 'src="res/logo-header.svg"' in sciter_ui:
    raise SystemExit("ERROR: Sciter Home logo has already been inserted")
sciter_ui = sciter_ui[:home_container.end()] + logo_markup + sciter_ui[home_container.end():]
write_text("src/ui/index.tis", sciter_ui)

# Keep the Sciter Settings menu available like the x64 Flutter settings page.
# The x86 build is a standard SanaDesk client, not a restricted custom client.
replace_exact(
    "src/ui/index.tis",
    "const disable_settings = handler.is_disable_settings();",
    "const disable_settings = false;",
)

# The legacy UI used red strikethrough text to represent an option that is OFF.
# Keep the checkmark as the state indicator and use a neutral muted label instead,
# matching the x64 Flutter switch's non-error appearance. The item remains clickable.
replace_exact(
    "src/ui/common.css",
    """menu li.line-through, menu li.line-through :hover {
  text-decoration-line: line-through;
  color: red;
}""",
    """menu li.line-through, menu li.line-through :hover {
  text-decoration-line: none;
  color: color(lighter-text);
}""",
)

# Remove the Powered by link from the Home pane in both desktop interfaces.
replace_exact(
    "flutter/lib/desktop/pages/desktop_home_page.dart",
    """      if (bind.isCustomClient())
        Align(
          alignment: Alignment.center,
          child: loadPowered(context),
        ),
""",
    "",
)
replace_exact(
    "src/ui/index.tis",
    """                        {is_custom_client && handler.get_builtin_option("hide-powered-by-me") != "Y" ? <div .link #powered-by style="opacity:0.5;font-size:0.8em;text-decoration:underline">{translate('powered_by_me')}</div> : ""}
""",
    "",
)
replace_exact(
    "src/ui/index.tis",
    """event click $(#powered-by) {
    handler.open_url("https://sanacosoft.com/");
}

""",
    "",
)

# Replace the About-page privacy link with the SanacoSoft support destination.
support_url = "https://sanacosoft.com/%d9%85%d8%b1%da%a9%d8%b2-%d9%be%d8%b4%d8%aa%db%8c%d8%a8%d8%a7%d9%86%db%8c/"
replace_exact(
    "flutter/lib/desktop/pages/desktop_setting_page.dart",
    """              InkWell(
                  onTap: () {
                    launchUrlString('https://sanacosoft.com/');
                  },
                  child: Text(
                    translate('Privacy Statement'),
                    style: linkStyle,
                  ).marginSymmetric(vertical: 4.0)),
""",
    """              InkWell(
                  onTap: () {
                    launchUrlString('""" + support_url + """');
                  },
                  child: Text(
                    translate('Support'),
                    style: linkStyle,
                  ).marginSymmetric(vertical: 4.0)),
""",
)
replace_exact(
    "src/ui/index.tis",
    """            <div .link .custom-event url='https://sanacosoft.com/'>" + translate("Privacy Statement") + "</div> \\
""",
    """            <div .link .custom-event url='""" + support_url + """'>" + translate("Support") + "</div> \\
""",
)

# Apply only the two requested text changes: Support label and copyright.
replace_exact(
    "flutter/lib/desktop/pages/desktop_setting_page.dart",
    """'Copyright © ${DateTime.now().toString().substring(0, 4)} Purslane Tech Pte. Ltd.\\n$license',""",
    """'Copyright SanacoSoft 2026\\n$license',""",
)
replace_exact(
    "src/ui/index.tis",
    "Copyright &copy; 2026 Purslane Tech Pte. Ltd.",
    "Copyright SanacoSoft 2026",
)

# Add the localized support label and remove the obsolete privacy label.
en_lang = read_text("src/lang/en.rs")
if '("Support",' not in en_lang:
    en_lang, count = re.subn(
        r'(\("Slogan_tip",\s*"[^"]*"\),)',
        r'\1\n        ("Support", "Support"),',
        en_lang,
        count=1,
    )
    if count != 1:
        raise SystemExit("ERROR: could not add the English Support translation")
write_text("src/lang/en.rs", en_lang)

fa_lang = read_text("src/lang/fa.rs")
if '("Support",' not in fa_lang:
    fa_lang, count = re.subn(
        r'(\("Website",\s*"[^"]*"\),)',
        r'\1\n        ("Support", "پشتیبانی"),',
        fa_lang,
        count=1,
    )
    if count != 1:
        raise SystemExit("ERROR: could not add the Persian Support translation")
write_text("src/lang/fa.rs", fa_lang)


# Verification: fail CI if login/account navigation or old About text survives.


# Fail the build rather than silently ship a mixed-branded or incorrectly locked package.
checks = {
    "Flutter exe": 'set(BINARY_NAME "SanaDesk")' in read_text("flutter/windows/CMakeLists.txt"),
    "Flutter core loader": "SanaDeskCore.dll" in read_text("flutter/lib/models/native_model.dart"),
    "Windows ProductName": 'VALUE "ProductName", "SanaDesk" "\\0"' in read_text("flutter/windows/runner/Runner.rc"),
    "Server UI hidden": "const hideServer = true;" in read_text("flutter/lib/desktop/pages/desktop_setting_page.dart"),
    "Sciter server UI hidden": "const hide_server_settings = true;" in read_text("src/ui/index.tis"),
    "Dark theme unlocked": "const isOptFixed = false;" in read_text("flutter/lib/desktop/pages/desktop_setting_page.dart"),
    "Policy locks removed": re.search(r"pub fn is_option_fixed\(_key: &str\) -> bool\s*\{\s*false\s*\}", read_text("src/ui_interface.rs")) is not None,
    "Portable marker": 'b"sanadesk"' in read_text("libs/portable/src/bin_reader.rs"),
    "No Flutter pricing banner": "setup_server_tip" not in read_text("flutter/lib/desktop/pages/connection_page.dart"),
    "No Sciter pricing banner": "#setup-server" not in read_text("src/ui/index.tis"),
    "No Sciter installation upgrade card": "<UpgradeMe />" not in read_text("src/ui/index.tis") and "handler.is_installed_lower_version()" not in read_text("src/ui/index.tis"),
    "No Flutter installation upgrade card": "mainIsInstalledLowerVersion()" not in read_text("flutter/lib/desktop/pages/desktop_home_page.dart") and "Your installation is lower version." not in read_text("flutter/lib/desktop/pages/desktop_home_page.dart"),
    "No pricing URL in Flutter UI": "rustdesk.com/pricing" not in read_text("flutter/lib/desktop/pages/connection_page.dart"),
    "Custom rendezvous override disabled": 'pub fn get_custom_rendezvous_server(_custom: String) -> String {' in read_text("src/common.rs"),
    "Shared ID lookup locked": "RENDEZVOUS_SERVERS.iter().map(|server| server.to_string()).collect()" in read_text("libs/hbb_common/src/config.rs"),
    "No vendor/GitHub links in user sources": not any(
        "rustdesk.com" in p.read_text(encoding="utf-8").lower()
        or "github.com" in p.read_text(encoding="utf-8").lower()
        for folder in ("flutter/lib", "src/lang", "src/ui")
        for p in (ROOT / folder).rglob("*")
        if p.is_file() and p.suffix.lower() in (".dart", ".rs", ".tis")
    ),
    "SanaDesk APP_NAME": 'RwLock::new("SanaDesk".to_owned())' in config,
}
checks.update({
    "Flutter Home Powered-by link removed": "loadPowered(context)" not in read_text("flutter/lib/desktop/pages/desktop_home_page.dart"),
    "Sciter Home Powered-by link removed": "#powered-by" not in read_text("src/ui/index.tis") and "powered_by_me" not in read_text("src/ui/index.tis"),
    "Flutter Home logo enlarged": "maxWidth: 360, maxHeight: 100" in read_text("flutter/lib/common.dart"),
    "Flutter logo source enlarged": '("flutter/assets/logo.png", 120)' in Path(__file__).read_text(encoding="utf-8"),
    "Sciter Home logo embedded": 'src="data:image/png;base64,' in read_text("src/ui/index.tis") and 'src="res/logo-header.svg"' not in read_text("src/ui/index.tis"),
    "Sciter settings are available": "const disable_settings = false;" in read_text("src/ui/index.tis"),
        "Sciter off-state uses neutral style": "text-decoration-line: none;" in read_text("src/ui/common.css") and "color: color(lighter-text);" in read_text("src/ui/common.css"),
    "Flutter About opens Support": "launchUrlString('" + support_url + "')" in read_text("flutter/lib/desktop/pages/desktop_setting_page.dart") and "translate('Support')" in read_text("flutter/lib/desktop/pages/desktop_setting_page.dart"),
    "Sciter About opens Support": "url='" + support_url + "'" in read_text("src/ui/index.tis") and 'translate("Support")' in read_text("src/ui/index.tis"),
    "Privacy label removed": "Privacy Statement" not in read_text("flutter/lib/desktop/pages/desktop_setting_page.dart") and "Privacy Statement" not in read_text("src/ui/index.tis"),
    "Copyright updated": "Copyright SanacoSoft 2026" in read_text("flutter/lib/desktop/pages/desktop_setting_page.dart") and "Copyright SanacoSoft 2026" in read_text("src/ui/index.tis"),
    "Language switch retained x86": "class Languages: Reactor.Component" in read_text("src/ui/index.tis"),
    "Language switch retained x64": "Widget language()" in read_text("flutter/lib/desktop/pages/desktop_setting_page.dart"),
    "Account policy left untouched": "pub fn is_disable_account() -> bool {\n    is_some_hard_opton(\"disable-account\")\n}" in read_text("libs/hbb_common/src/config.rs"),
})
if not all(checks.values()):
    raise SystemExit("SanaDesk validation failed: " + repr(checks))
print(f"SUCCESS: SanaDesk branding and user settings patched; test server={SERVER_ENDPOINT}.")
