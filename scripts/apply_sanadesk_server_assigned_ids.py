#!/usr/bin/env python3
"""Switch SanaDesk client IDs to server-issued IDs for x86 and x64 builds."""
from __future__ import annotations

import re
import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit("Usage: python apply_sanadesk_server_assigned_ids.py <source-directory>")
root = Path(sys.argv[1]).resolve()

def patch_once(rel: str, old: str, new: str) -> None:
    path = root / rel
    if not path.is_file():
        raise SystemExit(f"ERROR: required source file not found: {rel}")
    data = path.read_text(encoding="utf-8")
    count = data.count(old)
    if count != 1:
        raise SystemExit(f"ERROR: expected exactly one match in {rel}, found {count}: {old[:120]!r}")
    path.write_text(data.replace(old, new, 1), encoding="utf-8", newline="")
    print(f"PATCHED: {rel}")

proto_rel = "libs/hbb_common/protos/rendezvous.proto"
patch_once(
    proto_rel,
    "message RegisterPkResponse {\n  enum Result {",
    "message RegisterPkResponse {\n  // Assigned by the SanaDesk rendezvous server after device identity registration.\n  string id = 3;\n  enum Result {",
)

config_rel = "libs/hbb_common/src/config.rs"
patch_once(
    config_rel,
    '    #[serde(\n        default,\n        skip_serializing_if = "String::is_empty",\n        deserialize_with = "deserialize_string"\n    )]\n    pub id: String, // use',
    '    #[serde(\n        default,\n        skip_serializing_if = "String::is_empty",\n        deserialize_with = "deserialize_string"\n    )]\n    pub id: String, // server-assigned device ID\n    #[serde(default, deserialize_with = "deserialize_bool")]\n    id_assigned_by_server: bool,',
)
patch_once(
    config_rel,
    '''    pub fn set_id(id: &str) {
        let mut config = CONFIG.write().unwrap();
        if id == config.id {
            return;
        }
        config.id = id.into();
        config.store();
    }''',
    '''    pub fn set_id(id: &str) {
        let mut config = CONFIG.write().unwrap();
        // Non-empty IDs reach this setter only after explicit server validation
        // (server assignment, a checked custom ID, or a successful deployment).
        let assigned = !id.is_empty();
        if id == config.id && config.id_assigned_by_server == assigned {
            return;
        }
        config.id = id.into();
        config.id_assigned_by_server = assigned;
        config.key_confirmed = false;
        config.keys_confirmed = Default::default();
        config.store();
    }

    /// Persists an ID issued by the configured SanaDesk rendezvous server.
    pub fn set_server_assigned_id(id: &str) {
        let mut config = CONFIG.write().unwrap();
        if id == config.id && config.id_assigned_by_server {
            return;
        }
        config.id = id.into();
        config.id_assigned_by_server = true;
        config.key_confirmed = false;
        config.keys_confirmed = Default::default();
        config.store();
    }''',
)
patch_once(
    config_rel,
    '''        if !id_valid {
            log::warn!("ID is invalid, generating new one");
            for _ in 0..3 {
                if let Some(id) = Config::gen_id() {
                    config.id = id;
                    store = true;
                    break;
                } else {
                    log::error!("Failed to generate new id");
                }
            }
        }''',
    '''        if !id_valid {
            // SanaDesk IDs are allocated by the rendezvous server. Keep an empty
            // local ID until the server authenticates this device identity and
            // returns its persistent assignment.
            log::info!("No locally generated ID; waiting for SanaDesk server assignment");
            config.id.clear();
            config.enc_id.clear();
            config.id_assigned_by_server = false;
            config.key_confirmed = false;
            config.keys_confirmed = Default::default();
            store = true;
        }''',
)
patch_once(
    config_rel,
    '''    pub fn get_id() -> String {
        let mut id = CONFIG.read().unwrap().id.clone();
        if id.is_empty() {
            if let Some(tmp) = Config::gen_id() {
                id = tmp;
                Config::set_id(&id);
            }
        }
        id
    }

    pub fn get_id_or(b: String) -> String {
        let a = CONFIG.read().unwrap().id.clone();
        if a.is_empty() {
            b
        } else {
            a
        }
    }''',
    '''    pub fn get_id() -> String {
        let mut config = CONFIG.write().unwrap();
        // Existing clients may have a locally-generated MAC/hostname ID. It is
        // discarded once so the server can recover the same registered ID from
        // the persistent device identity (machine UUID + public key), or allocate
        // one for a new device. Never mark an unassigned ID as trusted.
        if !config.id_assigned_by_server {
            let changed = !config.id.is_empty()
                || config.key_confirmed
                || !config.keys_confirmed.is_empty();
            if changed {
                log::info!("Clearing legacy locally-generated ID; waiting for server assignment");
                config.id.clear();
                config.key_confirmed = false;
                config.keys_confirmed = Default::default();
                config.store();
            }
        }
        config.id.clone()
    }

    pub fn get_id_or(b: String) -> String {
        let id = Self::get_id();
        if id.is_empty() {
            b
        } else {
            id
        }
    }''',
)
patch_once(
    config_rel,
    '''    pub fn update_id() {
        // to-do: how about if one ip register a lot of ids?
        let id = Self::get_id();
        let mut rng = rand::thread_rng();
        let new_id = rng.gen_range(1_000_000_000..2_000_000_000).to_string();
        Config::set_id(&new_id);
        log::info!("id updated from {} to {}", id, new_id);
    }''',
    '''    pub fn update_id() {
        let old_id = Self::get_id();
        Self::set_id("");
        log::info!("Cleared ID {:?}; the rendezvous server will assign a replacement", old_id);
    }''',
)

# Remove the old MAC/hostname ID generator so no client-side allocation path remains.
config_path = root / config_rel
config_text = config_path.read_text(encoding="utf-8")
config_text, removed = re.subn(
    r'    #\[cfg\(any\(target_os = "android", target_os = "ios"\)\)\]\n'
    r'    fn gen_id\(\).*?(?=    pub fn get_auto_password)',
    "",
    config_text,
    count=1,
    flags=re.S,
)
if removed != 1:
    raise SystemExit("ERROR: could not locate the old local gen_id/get_auto_id implementation")
config_path.write_text(config_text, encoding="utf-8", newline="")

# The Windows service is authoritative; copy its assigned ID into the UI process
# with the server-assigned marker intact.
ipc_rel = "src/ipc.rs"
patch_once(
    ipc_rel,
    '''            if v != Config::get_id() {
                Config::set_key_confirmed(false);
                Config::set_id(&v);
            }''',
    '''            if v != Config::get_id() {
                Config::set_key_confirmed(false);
                Config::set_server_assigned_id(&v);
            }''',
)

mediator_rel = "src/rendezvous_mediator.rs"
patch_once(
    mediator_rel,
    '''                    Ok(register_pk_response::Result::OK) => {
                        Config::set_key_confirmed(true);''',
    '''                    Ok(register_pk_response::Result::OK) => {
                        let assigned_id = rpr.id.trim();
                        if !assigned_id.is_empty() {
                            if !(6..=253).contains(&assigned_id.len()) {
                                log::error!("Rendezvous server returned an invalid assigned ID");
                                Config::set_key_confirmed(false);
                                return Ok(());
                            }
                            Config::set_server_assigned_id(assigned_id);
                        } else if Config::get_id().is_empty() {
                            log::error!(
                                "Rendezvous server did not return an assigned ID; update the server to the SanaDesk server-assignment protocol"
                            );
                            Config::set_key_confirmed(false);
                            return Ok(());
                        }
                        Config::set_key_confirmed(true);''',
)
patch_once(
    mediator_rel,
    '''                    Ok(register_pk_response::Result::UUID_MISMATCH) => {
                        self.handle_uuid_mismatch(sink).await?;
                    }''',
    '''                    Ok(register_pk_response::Result::UUID_MISMATCH) => {
                        if Config::get_id().is_empty() {
                            log::error!(
                                "The rendezvous server rejected an empty ID. Server-side ID assignment is required; this server appears to be outdated."
                            );
                            Config::set_key_confirmed(false);
                            Config::set_host_key_confirmed(&self.host_prefix, false);
                        } else {
                            self.handle_uuid_mismatch(sink).await?;
                        }
                    }''',
)

# Build-time contract checks. The protocol is backward compatible: older clients
# ignore field 3, while new clients refuse to invent an ID if the server omits it.
proto = (root / proto_rel).read_text(encoding="utf-8")
config = (root / config_rel).read_text(encoding="utf-8")
ipc = (root / ipc_rel).read_text(encoding="utf-8")
mediator = (root / mediator_rel).read_text(encoding="utf-8")
checks = (
    (proto, "string id = 3;", "RegisterPkResponse.id field is missing"),
    (config, "id_assigned_by_server: bool", "server-assignment marker is missing"),
    (config, "pub fn set_server_assigned_id(id: &str)", "server ID persistence method is missing"),
    (config, "Clearing legacy locally-generated ID", "legacy ID migration is missing"),
    (config, 'pub fn update_id() {\n        let old_id = Self::get_id();\n        Self::set_id("");', "UUID mismatch does not request server reallocation"),
    (ipc, "Config::set_server_assigned_id(&v);", "Windows service ID sync loses the server-assigned marker"),
    (mediator, "let assigned_id = rpr.id.trim();", "client does not consume the server-assigned ID"),
    (mediator, "Server-side ID assignment is required", "old-server compatibility guard is missing"),
)
missing = [message for source, needle, message in checks if needle not in source]
if missing:
    raise SystemExit("ERROR: server-assigned ID contract validation failed: " + "; ".join(missing))
if "Config::gen_id()" in config or "fn get_auto_id()" in config or "fn gen_id()" in config:
    raise SystemExit("ERROR: client-side ID generation is still reachable in common config")
if "waiting for SanaDesk server assignment" not in config:
    raise SystemExit("ERROR: first-run ID generation was not replaced with server assignment")

print("SUCCESS: SanaDesk client server-assigned ID patch validated.")
print(" - Existing registered IDs can be recovered by the server from machine UUID + public key.")
print(" - New installations wait for a server-issued ID; no MAC/hostname fallback remains.")
print(" - Both UDP and TCP/WebSocket client response handlers consume RegisterPkResponse.id.")
