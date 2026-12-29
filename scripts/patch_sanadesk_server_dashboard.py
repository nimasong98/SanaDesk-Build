#!/usr/bin/env python3
"""Add SanaDesk management panels to the original upstream RustDesk Server Tauri UI.

This patch is intentionally additive: it keeps the upstream HTML editor, CodeMirror,
form, stylesheet, application event loop, tray and menu implementation.
"""
from __future__ import annotations
import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit("Usage: python patch_sanadesk_server_dashboard.py <server-source>")
ROOT = Path(sys.argv[1]).resolve()

def read(rel: str) -> str:
    p = ROOT / rel
    if not p.is_file():
        raise SystemExit(f"Required upstream file is missing: {p}")
    return p.read_text(encoding="utf-8-sig")

def write(rel: str, data: str) -> None:
    (ROOT / rel).write_text(data, encoding="utf-8", newline="")

# 1. Add the management navigation while retaining the upstream textarea and form.
html_path = "ui/html/index.html"
html = read(html_path)
if 'id="sanadesk-admin-root"' not in html:
    admin_html = r"""
<div id="sanadesk-admin-root">
  <header id="sd-header">
    <strong>SanaDesk Server</strong>
    <nav id="sd-navigation">
      <button type="button" data-sd-page="overview" class="active">Overview</button>
      <button type="button" data-sd-page="services">Services</button>
      <button type="button" data-sd-page="network">Network</button>
      <button type="button" data-sd-page="logs">Logs</button>
      <button type="button" data-sd-page="settings">Settings</button>
    </nav>
    <button type="button" id="sd-refresh">Refresh</button>
  </header>

  <section class="sd-page active" id="sd-page-overview">
    <h3>Server status</h3>
    <p id="sd-overall-status">Checking SanaDesk services...</p>
    <div class="sd-status-grid">
      <div class="sd-status-card"><b>SanaDesk ID</b><span id="sd-id-status">Checking</span><small>TCP / UDP 9950</small></div>
      <div class="sd-status-card"><b>SanaDesk Relay</b><span id="sd-relay-status">Checking</span><small>TCP 9951</small></div>
    </div>
    <p id="sd-overview-network">Checking configured network ports...</p>
  </section>

  <section class="sd-page" id="sd-page-services">
    <h3>Windows services</h3>
    <p>Install, repair, start, stop, restart or remove the SanaDesk ID and Relay services.</p>
    <div class="sd-service-row"><b>SanaDesk-ID</b><span id="sd-id-startup">—</span>
      <button type="button" data-sd-service="SanaDesk-ID" data-sd-action="start">Start</button>
      <button type="button" data-sd-service="SanaDesk-ID" data-sd-action="stop">Stop</button>
      <button type="button" data-sd-service="SanaDesk-ID" data-sd-action="restart">Restart</button>
    </div>
    <div class="sd-service-row"><b>SanaDesk-Relay</b><span id="sd-relay-startup">—</span>
      <button type="button" data-sd-service="SanaDesk-Relay" data-sd-action="start">Start</button>
      <button type="button" data-sd-service="SanaDesk-Relay" data-sd-action="stop">Stop</button>
      <button type="button" data-sd-service="SanaDesk-Relay" data-sd-action="restart">Restart</button>
    </div>
    <div class="sd-actions">
      <button type="button" data-sd-service="all" data-sd-action="install">Install / Repair services</button>
      <button type="button" data-sd-service="all" data-sd-action="start">Start all</button>
      <button type="button" data-sd-service="all" data-sd-action="stop">Stop all</button>
      <button type="button" data-sd-service="all" data-sd-action="restart">Restart all</button>
      <button type="button" class="danger" data-sd-service="all" data-sd-action="uninstall">Uninstall services</button>
    </div>
  </section>

  <section class="sd-page" id="sd-page-network">
    <h3>Network listeners</h3>
    <p>Local listener state only; this does not verify external firewall or router access.</p>
    <table><thead><tr><th>Protocol</th><th>Port</th><th>Purpose</th><th>Status</th><th>Address</th></tr></thead>
      <tbody id="sd-ports"><tr><td colspan="5">Checking configured ports...</td></tr></tbody>
    </table>
  </section>

  <section class="sd-page" id="sd-page-logs">
    <h3>Server logs</h3>
    <p>Choose an original server log. The upstream CodeMirror viewer below displays it.</p>
    <div class="sd-actions">
      <button type="button" data-sd-file="SanaDesk-ID.out">ID output</button>
      <button type="button" data-sd-file="SanaDesk-ID.err">ID errors</button>
      <button type="button" data-sd-file="SanaDesk-Relay.out">Relay output</button>
      <button type="button" data-sd-file="SanaDesk-Relay.err">Relay errors</button>
    </div>
  </section>

  <section class="sd-page" id="sd-page-settings">
    <h3>Server settings</h3>
    <p>Change the Relay host advertised by SanaDesk-ID. This does not change the server key pair.</p>
    <label class="sd-field">Relay host (IP address or DNS name)
      <input id="sd-relay-host" type="text" spellcheck="false" placeholder="sanadesk.sanacosoft.com">
    </label>
    <button type="button" id="sd-save-relay">Save Relay host</button>
    <h4>Public key</h4>
    <input id="sd-public-key" type="text" readonly spellcheck="false" value="Reading public key..." />
    <p class="sd-help">The private key is never displayed or included in the installer.</p>
    <button type="button" id="sd-open-env">Open .env in the original editor</button>
  </section>
  <div id="sd-message" role="status"></div>
</div>
"""
    marker = "<textarea></textarea>"
    if html.count(marker) != 1:
        raise SystemExit("The original upstream textarea was not found exactly once; refusing to replace the Tauri UI.")
    html = html.replace(marker, admin_html + "\n" + marker, 1)
    write(html_path, html)

# 2. Append styles only. The original CodeMirror, form and page styles remain intact.
css_path = "ui/html/style.css"
css = read(css_path)
if "/* SanaDesk management additions" not in css:
    css += r"""

/* SanaDesk management additions: appended to original RustDesk Server styles. */
#sanadesk-admin-root {
    padding: 8px 10px 7px;
    background: #f5f6f7;
    border-bottom: 1px solid #c9cdd2;
    color: #202124;
    font-family: "Segoe UI", Arial, sans-serif;
}
#sd-header { display:flex; align-items:center; gap:16px; min-height:34px; border-bottom:1px solid #d5d8dc; padding-bottom:7px; }
#sd-header>strong { font-size:15px; white-space:nowrap; }
#sd-navigation { display:flex; align-items:center; gap:4px; flex:1; flex-wrap:wrap; }
#sd-navigation button, #sd-refresh, #sanadesk-admin-root button { border:1px solid #b8c0c8; background:#fff; color:#263442; border-radius:3px; padding:5px 9px; font-size:12px; cursor:pointer; }
#sd-navigation button.active { background:#e4edf6; border-color:#879bad; font-weight:700; }
#sanadesk-admin-root button:hover { background:#eaf1f7; }
#sanadesk-admin-root button.danger { color:#8d2834; }
.sd-page { display:none; padding:7px 2px 3px; }
.sd-page.active { display:block; }
.sd-page h3 { margin:2px 0 5px; font-size:14px; }
.sd-page h4 { margin:10px 0 5px; font-size:12px; }
.sd-page p { margin:4px 0 7px; color:#4e5964; font-size:12px; }
.sd-status-grid { display:flex; gap:9px; flex-wrap:wrap; }
.sd-status-card { min-width:185px; border:1px solid #c5cbd1; border-radius:4px; padding:7px 9px; background:#fff; display:flex; flex-direction:column; gap:3px; }
.sd-status-card span { font-weight:700; color:#455a70; }
.sd-status-card small { color:#68737e; }
.sd-service-row { display:flex; align-items:center; gap:7px; border:1px solid #d0d5da; padding:6px; margin:5px 0; background:#fff; flex-wrap:wrap; }
.sd-service-row b { min-width:115px; }
.sd-service-row span { color:#5b6874; min-width:100px; }
.sd-actions { display:flex; gap:6px; flex-wrap:wrap; margin-top:8px; }
.sd-page table { border-collapse:collapse; width:100%; background:#fff; font-size:12px; }
.sd-page th,.sd-page td { text-align:left; border:1px solid #d6dade; padding:5px 8px; }
.sd-page th { background:#e9edf1; }
.sd-field { display:flex; gap:10px; align-items:center; margin:8px 0; font-size:12px; flex-wrap:wrap; }
.sd-field input { width:260px; max-width:55vw; padding:5px 7px; border:1px solid #aeb8c2; }
#sd-public-key { display:block; width:100%; max-width:650px; height:30px; border:1px solid #b8c0c8; padding:7px; background:#fff; font:12px Consolas, monospace; }
.sd-help { color:#68737e !important; font-size:11px !important; }
#sd-message { min-height:15px; margin-top:5px; color:#2e6846; font-size:11px; }
body.sd-admin-compact .CodeMirror, body.sd-admin-compact form { display:none !important; }
body.sd-admin-editor .CodeMirror { display:block !important; height:calc(100vh - 190px); }
body.sd-admin-editor form { display:block !important; }
"""
    write(css_path, css)

# 3. Add a small JavaScript extension. Do not remove or replace the upstream View class.
js_path = "ui/html/main.js"
js = read(js_path)
if "/* SanaDesk management extension" not in js:
    js += r"""

/* SanaDesk management extension: original View, CodeMirror and event flow remain active. */
(() => {
    const tauriApi = window.__TAURI__ && window.__TAURI__.tauri;
    const invoke = tauriApi && tauriApi.invoke;
    if (!invoke) return;
    const byId = id => document.getElementById(id);

    function showMessage(text, isError) {
        const node = byId('sd-message');
        if (!node) return;
        node.textContent = text;
        node.style.color = isError ? '#9a2532' : '#2e6846';
    }

    async function openOriginalFile(file) {
        document.body.classList.remove('sd-admin-compact');
        document.body.classList.add('sd-admin-editor');
        try {
            await invoke('select_server_file', { file });
        } catch (error) {
            showMessage(String(error), true);
        }
    }

    function showPage(page) {
        document.querySelectorAll('.sd-page').forEach(node => {
            node.classList.toggle('active', node.id === 'sd-page-' + page);
        });
        document.querySelectorAll('#sd-navigation [data-sd-page]').forEach(node => {
            node.classList.toggle('active', node.dataset.sdPage === page);
        });
        document.body.classList.toggle('sd-admin-compact', page !== 'logs');
        document.body.classList.toggle('sd-admin-editor', page === 'logs');
        if (page === 'logs') openOriginalFile('SanaDesk-ID.out');
        refreshDashboard(true);
    }

    function drawDashboard(snapshot) {
        const id = snapshot.id || {};
        const relay = snapshot.relay || {};
        const bothRunning = id.status === 'RUNNING' && relay.status === 'RUNNING';
        byId('sd-id-status').textContent = (id.status || 'UNKNOWN') + ' · ' + (id.startup || '—');
        byId('sd-relay-status').textContent = (relay.status || 'UNKNOWN') + ' · ' + (relay.startup || '—');
        byId('sd-id-startup').textContent = (id.status || 'UNKNOWN') + ' · ' + (id.startup || '—');
        byId('sd-relay-startup').textContent = (relay.status || 'UNKNOWN') + ' · ' + (relay.startup || '—');
        byId('sd-overall-status').textContent = bothRunning
            ? 'Both SanaDesk services are running.'
            : 'At least one service is stopped, missing or needs attention.';
        const ports = snapshot.ports || [];
        const listening = ports.filter(port => port.listening).length;
        byId('sd-overview-network').textContent = listening + ' of ' + ports.length + ' configured listeners are active.';
        const body = byId('sd-ports');
        body.textContent = '';
        ports.forEach(port => {
            const row = document.createElement('tr');
            [port.protocol, String(port.port), port.purpose, port.listening ? 'LISTENING' : 'NOT LISTENING', port.bound_address || '—']
                .forEach(value => {
                    const cell = document.createElement('td');
                    cell.textContent = value;
                    row.appendChild(cell);
                });
            body.appendChild(row);
        });
        if (document.activeElement !== byId('sd-relay-host')) {
            byId('sd-relay-host').value = snapshot.relay_host || '';
        }
        byId('sd-public-key').value = snapshot.public_key ||
            'Public key will appear here after the ID server creates its key pair on first startup.';
    }

    async function refreshDashboard(silent) {
        try {
            drawDashboard(await invoke('get_server_dashboard'));
        } catch (error) {
            if (!silent) showMessage(String(error), true);
        }
    }

    async function serviceAction(service, action) {
        if (action === 'uninstall' &&
            !confirm('Remove the SanaDesk Windows service registrations? Server files, logs and keys will be preserved.')) return;
        if (action === 'install' &&
            !confirm('Install or repair SanaDesk-ID and SanaDesk-Relay as Automatic Windows services?')) return;
        try {
            const result = await invoke('service_action', { service, action });
            showMessage(result || 'Service command completed.', false);
            await refreshDashboard(true);
        } catch (error) {
            showMessage(String(error), true);
            await refreshDashboard(true);
        }
    }

    document.addEventListener('DOMContentLoaded', () => {
        document.querySelectorAll('#sd-navigation [data-sd-page]').forEach(button => {
            button.addEventListener('click', () => showPage(button.dataset.sdPage));
        });
        document.querySelectorAll('[data-sd-service][data-sd-action]').forEach(button => {
            button.addEventListener('click', () => serviceAction(button.dataset.sdService, button.dataset.sdAction));
        });
        document.querySelectorAll('[data-sd-file]').forEach(button => {
            button.addEventListener('click', () => openOriginalFile(button.dataset.sdFile));
        });
        byId('sd-refresh').addEventListener('click', () => refreshDashboard(false));
        byId('sd-save-relay').addEventListener('click', async () => {
            const host = byId('sd-relay-host').value.trim();
            if (!host) { showMessage('Enter a Relay IP address or DNS hostname.', true); return; }
            try {
                const result = await invoke('save_relay_host', { host });
                showMessage(result || 'Relay endpoint saved.', false);
                await refreshDashboard(true);
            } catch (error) {
                showMessage(String(error), true);
            }
        });
        byId('sd-open-env').addEventListener('click', () => openOriginalFile('.env'));
        showPage('overview');
        setInterval(() => refreshDashboard(true), 3000);
    });
})();
"""
    write(js_path, js)

# 4. Add the native Tauri commands before the original run() function; retain run(), tray and menus.
desktop_path = "ui/src/adapter/view/desktop.rs"
desktop = read(desktop_path)
if "fn get_server_dashboard()" not in desktop:
    desktop = desktop.replace(
        "use std::{\n    process::exit,",
        "use std::{\n    fs,\n    os::windows::process::CommandExt,\n    path::PathBuf,\n    process::{exit, Command},",
        1,
    )
    if "use serde::Serialize;" not in desktop:
        desktop = desktop.replace(
            "use crossbeam_channel::{Receiver, Sender};",
            "use crossbeam_channel::{Receiver, Sender};\nuse serde::Serialize;",
            1,
        )
    run_marker = "pub async fn run(sender: Sender<Event>, receiver: Receiver<Event>) {"
    if desktop.count(run_marker) != 1:
        raise SystemExit("Original Tauri run() entry point changed; refusing to replace it.")
    management_backend = "#[derive(Serialize)]\nstruct ServiceSnapshot {\n    name: String,\n    status: String,\n    startup: String,\n}\n\n#[derive(Serialize)]\nstruct PortSnapshot {\n    protocol: String,\n    port: u16,\n    purpose: String,\n    listening: bool,\n    bound_address: String,\n}\n\n#[derive(Serialize)]\nstruct DashboardSnapshot {\n    id: ServiceSnapshot,\n    relay: ServiceSnapshot,\n    ports: Vec<PortSnapshot>,\n    relay_host: String,\n    public_key: String,\n    env_text: String,\n    root: String,\n}\n\nfn root_path() -> PathBuf {\n    path()\n}\n\nfn run_capture(program: &str, args: &[&str]) -> Result<String, String> {\n    let output = Command::new(program)\n        .creation_flags(0x08000000)\n        .args(args)\n        .current_dir(root_path())\n        .output()\n        .map_err(|e| format!(\"Could not run {}: {}\", program, e))?;\n    let stdout = String::from_utf8_lossy(&output.stdout).to_string();\n    let stderr = String::from_utf8_lossy(&output.stderr).to_string();\n    if !output.status.success() && stdout.trim().is_empty() {\n        return Err(if stderr.trim().is_empty() {\n            format!(\"{} returned exit code {:?}\", program, output.status.code())\n        } else {\n            stderr.trim().to_owned()\n        });\n    }\n    Ok(format!(\"{}{}\", stdout, stderr))\n}\n\nfn nssm_path() -> PathBuf {\n    root_path().join(\"service\").join(\"nssm.exe\")\n}\n\nfn run_nssm(args: &[String]) -> Result<String, String> {\n    let exe = nssm_path();\n    if !exe.is_file() {\n        return Err(format!(\"NSSM not found: {}\", exe.display()));\n    }\n    let output = Command::new(&exe)\n        .creation_flags(0x08000000)\n        .args(args)\n        .current_dir(root_path())\n        .output()\n        .map_err(|e| format!(\"Could not run NSSM: {}\", e))?;\n    let stdout = String::from_utf8_lossy(&output.stdout).to_string();\n    let stderr = String::from_utf8_lossy(&output.stderr).to_string();\n    if !output.status.success() {\n        return Err(format!(\"NSSM failed: {} {}\", stderr.trim(), stdout.trim()).trim().to_owned());\n    }\n    Ok(format!(\"{}{}\", stdout, stderr).trim().to_owned())\n}\n\nfn service_exists(name: &str) -> bool {\n    run_capture(\"sc.exe\", &[\"query\", name])\n        .map(|s| s.to_uppercase().contains(\"SERVICE_NAME\"))\n        .unwrap_or(false)\n}\n\nfn service_status(name: &str) -> String {\n    if !service_exists(name) {\n        return \"NOT INSTALLED\".to_owned();\n    }\n    match run_capture(\"sc.exe\", &[\"query\", name]) {\n        Ok(out) if out.to_uppercase().contains(\"RUNNING\") => \"RUNNING\".to_owned(),\n        Ok(out) if out.to_uppercase().contains(\"STOPPED\") => \"STOPPED\".to_owned(),\n        Ok(out) if out.to_uppercase().contains(\"START_PENDING\") => \"START PENDING\".to_owned(),\n        Ok(out) if out.to_uppercase().contains(\"STOP_PENDING\") => \"STOP PENDING\".to_owned(),\n        Ok(_) => \"UNKNOWN\".to_owned(),\n        Err(_) => \"UNKNOWN\".to_owned(),\n    }\n}\n\nfn service_startup(name: &str) -> String {\n    if !service_exists(name) {\n        return \"—\".to_owned();\n    }\n    match run_capture(\"sc.exe\", &[\"qc\", name]) {\n        Ok(out) if out.to_uppercase().contains(\"AUTO_START\") => \"Automatic\".to_owned(),\n        Ok(out) if out.to_uppercase().contains(\"DEMAND_START\") => \"Manual\".to_owned(),\n        Ok(out) if out.to_uppercase().contains(\"DISABLED\") => \"Disabled\".to_owned(),\n        _ => \"Unknown\".to_owned(),\n    }\n}\n\nfn service_snapshot(name: &str) -> ServiceSnapshot {\n    ServiceSnapshot {\n        name: name.to_owned(),\n        status: service_status(name),\n        startup: service_startup(name),\n    }\n}\n\nfn netstat_listeners(protocol: &str) -> Vec<(u16, String)> {\n    let output = match run_capture(\"netstat.exe\", &[\"-ano\", \"-p\", protocol]) {\n        Ok(v) => v,\n        Err(_) => return Vec::new(),\n    };\n    let mut listeners = Vec::new();\n    for line in output.lines() {\n        let columns: Vec<&str> = line.split_whitespace().collect();\n        if columns.len() < 3 || !columns[0].eq_ignore_ascii_case(protocol) {\n            continue;\n        }\n        if protocol.eq_ignore_ascii_case(\"tcp\")\n            && (columns.len() < 4 || !columns[3].eq_ignore_ascii_case(\"LISTENING\"))\n        {\n            continue;\n        }\n        let local = columns[1];\n        let port_text = match local.rsplit(':').next() {\n            Some(v) => v,\n            None => continue,\n        };\n        let port = match port_text.parse::<u16>() {\n            Ok(v) => v,\n            Err(_) => continue,\n        };\n        listeners.push((port, local.to_owned()));\n    }\n    listeners\n}\n\nfn port_snapshot(protocol: &str, port: u16, purpose: &str, listeners: &[(u16, String)]) -> PortSnapshot {\n    let matched: Vec<String> = listeners\n        .iter()\n        .filter(|(p, _)| *p == port)\n        .map(|(_, address)| address.clone())\n        .collect();\n    let mut unique = matched.clone();\n    unique.sort();\n    unique.dedup();\n    PortSnapshot {\n        protocol: protocol.to_owned(),\n        port,\n        purpose: purpose.to_owned(),\n        listening: !unique.is_empty(),\n        bound_address: if unique.is_empty() { \"—\".to_owned() } else { unique.join(\", \") },\n    }\n}\n\nfn relay_host() -> String {\n    let args = vec![\n        \"get\".to_owned(),\n        \"SanaDesk-ID\".to_owned(),\n        \"AppParameters\".to_owned(),\n    ];\n    let raw = run_nssm(&args).unwrap_or_default();\n    let tokens: Vec<&str> = raw.split_whitespace().collect();\n    for pair in tokens.windows(2) {\n        if pair[0] == \"-r\" {\n            return pair[1]\n                .trim_matches('\"')\n                .strip_suffix(\":9951\")\n                .unwrap_or(pair[1].trim_matches('\"'))\n                .to_owned();\n        }\n    }\n    \"sanadesk.sanacosoft.com\".to_owned()\n}\n\n#[tauri::command]\nfn get_server_dashboard() -> DashboardSnapshot {\n    let tcp = netstat_listeners(\"tcp\");\n    let udp = netstat_listeners(\"udp\");\n    let ports = vec![\n        port_snapshot(\"TCP\", 9950, \"ID / rendezvous\", &tcp),\n        port_snapshot(\"UDP\", 9950, \"ID / rendezvous\", &udp),\n        port_snapshot(\"TCP\", 9951, \"Relay transport\", &tcp),\n        port_snapshot(\"TCP\", 9952, \"WebSocket ID\", &tcp),\n        port_snapshot(\"TCP\", 9953, \"WebSocket Relay\", &tcp),\n        port_snapshot(\"TCP\", 9949, \"NAT type test\", &tcp),\n    ];\n    let root = root_path();\n    let public_key = fs::read_to_string(root.join(\"id_ed25519.pub\"))\n        .unwrap_or_else(|_| String::new())\n        .trim()\n        .to_owned();\n    let env_text = fs::read_to_string(root.join(\".env\"))\n        .unwrap_or_else(|_| \"# SanaDesk server environment settings\\nRUST_LOG=info\\n\".to_owned());\n    DashboardSnapshot {\n        id: service_snapshot(\"SanaDesk-ID\"),\n        relay: service_snapshot(\"SanaDesk-Relay\"),\n        ports,\n        relay_host: relay_host(),\n        public_key,\n        env_text,\n        root: root.display().to_string(),\n    }\n}\n\nfn run_service_script(name: &str) -> Result<String, String> {\n    if name != \"SanaDesk-ID\" && name != \"SanaDesk-Relay\" {\n        return Err(\"Invalid SanaDesk service name\".to_owned());\n    }\n    let script = root_path().join(\"service\").join(\"run.cmd\");\n    if !script.is_file() {\n        return Err(format!(\"Service installer not found: {}\", script.display()));\n    }\n    let output = Command::new(\"cmd.exe\")\n        .creation_flags(0x08000000)\n        .args([\"/D\", \"/S\", \"/C\", \"service\\\\run.cmd\", name])\n        .current_dir(root_path())\n        .output()\n        .map_err(|e| format!(\"Could not run service installer: {}\", e))?;\n    let stdout = String::from_utf8_lossy(&output.stdout).to_string();\n    let stderr = String::from_utf8_lossy(&output.stderr).to_string();\n    if !output.status.success() {\n        return Err(format!(\"Service installation failed: {} {}\", stdout.trim(), stderr.trim()));\n    }\n    Ok(format!(\"{}{}\", stdout, stderr).trim().to_owned())\n}\n\nfn remove_service(name: &str) -> Result<(), String> {\n    if !service_exists(name) {\n        return Ok(());\n    }\n    let _ = run_nssm(&vec![\"stop\".to_owned(), name.to_owned()]);\n    run_nssm(&vec![\"remove\".to_owned(), name.to_owned(), \"confirm\".to_owned()])?;\n    Ok(())\n}\n\nfn install_services() -> Result<String, String> {\n    let root = root_path();\n    for required in [\n        root.join(\"bin\").join(\"SanaDesk-ID.exe\"),\n        root.join(\"bin\").join(\"SanaDesk-Relay.exe\"),\n        root.join(\"service\").join(\"nssm.exe\"),\n        root.join(\"id_ed25519\"),\n        root.join(\"id_ed25519.pub\"),\n    ] {\n        if !required.is_file() {\n            return Err(format!(\"Required server file is missing: {}\", required.display()));\n        }\n    }\n    let public_key = fs::read_to_string(root.join(\"id_ed25519.pub\"))
        .map_err(|e| format!(\"Could not read the existing SanaDesk public key: {}\", e))?;
    const EXPECTED_ROOT_PUBLIC_KEY: &str =
        \"szSFCIbNPOTva22j1162DKbvJjk1kRiWMq4U3jBhKNU=\";
    if public_key.trim() != EXPECTED_ROOT_PUBLIC_KEY {\n        return Err(\"The existing server public key does not match the key embedded in SanaDesk clients. Existing services were left untouched.\".to_owned());\n    }\n    // Validate the private/public pair through the ID binary before removing\n    // any existing service registration. This exits before opening listeners.\n    let key_check = Command::new(root.join(\"bin\").join(\"SanaDesk-ID.exe\"))\n        .creation_flags(0x08000000)\n        .arg(\"--sanadesk-key-check=verify\")\n        .current_dir(&root)\n        .output()\n        .map_err(|e| format!(\"Could not validate SanaDesk root-key pair: {}\", e))?;\n    if !key_check.status.success() {\n        let detail = format!(\"{}{}\", String::from_utf8_lossy(&key_check.stdout), String::from_utf8_lossy(&key_check.stderr));\n        return Err(format!(\"SanaDesk root-key pair validation failed; existing services were left untouched: {}\", detail.trim()));\n    }\n    fs::create_dir_all(root.join(\"logs\")).map_err(|e| e.to_string())?;
    // The ID server verifies the private key against this pinned public key
    // before binding. Do not remove current services until this preflight passes.
    remove_service(\"SanaDesk-ID\")?;
    remove_service(\"SanaDesk-Relay\")?;\n    run_service_script(\"SanaDesk-Relay\")?;\n    run_service_script(\"SanaDesk-ID\")?;\n    Ok(\"SanaDesk-Relay and SanaDesk-ID were installed as Automatic Windows services.\".to_owned())\n}\n\nfn start_service(name: &str) -> Result<(), String> {\n    if !service_exists(name) {\n        return Err(format!(\"{} is not installed. Use Install / Repair first.\", name));\n    }\n    run_nssm(&vec![\"start\".to_owned(), name.to_owned()])?;\n    Ok(())\n}\n\nfn stop_service(name: &str) -> Result<(), String> {\n    if !service_exists(name) {\n        return Ok(());\n    }\n    run_nssm(&vec![\"stop\".to_owned(), name.to_owned()])?;\n    Ok(())\n}\n\nfn restart_service(name: &str) -> Result<(), String> {\n    if !service_exists(name) {\n        return Err(format!(\"{} is not installed.\", name));\n    }\n    if name == \"SanaDesk-Relay\" && service_status(\"SanaDesk-ID\") == \"RUNNING\" {\n        stop_service(\"SanaDesk-ID\")?;\n        run_nssm(&vec![\"restart\".to_owned(), name.to_owned()])?;\n        start_service(\"SanaDesk-ID\")?;\n    } else {\n        run_nssm(&vec![\"restart\".to_owned(), name.to_owned()])?;\n    }\n    Ok(())\n}\n\nfn start_all() -> Result<(), String> {\n    start_service(\"SanaDesk-Relay\")?;\n    start_service(\"SanaDesk-ID\")?;\n    Ok(())\n}\n\nfn stop_all() -> Result<(), String> {\n    stop_service(\"SanaDesk-ID\")?;\n    stop_service(\"SanaDesk-Relay\")?;\n    Ok(())\n}\n\nfn restart_all() -> Result<(), String> {\n    stop_all()?;\n    start_all()?;\n    Ok(())\n}\n\n#[tauri::command]\nfn service_action(service: String, action: String) -> Result<String, String> {\n    match action.as_str() {\n        \"install\" | \"repair\" if service == \"all\" => install_services(),\n        \"uninstall\" if service == \"all\" => {\n            remove_service(\"SanaDesk-ID\")?;\n            remove_service(\"SanaDesk-Relay\")?;\n            Ok(\"SanaDesk service registrations were removed. Keys and server files were kept.\".to_owned())\n        }\n        \"start\" if service == \"all\" => { start_all()?; Ok(\"Both services started.\".to_owned()) }\n        \"stop\" if service == \"all\" => { stop_all()?; Ok(\"Both services stopped.\".to_owned()) }\n        \"restart\" if service == \"all\" => { restart_all()?; Ok(\"Both services restarted.\".to_owned()) }\n        \"start\" => { start_service(&service)?; Ok(format!(\"{} started.\", service)) }\n        \"stop\" => { stop_service(&service)?; Ok(format!(\"{} stopped.\", service)) }\n        \"restart\" => { restart_service(&service)?; Ok(format!(\"{} restarted.\", service)) }\n        _ => Err(\"Unsupported service action.\".to_owned()),\n    }\n}\n\n#[tauri::command]\nfn save_relay_host(host: String) -> Result<String, String> {\n    let host = host.trim();\n    if host.is_empty()\n        || host.len() > 253\n        || !host.chars().all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '-')\n        || host.starts_with('.')\n        || host.ends_with('.')\n    {\n        return Err(\"Enter a valid IPv4 address or DNS hostname.\".to_owned());\n    }\n    if !service_exists(\"SanaDesk-ID\") {\n        return Err(\"SanaDesk-ID is not installed. Install the services first.\".to_owned());\n    }\n    let args = vec![\n        \"set\".to_owned(),\n        \"SanaDesk-ID\".to_owned(),\n        \"AppParameters\".to_owned(),\n        format!(\"-p 9950 -r {}:9951\", host),\n    ];\n    run_nssm(&args)?;\n    if service_status(\"SanaDesk-ID\") == \"RUNNING\" {\n        restart_service(\"SanaDesk-ID\")?;\n    }\n    Ok(format!(\"Relay endpoint saved: {}:9951\", host))\n}\n\n#[tauri::command]\nfn save_server_config(content: String) -> Result<String, String> {\n    if content.len() > 128 * 1024 {\n        return Err(\"The .env configuration is too large.\".to_owned());\n    }\n    let root = root_path();\n    fs::write(root.join(\".env\"), content).map_err(|e| format!(\"Could not save .env: {}\", e))?;\n    let id_running = service_status(\"SanaDesk-ID\") == \"RUNNING\";\n    let relay_running = service_status(\"SanaDesk-Relay\") == \"RUNNING\";\n    if relay_running && id_running {\n        restart_all()?;\n    } else if relay_running {\n        restart_service(\"SanaDesk-Relay\")?;\n    } else if id_running {\n        restart_service(\"SanaDesk-ID\")?;\n    }\n    Ok(\"Environment configuration saved.\".to_owned())\n}\n\n#[tauri::command]\nfn get_service_log(service: String, kind: String) -> Result<String, String> {\n    if service != \"SanaDesk-ID\" && service != \"SanaDesk-Relay\" {\n        return Err(\"Invalid service name.\".to_owned());\n    }\n    let extension = match kind.as_str() {\n        \"output\" => \"out\",\n        \"error\" => \"err\",\n        _ => return Err(\"Invalid log type.\".to_owned()),\n    };\n    let file = root_path().join(\"logs\").join(format!(\"{}.{}\", service, extension));\n    if !file.is_file() {\n        return Ok(format!(\"Log file not created yet: {}\", file.display()));\n    }\n    let content = fs::read_to_string(&file).map_err(|e| format!(\"Could not read log: {}\", e))?;\n    let lines: Vec<&str> = content.lines().collect();\n    let start = lines.len().saturating_sub(600);\n    Ok(lines[start..].join(\"\\n\"))\n}\n\n#[tauri::command]\nfn open_logs_folder() -> Result<(), String> {\n    let folder = root_path().join(\"logs\");\n    fs::create_dir_all(&folder).map_err(|e| e.to_string())?;\n    Command::new(\"explorer.exe\")\n        .arg(folder)\n        .spawn()\n        .map_err(|e| e.to_string())?;\n    Ok(())\n}\n\n"
    select_command = r'''
#[tauri::command]
fn select_server_file(window: tauri::Window, file: String) -> Result<(), String> {
    let allowed = [
        "SanaDesk-ID.out",
        "SanaDesk-ID.err",
        "SanaDesk-Relay.out",
        "SanaDesk-Relay.err",
        ".env",
    ];
    if !allowed.contains(&file.as_str()) {
        return Err("Invalid server log/config selection.".to_owned());
    }
    window.emit("__update__", ("file", file)).map_err(|e| e.to_string())
}

'''
    desktop = desktop.replace(run_marker, management_backend + select_command + run_marker, 1)
    original_handler = ".invoke_handler(tauri::generate_handler![root])"
    extended_handler = """.invoke_handler(tauri::generate_handler![
            root,
            get_server_dashboard,
            service_action,
            save_relay_host,
            save_server_config,
            get_service_log,
            open_logs_folder,
            select_server_file
        ])"""
    if desktop.count(original_handler) != 1:
        raise SystemExit("Original Tauri invoke_handler changed; refusing to replace the UI.")
    desktop = desktop.replace(original_handler, extended_handler, 1)
    write(desktop_path, desktop)

# 5. Guardrails: fail if any original upstream UI/editor element was replaced.
html_check = read(html_path)
js_check = read(js_path)
css_check = read(css_path)
rust_check = read(desktop_path)
for marker in (
    "<textarea></textarea>",
    "<form>",

    'id="sanadesk-admin-root"',
    'data-sd-page="overview"',
    'data-sd-page="services"',
    'data-sd-page="network"',
    'data-sd-page="logs"',
    'data-sd-page="settings"',
):
    if marker not in html_check:
        raise SystemExit(f"Original UI or new SanaDesk section is missing: {marker}")
for marker in ("class View", "renderEditor()", "new View();", "SanaDesk management extension"):
    if marker not in js_check:
        raise SystemExit(f"Original upstream JavaScript was not preserved: {marker}")
for marker in (".CodeMirror", "form>label", "SanaDesk management additions"):
    if marker not in css_check:
        raise SystemExit(f"Original upstream CSS was not preserved: {marker}")
if html_check.count("<textarea") != 1:
    raise SystemExit("The original CodeMirror textarea must remain the only textarea in the upstream window markup.")
for marker in ("os::windows::process::CommandExt", "creation_flags(0x08000000)"):
    if marker not in rust_check:
        raise SystemExit(f"Background process console suppression is missing: {marker}")
for command in (
    "get_server_dashboard", "service_action", "save_relay_host",
    "save_server_config", "get_service_log", "open_logs_folder", "select_server_file",
):
    if command not in rust_check:
        raise SystemExit(f"Missing native management command: {command}")
for port in ("9950", "9951", "9952", "9953", "9949"):
    if port not in rust_check:
        raise SystemExit(f"Missing configured server port: {port}")
install_section = rust_check.split("fn install_services()", 1)[1].split("fn start_service", 1)[0]
if (
    'root.join("id_ed25519")' not in install_section
    or 'root.join("id_ed25519.pub")' not in install_section
    or 'fs::read_to_string(root.join("id_ed25519.pub"))' not in install_section
    or 'EXPECTED_ROOT_PUBLIC_KEY' not in install_section
    or 'public_key.trim() != EXPECTED_ROOT_PUBLIC_KEY' not in install_section
    or '--sanadesk-key-check=verify' not in install_section
    or 'existing services were left untouched' not in install_section
):
    raise SystemExit("Dashboard service repair must validate the existing root-key files and pinned public key before removing current services.")

print("SUCCESS: the original upstream RustDesk Server Tauri UI, CodeMirror editor, form, styles, event loop and system tray are preserved.")
print("SanaDesk Overview, Services, Network, Logs and Settings have been added to the original interface.")
