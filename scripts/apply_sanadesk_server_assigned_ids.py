#!/usr/bin/env python3
"""Make SanaDesk device IDs server-issued and authenticate every allocation response."""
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
    """message RegisterPk {
  string id = 1;
  bytes uuid = 2;
  bytes pk = 3;
  string old_id = 4;
  bool no_register_device = 5;
}""",
    """message RegisterPk {
  // id is retained for wire compatibility; SanaDesk ignores client-supplied IDs.
  string id = 1;
  bytes uuid = 2;
  bytes pk = 3;
  string old_id = 4;
  bool no_register_device = 5;
  bytes sanadesk_nonce = 6;
  bytes sanadesk_identity_proof = 7;
  uint64 sanadesk_issued_at = 8;
}""",
)
patch_once(
    proto_rel,
    """message RegisterPkResponse {
  enum Result {""",
    """message RegisterPkResponse {
  // Server-computed ID. Field 4 remains reserved for protocol compatibility.
  string id = 3;
  reserved 4;
  bytes sanadesk_nonce = 5;
  bytes sanadesk_identity_signature = 6;
  enum Result {""",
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
    '''    /// Generic/local ID writes never establish server trust. Only the
    /// signature-verified response path may set id_assigned_by_server.
    pub fn set_id(id: &str) {
        let mut config = CONFIG.write().unwrap();
        if id == config.id {
            return;
        }
        config.id = id.into();
        config.enc_id.clear();
        config.id_assigned_by_server = false;
        config.key_confirmed = false;
        config.keys_confirmed = Default::default();
        config.store();
    }

    /// Persists an ID only after its allocation signature is verified.
    pub fn set_server_assigned_id(id: &str) {
        let mut config = CONFIG.write().unwrap();
        if id == config.id && config.id_assigned_by_server {
            return;
        }
        config.id = id.into();
        config.enc_id.clear();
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
            // local ID until the server authenticates this device identity.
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
        // One-time migration: discard any legacy MAC/hostname/custom ID that
        // was not issued and cryptographically accepted by the SanaDesk server.
        if !config.id_assigned_by_server {
            let changed = !config.id.is_empty()
                || !config.enc_id.is_empty()
                || config.key_confirmed
                || !config.keys_confirmed.is_empty();
            if changed {
                log::info!("Clearing legacy non-server ID; waiting for SanaDesk server assignment");
                config.id.clear();
                config.enc_id.clear();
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
        log::info!("Cleared ID {:?}; SanaDesk server assignment is required", old_id);
    }''',
)
# The old local MAC/hostname ID generator is removed completely.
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

# Change ID cannot be client-selected when the server is the sole ID authority.
patch_once(
    config_rel,
    '''    pub fn is_disable_change_id() -> bool {
        BUILTIN_SETTINGS
            .read()
            .unwrap()
            .get(keys::OPTION_DISABLE_CHANGE_ID)
            .map(|v| v == "Y")
            .unwrap_or(false)
    }''',
    '''    pub fn is_disable_change_id() -> bool {
        true
    }''',
)

# Disable the legacy UI/API operation that tried to register a client-chosen ID.
ui_rel = "src/ui_interface.rs"
ui_path = root / ui_rel
ui_text = ui_path.read_text(encoding="utf-8")
ui_text, change_count = re.subn(
    r"pub async fn change_id_shared_\(id: String, old_id: String\) -> &'static str \{.*?\n\}\n",
    '''pub async fn change_id_shared_(_id: String, _old_id: String) -> &'static str {
    "SanaDesk device IDs are assigned by the server and cannot be changed manually"
}
''',
    ui_text,
    count=1,
    flags=re.S,
)
if change_count != 1:
    raise SystemExit("ERROR: could not disable the incompatible client-selected Change ID flow")
ui_path.write_text(ui_text, encoding="utf-8", newline="")
print("PATCHED: src/ui_interface.rs (client-selected Change ID disabled)")

# Lock the Change ID menu in both front ends. Sciter is used by x86; Flutter
# is used by x64. The Rust-side guard above also blocks direct IPC/CLI calls.
patch_once(
    "src/ui/index.tis",
    'const disable_change_id = handler.get_builtin_option("disable-change-id") == "Y";',
    "const disable_change_id = true;",
)
patch_once(
    "flutter/lib/common.dart",
    """bool isChangeIdDisabled() =>
    bind.mainGetBuildinOption(key: kOptionDisableChangeId) == 'Y';""",
    "bool isChangeIdDisabled() => true;",
)

# The Windows service is authoritative; copy only its verified assigned ID to UI.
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
mediator_path = root / mediator_rel
mediator_text = mediator_path.read_text(encoding="utf-8")
if mediator_text.count("use uuid::Uuid;") != 1:
    raise SystemExit("ERROR: expected one rendezvous mediator import anchor")
mediator_text = mediator_text.replace(
    "use uuid::Uuid;",
    "use uuid::Uuid;\nuse hbb_common::sodiumoxide::crypto::sign;",
    1,
)
if mediator_text.count("type Message = RendezvousMessage;") != 1:
    raise SystemExit("ERROR: expected one rendezvous message alias")
identity_helpers = r'''type Message = RendezvousMessage;

// These domain-separated payloads bind registration to the device key and this
// exact request. Both client and server encode all byte strings with LE lengths.
fn sanadesk_registration_request_payload(
    uuid: &[u8],
    pk: &[u8],
    nonce: &[u8],
    issued_at: u64,
) -> Vec<u8> {
    let mut payload = b"SanaDesk-Register-Request-v1\0".to_vec();
    for part in [uuid, pk, nonce] {
        payload.extend_from_slice(&(part.len() as u32).to_le_bytes());
        payload.extend_from_slice(part);
    }
    payload.extend_from_slice(&issued_at.to_le_bytes());
    payload
}

fn sanadesk_registration_response_payload(
    id: &str,
    uuid: &[u8],
    pk: &[u8],
    nonce: &[u8],
    issued_at: u64,
) -> Vec<u8> {
    let mut payload = b"SanaDesk-Register-Response-v1\0".to_vec();
    for part in [id.as_bytes(), uuid, pk, nonce] {
        payload.extend_from_slice(&(part.len() as u32).to_le_bytes());
        payload.extend_from_slice(part);
    }
    payload.extend_from_slice(&issued_at.to_le_bytes());
    payload
}
'''
mediator_text = mediator_text.replace("type Message = RendezvousMessage;", identity_helpers, 1)
if mediator_text.count("    keep_alive: i32,") != 1:
    raise SystemExit("ERROR: expected one RendezvousMediator keep_alive field")
mediator_text = mediator_text.replace(
    "    keep_alive: i32,",
    "    keep_alive: i32,\n    pending_registration: Option<(Vec<u8>, Vec<u8>, Vec<u8>, u64)>,",
    1,
)
if mediator_text.count("            keep_alive: crate::DEFAULT_KEEP_ALIVE,") != 2:
    raise SystemExit("ERROR: expected UDP and TCP mediator constructors")
mediator_text = mediator_text.replace(
    "            keep_alive: crate::DEFAULT_KEEP_ALIVE,",
    "            keep_alive: crate::DEFAULT_KEEP_ALIVE,\n            pending_registration: None,",
)
mediator_path.write_text(mediator_text, encoding="utf-8", newline="")
print("PATCHED: src/rendezvous_mediator.rs (nonce-bound registration state)")

patch_once(
    mediator_rel,
    '''                    Ok(register_pk_response::Result::OK) => {
                        Config::set_key_confirmed(true);''',
    '''                    Ok(register_pk_response::Result::OK) => {
                        let Some((nonce, uuid, pk, issued_at)) = self.pending_registration.clone() else {
                            log::warn!("Ignoring SanaDesk ID assignment without a matching pending registration");
                            Config::set_key_confirmed(false);
                            return Ok(());
                        };
                        let assigned_id = rpr.id.trim();
                        if assigned_id.len() != 16 || !hbb_common::is_valid_custom_id(assigned_id) {
                            log::error!("SanaDesk server returned an invalid assigned ID");
                            Config::set_key_confirmed(false);
                            return Ok(());
                        }
                        if rpr.sanadesk_nonce.as_ref() != nonce.as_slice() {
                            log::warn!("Ignoring stale or replayed SanaDesk ID assignment response");
                            return Ok(());
                        }
                        let expected_payload = sanadesk_registration_response_payload(
                            assigned_id,
                            &uuid,
                            &pk,
                            &nonce,
                            issued_at,
                        );
                        let Some(root_public_key) = crate::common::get_rs_pk(config::RS_PUB_KEY) else {
                            log::error!("Invalid embedded SanaDesk server root public key");
                            Config::set_key_confirmed(false);
                            return Ok(());
                        };
                        match sign::verify(&rpr.sanadesk_identity_signature, &root_public_key) {
                            Ok(verified) if verified == expected_payload => {}
                            _ => {
                                log::error!("SanaDesk server ID assignment signature verification failed");
                                Config::set_key_confirmed(false);
                                self.pending_registration = None;
                                return Ok(());
                            }
                        }
                        Config::set_server_assigned_id(assigned_id);
                        self.pending_registration = None;
                        Config::set_key_confirmed(true);''',
)
patch_once(
    mediator_rel,
    '''        let mut msg_out = Message::new();
        let pk = Config::get_key_pair().1;
        let uuid = hbb_common::get_uuid();
        let id = Config::get_id();
        msg_out.set_register_pk(RegisterPk {
            id,
            uuid: uuid.into(),
            pk: pk.into(),
            no_register_device: Config::no_register_device(),
            ..Default::default()
        });
        socket.send(&msg_out).await?;''',
    '''        let mut msg_out = Message::new();
        let (secret_key_bytes, pk) = Config::get_key_pair();
        let secret_key = sign::SecretKey::from_slice(&secret_key_bytes)
            .ok_or_else(|| anyhow::anyhow!("Invalid SanaDesk device private key"))?;
        let uuid = hbb_common::get_uuid();
        let nonce = hbb_common::sodiumoxide::randombytes::randombytes(32);
        let issued_at = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map_err(|_| anyhow::anyhow!("System clock is before the Unix epoch"))?
            .as_secs();
        let request_payload =
            sanadesk_registration_request_payload(&uuid, &pk, &nonce, issued_at);
        let identity_proof = sign::sign(&request_payload, &secret_key);
        self.pending_registration =
            Some((nonce.clone(), uuid.clone(), pk.clone(), issued_at));
        msg_out.set_register_pk(RegisterPk {
            // The ID field is for upstream wire compatibility only. The server ignores it.
            id: Config::get_id(),
            uuid: uuid.into(),
            pk: pk.into(),
            no_register_device: Config::no_register_device(),
            sanadesk_nonce: nonce.into(),
            sanadesk_identity_proof: identity_proof.into(),
            sanadesk_issued_at: issued_at,
            ..Default::default()
        });
        socket.send(&msg_out).await?;''',
)

# Static contracts: no client-side ID creation or unsigned assignment acceptance.
proto = (root / proto_rel).read_text(encoding="utf-8")
config = (root / config_rel).read_text(encoding="utf-8")
ipc = (root / ipc_rel).read_text(encoding="utf-8")
mediator = (root / mediator_rel).read_text(encoding="utf-8")
ui = (root / ui_rel).read_text(encoding="utf-8")
checks = (
    (proto, "bytes sanadesk_nonce = 6;", "client nonce protocol field missing"),
    (proto, "bytes sanadesk_identity_proof = 7;", "device proof-of-possession protocol field missing"),
    (proto, "uint64 sanadesk_issued_at = 8;", "signed registration timestamp protocol field missing"),
    (proto, "bytes sanadesk_identity_signature = 6;", "signed ID response protocol field missing"),
    (config, "id_assigned_by_server: bool", "server-assignment marker missing"),
    (config, "pub fn set_server_assigned_id(id: &str)", "verified server-ID persistence missing"),
    (config, "Clearing legacy non-server ID", "legacy ID migration missing"),
    (config, "pub fn is_disable_change_id() -> bool {\n        true", "manual Change ID is not disabled"),
    (ipc, "Config::set_server_assigned_id(&v);", "Windows service sync loses server-assignment trust"),
    (mediator, "use hbb_common::sodiumoxide::crypto::sign;", "client must use the sodiumoxide crate re-exported by hbb_common"),
    (mediator, "hbb_common::sodiumoxide::randombytes::randombytes(32)", "client nonce source must use hbb_common's sodiumoxide re-export"),
    (mediator, "SanaDesk-Register-Request-v1", "client proof payload helper missing"),
    (mediator, "sanadesk_issued_at: issued_at", "client registration timestamp is not sent"),
    (mediator, "duration_since(std::time::UNIX_EPOCH)", "client registration timestamp is not generated"),
    (mediator, "pending_registration: Option<(Vec<u8>, Vec<u8>, Vec<u8>, u64)>", "pending registration does not retain the signed timestamp"),
    (mediator, "SanaDesk-Register-Response-v1", "client allocation response payload helper missing"),
    (mediator, "pending_registration: Option<(Vec<u8>, Vec<u8>, Vec<u8>)>", "pending nonce/identity binding missing"),
    (mediator, "sanadesk_identity_proof: identity_proof.into()", "client does not prove private-key ownership"),
    (mediator, "sanadesk_nonce: nonce.into()", "client request nonce missing"),
    (mediator, "rpr.sanadesk_nonce.as_ref() != nonce.as_slice()", "stale/replayed responses are not rejected"),
    (mediator, "sign::verify(&rpr.sanadesk_identity_signature, &root_public_key)", "server assignment signature is not verified"),
    (mediator, "Config::set_server_assigned_id(assigned_id);", "ID is persisted before/without server signature validation"),
    (ui, "SanaDesk device IDs are assigned by the server", "client-selected ID API remains enabled"),
    ((root / "src/ui/index.tis").read_text(encoding="utf-8"), "const disable_change_id = true;", "Sciter Change ID menu is still enabled"),
    ((root / "flutter/lib/common.dart").read_text(encoding="utf-8"), "bool isChangeIdDisabled() => true;", "Flutter Change ID menu is still enabled"),
)
missing = [message for source, needle, message in checks if needle not in source]
if missing:
    raise SystemExit("ERROR: SanaDesk client identity validation failed: " + "; ".join(missing))
if "Config::gen_id()" in config or "fn get_auto_id()" in config or "fn gen_id()" in config:
    raise SystemExit("ERROR: a client-side ID generator remains reachable")
print("SUCCESS: SanaDesk client server-assigned ID protocol validated.")
print(" - Client proves ownership of its persistent device key.")
print(" - Client accepts and stores an ID only after nonce and root-signature validation.")
print(" - Local ID generation and user-selected Change ID are disabled.")
print(" - The same client patch is used for x86 Sciter and x64 Flutter.")
