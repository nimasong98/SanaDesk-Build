#!/usr/bin/env python3
"""Rebrand the upstream RustDesk Server Tauri desktop UI for SanaDesk."""
from __future__ import annotations
import argparse
import re
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("server_source", type=Path)
parser.add_argument("--server-ip", default="9951.sanacosoft.ir", help="Stable Relay DNS hostname or IP advertised by the ID server")
args = parser.parse_args()
root = args.server_source.resolve()
host = args.server_ip.strip()
if not host or len(host) > 253 or not re.fullmatch(r"[A-Za-z0-9.-]+", host):
    raise SystemExit(f"Invalid server IP/hostname: {host!r}")

def read(rel: str) -> str:
    p = root / rel
    if not p.is_file():
        raise SystemExit(f"Required upstream UI file is missing: {p}")
    return p.read_text(encoding="utf-8-sig")

def write(rel: str, data: str) -> None:
    (root / rel).write_text(data, encoding="utf-8", newline="")

def replace_once(rel: str, old: str, new: str, expected: int = 1) -> None:
    data = read(rel)
    count = data.count(old)
    if count != expected:
        raise SystemExit(f"{rel}: expected {expected} occurrence(s), found {count}: {old!r}")
    write(rel, data.replace(old, new))

replace_once("ui/html/index.html", "<title>RustDesk Server</title>", "<title>SanaDesk Server</title>")
replace_once("ui/tauri.conf.json", '"productName": "rustdesk_server"', '"productName": "SanaDesk Server"')
replace_once("ui/tauri.conf.json", '"identifier": "rustdesk.server"', '"identifier": "com.sanadesk.server"')
replace_once("ui/tauri.conf.json", '"title": "RustDesk Server"', '"title": "SanaDesk Server"')
replace_once(
    "ui/tauri.conf.json",
    '"$RESOURCE/bin/.env",\n          "$RESOURCE/logs/*"',
    '"$RESOURCE/.env",\n          "$RESOURCE/logs/*"',
)
replace_once("ui/Cargo.toml", 'description = "rustdesk server gui"', 'description = "SanaDesk server desktop manager"')
replace_once("ui/Cargo.toml", 'name = "rustdesk_server"', 'name = "sanadesk_server"')
replace_once("ui/Cargo.toml", 'authors = ["elilchen"]', 'authors = ["SanaDesk"]')
replace_once("ui/src/main.rs", "use rustdesk_server::{", "use sanadesk_server::{")
replace_once("Cargo.toml", 'authors = ["rustdesk <info@rustdesk.com>"]', 'authors = ["SanaDesk"]')
replace_once("ui/html/package.json", '"name": "rustdesk_server"', '"name": "sanadesk-server"')
replace_once("ui/src/usecase/presenter.rs", 'let mut file = "hbbs.out".to_owned();', 'let mut file = "SanaDesk-ID.out".to_owned();')

replace_once(
    "ui/html/main.js",
    "this.file = `bin/${data}`;",
    "this.file = `${data}`;",
)
replace_once(
    "ui/html/main.js",
    "# https://github.com/rustdesk/rustdesk-server#env-variables",
    "# SanaDesk server environment settings",
)

desktop_path = "ui/src/adapter/view/desktop.rs"
desktop = read(desktop_path)
desktop_replacements = {
    '"hbbs.out"': '"SanaDesk-ID.out"',
    '"hbbs.err"': '"SanaDesk-ID.err"',
    '"hbbr.out"': '"SanaDesk-Relay.out"',
    '"hbbr.err"': '"SanaDesk-Relay.err"',
    'let product = "RustDesk Server";': 'let product = "SanaDesk Server";',
}
for old, new in desktop_replacements.items():
    count = desktop.count(old)
    if count < 1:
        raise SystemExit(f"{desktop_path}: expected text not found: {old}")
    desktop = desktop.replace(old, new)
write(desktop_path, desktop)

windows_service = r'''use std::{ffi::OsStr, os::windows::process::CommandExt, process::Command};

use crate::{path, usecase::service::*};
use derive_new::new;
use windows_service::{
    service::ServiceAccess,
    service_manager::{ServiceManager, ServiceManagerAccess},
};

#[derive(Debug, new)]
pub struct WindowsDesktopService {
    #[new(value = "DesktopServiceState::Stopped")]
    pub state: DesktopServiceState,
}

impl IDesktopService for WindowsDesktopService {
    fn start(&mut self) {
        call(
            [
                "echo.",
                "bin\\SanaDesk-ID.exe --sanadesk-key-check=verify",
                "if errorlevel 1 exit /b 13",
                "%nssm% stop SanaDesk-ID",
                "%nssm% remove SanaDesk-ID confirm",
                "%nssm% stop SanaDesk-Relay",
                "%nssm% remove SanaDesk-Relay confirm",
                "if not exist logs mkdir logs",
                "echo.",
                "service\\run.cmd SanaDesk-Relay",
                "echo.",
                "service\\run.cmd SanaDesk-ID",
                "echo.",
                "@ping 127.1 -n 3 >nul",
            ]
            .join(" & "),
        );
        self.check();
    }

    fn stop(&mut self) {
        call(
            [
                "echo.",
                "%nssm% stop SanaDesk-ID",
                "%nssm% remove SanaDesk-ID confirm",
                "echo.",
                "%nssm% stop SanaDesk-Relay",
                "%nssm% remove SanaDesk-Relay confirm",
                "echo.",
                "@ping 127.1 -n 3 >nul",
            ]
            .join(" & "),
        );
        self.check();
    }

    fn restart(&mut self) {
        call(
            [
                "%nssm% stop SanaDesk-ID",
                "%nssm% restart SanaDesk-Relay",
                "%nssm% start SanaDesk-ID",
            ]
            .join(" & "),
        );
        self.check();
    }

    fn pause(&mut self) {
        call(
            [
                "echo.",
                "%nssm% stop SanaDesk-ID",
                "echo.",
                "%nssm% stop SanaDesk-Relay",
                "echo.",
                "@ping 127.1 -n 3 >nul",
            ]
            .join(" & "),
        );
        self.check();
    }

    fn check(&mut self) -> DesktopServiceState {
        self.state = match service_status("SanaDesk-ID").as_str() {
            "Running" => DesktopServiceState::Started,
            _ => DesktopServiceState::Stopped,
        };
        self.state.to_owned()
    }
}

fn call(cmd: String) {
    Command::new("cmd")
        .creation_flags(0x08000000)
        .current_dir(&path())
        .env("nssm", "service\\nssm.exe")
        .args(["/D", "/S", "/C"])
        .arg(cmd)
        .output()
        .expect("cmd exec error!");
}

fn exec<I, S>(program: S, args: I) -> String
where
    I: IntoIterator<Item = S>,
    S: AsRef<OsStr>,
{
    match Command::new(program).creation_flags(0x08000000).args(args).output() {
        Ok(out) => String::from_utf8(out.stdout).unwrap_or("".to_owned()),
        Err(e) => e.to_string(),
    }
}

fn nssm<I>(args: I) -> String
where
    I: IntoIterator<Item = String>,
{
    exec(
        format!("{}\\service\\nssm.exe", path().to_str().unwrap_or_default()),
        args,
    )
    .replace("\0", "")
    .trim()
    .to_owned()
}

fn service_status(name: &str) -> String {
    match ServiceManager::local_computer(None::<&OsStr>, ServiceManagerAccess::CONNECT) {
        Ok(manager) => match manager.open_service(name, ServiceAccess::QUERY_STATUS) {
            Ok(service) => match service.query_status() {
                Ok(status) => format!("{:?}", status.current_state),
                Err(e) => e.to_string(),
            },
            Err(e) => e.to_string(),
        },
        Err(e) => e.to_string(),
    }
}
'''
write("ui/src/adapter/service/windows.rs", windows_service)
if '"bin\\\\SanaDesk-ID.exe --sanadesk-key-check=verify"' not in windows_service:
    raise SystemExit("Tauri Start/Repair path must verify the stable root-key pair before removing existing services.")

run_cmd = r'''@echo off
setlocal EnableExtensions EnableDelayedExpansion
set "SERVICE=%~1"
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
set "NSSM=%~dp0nssm.exe"

if /I "%SERVICE%"=="SanaDesk-ID" (
    set "BINARY=SanaDesk-ID.exe"
    set "ARGS=-p 9950 -r __SANADESK_SERVER_IP__:9951"
    set "DISPLAY=SanaDesk ID Server"
    set "DESCRIPTION=SanaDesk ID and rendezvous server"
) else if /I "%SERVICE%"=="SanaDesk-Relay" (
    set "BINARY=SanaDesk-Relay.exe"
    set "ARGS=-p 9951"
    set "DISPLAY=SanaDesk Relay Server"
    set "DESCRIPTION=SanaDesk encrypted relay server"
) else (
    echo ERROR: Unknown service "%SERVICE%".
    exit /b 2
)

if not exist "%NSSM%" (
    echo ERROR: Missing NSSM executable: "%NSSM%"
    exit /b 3
)
if not exist "%ROOT%\bin\%BINARY%" (
    echo ERROR: Missing server executable: "%ROOT%\bin\%BINARY%"
    exit /b 4
)
if /I "%SERVICE%"=="SanaDesk-ID" (
    if not exist "%ROOT%\id_ed25519" (
        echo ERROR: Existing SanaDesk root private key id_ed25519 is missing.
        echo Restore the current server key pair. The root key is never regenerated.
        exit /b 7
    )
    if not exist "%ROOT%\id_ed25519.pub" (
        echo ERROR: Existing SanaDesk root public key id_ed25519.pub is missing.
        exit /b 8
    )
    set "EXPECTED_ROOT_KEY=szSFCIbNPOTva22j1162DKbvJjk1kRiWMq4U3jBhKNU="
    set "ACTUAL_ROOT_KEY="
    for /f "usebackq delims=" %%K in ("%ROOT%\id_ed25519.pub") do if not defined ACTUAL_ROOT_KEY set "ACTUAL_ROOT_KEY=%%K"
    if not "!ACTUAL_ROOT_KEY!"=="!EXPECTED_ROOT_KEY!" (
        echo ERROR: The existing server root key does not match the key embedded in SanaDesk clients.
        echo Refusing to install the SanaDesk-ID service with a different identity.
        exit /b 9
    )
    rem Validate that the private key derives the pinned public key before NSSM changes.
    "%ROOT%\bin\SanaDesk-ID.exe" --sanadesk-key-check=verify
    if errorlevel 1 (
        echo ERROR: SanaDesk root-key pair validation failed.
        exit /b 10
    )
)
if not exist "%ROOT%\logs" mkdir "%ROOT%\logs"

"%NSSM%" install "%SERVICE%" "%ROOT%\bin\%BINARY%" %ARGS%
if errorlevel 1 exit /b 5
"%NSSM%" set "%SERVICE%" DisplayName "%DISPLAY%"
"%NSSM%" set "%SERVICE%" Description "%DESCRIPTION%"
"%NSSM%" set "%SERVICE%" AppDirectory "%ROOT%"
"%NSSM%" set "%SERVICE%" Start SERVICE_AUTO_START
"%NSSM%" set "%SERVICE%" AppExit Default Restart
"%NSSM%" set "%SERVICE%" AppRestartDelay 5000
"%NSSM%" set "%SERVICE%" AppThrottle 1500
"%NSSM%" set "%SERVICE%" AppStdout "%ROOT%\logs\%SERVICE%.out"
"%NSSM%" set "%SERVICE%" AppStderr "%ROOT%\logs\%SERVICE%.err"
"%NSSM%" set "%SERVICE%" AppRotateFiles 1
"%NSSM%" set "%SERVICE%" AppRotateOnline 1
"%NSSM%" set "%SERVICE%" AppRotateBytes 10485760

if /I "%SERVICE%"=="SanaDesk-ID" (
    "%NSSM%" set "%SERVICE%" DependOnService SanaDesk-Relay
)
"%NSSM%" start "%SERVICE%"
if errorlevel 1 exit /b 6
exit /b 0
'''.replace("__SANADESK_SERVER_IP__", host)
write("ui/setup/service/run.cmd", run_cmd)
if '"%ROOT%\\bin\\SanaDesk-ID.exe" --sanadesk-key-check=verify' not in run_cmd:
    raise SystemExit("Service runner must validate the full root-key pair before installing SanaDesk-ID.")

nsi_path = "ui/setup.nsi"
nsi = read(nsi_path)
nsi_map = {
    '!define APP_NAME "RustDeskServer"': '!define APP_NAME "SanaDeskServer"',
    '!define PRODUCT_NAME "rustdesk_server"': '!define PRODUCT_NAME "SanaDesk-Server"',
    "nsExec::Exec 'sc stop hbbr'": "nsExec::Exec 'sc stop SanaDesk-Relay'",
    "nsExec::Exec 'sc stop hbbs'": "nsExec::Exec 'sc stop SanaDesk-ID'",
    "nsExec::Exec 'sc delete hbbr'": "nsExec::Exec 'sc delete SanaDesk-Relay'",
    "nsExec::Exec 'sc delete hbbs'": "nsExec::Exec 'sc delete SanaDesk-ID'",
    'program="$INSTDIR\\bin\\hbbs.exe"': 'program="$INSTDIR\\bin\\SanaDesk-ID.exe"',
    'program="$INSTDIR\\bin\\hbbr.exe"': 'program="$INSTDIR\\bin\\SanaDesk-Relay.exe"',
}
expected_nsi_counts = {
    "nsExec::Exec 'sc stop hbbr'": 2,
    "nsExec::Exec 'sc stop hbbs'": 2,
    'program="$INSTDIR\\bin\\hbbs.exe"': 2,
    'program="$INSTDIR\\bin\\hbbr.exe"': 2,
}
for old, new in nsi_map.items():
    count = nsi.count(old)
    expected = expected_nsi_counts.get(old, 1)
    if count != expected:
        raise SystemExit(f"{nsi_path}: expected {expected} occurrence(s), found {count}: {old!r}")
    nsi = nsi.replace(old, new)
write(nsi_path, nsi)

replace_once("src/main.rs", "RustDesk software", "SanaDesk software")
replace_once("src/main.rs", '"RustDesk ID/Rendezvous Server"', '"SanaDesk ID/Rendezvous Server"')
replace_once("src/hbbr.rs", '"RustDesk Relay Server"', '"SanaDesk Relay Server"')
replace_once("src/hbbr.rs", '"Purslane Ltd. <info@rustdesk.com>"', '"SanaDesk"')

for rel in (
    "ui/html/index.html",
    "ui/html/main.js",
    "ui/tauri.conf.json",
    "ui/src/adapter/view/desktop.rs",
    "ui/src/adapter/service/windows.rs",
    "ui/setup/service/run.cmd",
):
    data = read(rel)
    if "RustDesk" in data or "rustdesk.com" in data or "github.com/rustdesk" in data:
        raise SystemExit(f"Branding verification failed: old brand reference remains in {rel}")

combined = "\n".join(read(p) for p in (
    "ui/tauri.conf.json",
    "ui/src/adapter/view/desktop.rs",
    "ui/src/adapter/service/windows.rs",
))
for required in ("SanaDesk-ID", "SanaDesk-Relay", '"SanaDesk Server"'):
    if required not in combined:
        raise SystemExit(f"Post-patch verification failed: {required}")

print("SUCCESS: upstream Tauri server UI rebranded for SanaDesk.")
print(f"Service names: SanaDesk-ID / SanaDesk-Relay; relay endpoint: {host}:9951.")
print("The UI remains the upstream RustDesk Server Tauri interface; no private key was modified.")
