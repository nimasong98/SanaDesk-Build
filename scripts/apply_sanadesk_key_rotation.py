#!/usr/bin/env python3
"""Add server-signed SanaDesk ID-server key rotation to the RustDesk client."""
from __future__ import annotations

import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit("Usage: python apply_sanadesk_key_rotation.py <client-source-directory>")
root = Path(sys.argv[1]).resolve()

def patch_once(rel: str, old: str, new: str) -> None:
    path = root / rel
    if not path.is_file():
        raise SystemExit(f"ERROR: required client source file not found: {rel}")
    data = path.read_text(encoding="utf-8")
    count = data.count(old)
    if count != 1:
        raise SystemExit(
            f"ERROR: expected exactly one key-rotation patch point in {rel}, found {count}: {old[:120]!r}"
        )
    path.write_text(data.replace(old, new, 1), encoding="utf-8", newline="")
    print(f"PATCHED: {rel}")

# The certificate is carried by the ordinary RegisterPkResponse from the ID
# server. Its signature is rooted in the original SanaDesk public key embedded
# in the client; no domain, URL, web API, or third-party endpoint is consulted.
proto_rel = "libs/hbb_common/protos/rendezvous.proto"
patch_once(
    proto_rel,
    "  string id = 3;\n}",
    """  string id = 3;
  ServerKeyCertificate server_key_certificate = 4;
}

message ServerKeyCertificate {
  // Monotonic generation assigned by the SanaDesk ID server.
  uint64 epoch = 1;
  // Unix timestamp when the ID server generated this key.
  uint64 issued_at = 2;
  // Ed25519 public key used to sign peer-ID assertions.
  bytes public_key = 3;
  // Signed domain-separated certificate payload, signed by the pinned root key.
  bytes signature = 4;
}""",
)

config_rel = "libs/hbb_common/src/config.rs"
patch_once(
    config_rel,
    """    #[serde(default, deserialize_with = "deserialize_bool")]
    key_confirmed: bool,
    #[serde(default, deserialize_with = "deserialize_hashmap_string_bool")]
    keys_confirmed: HashMap<String, bool>,""",
    """    #[serde(default, deserialize_with = "deserialize_bool")]
    key_confirmed: bool,
    // SanaDesk's server-issued operational key is separate from legacy RustDesk
    // options so stale profile values cannot override the verified key.
    #[serde(default, deserialize_with = "deserialize_string")]
    sanadesk_server_key: String,
    #[serde(default)]
    sanadesk_server_key_epoch: u64,
    #[serde(default, deserialize_with = "deserialize_hashmap_string_bool")]
    keys_confirmed: HashMap<String, bool>,""",
)

patch_once(
    config_rel,
    """    pub fn get_host_key_confirmed(host: &str) -> bool {""",
    """    /// Returns the last server key whose certificate was validated against the
    /// embedded SanaDesk root. Before the first certificate, use the root key.
    pub fn get_sanadesk_server_key(root_key: &str) -> String {
        let config = CONFIG.read().unwrap();
        if config.sanadesk_server_key.is_empty() {
            root_key.to_owned()
        } else {
            config.sanadesk_server_key.clone()
        }
    }

    /// Persists a server key only when its signed generation is not a rollback.
    /// A generation can never be rebound to a different public key.
    pub fn set_sanadesk_server_key(key: &str, epoch: u64) -> Result<bool, String> {
        if key.is_empty() || epoch == 0 {
            return Err("empty SanaDesk server key or invalid generation".to_owned());
        }
        let mut config = CONFIG.write().unwrap();
        if epoch < config.sanadesk_server_key_epoch {
            return Err(format!(
                "SanaDesk server-key rollback rejected: received generation {}, stored {}",
                epoch, config.sanadesk_server_key_epoch
            ));
        }
        if epoch == config.sanadesk_server_key_epoch
            && !config.sanadesk_server_key.is_empty()
            && config.sanadesk_server_key != key
        {
            return Err("SanaDesk server-key generation was rebound to a different key".to_owned());
        }
        if config.sanadesk_server_key == key && config.sanadesk_server_key_epoch == epoch {
            return Ok(false);
        }
        config.sanadesk_server_key = key.to_owned();
        config.sanadesk_server_key_epoch = epoch;
        config.key_confirmed = false;
        config.keys_confirmed.clear();
        config.store();
        Ok(true)
    }

    pub fn get_host_key_confirmed(host: &str) -> bool {""",
)

common_rel = "src/common.rs"
patch_once(
    common_rel,
    """pub async fn get_key(sync: bool) -> String {
    #[cfg(windows)]
    if let Ok(lic) = crate::platform::windows::get_license_from_exe_name() {
        if !lic.key.is_empty() {
            return lic.key;
        }
    }
    #[cfg(target_os = "ios")]
    let mut key = Config::get_option("key");
    #[cfg(not(target_os = "ios"))]
    let mut key = if sync {
        Config::get_option("key")
    } else {
        let mut options = crate::ipc::get_options_async().await;
        options.remove("key").unwrap_or_default()
    };
    if key.is_empty() {
        key = config::RS_PUB_KEY.to_owned();
    }
    key
}""",
    """pub async fn get_key(_sync: bool) -> String {
    Config::get_sanadesk_server_key(config::RS_PUB_KEY)
}

/// Verifies a server-issued key certificate using the immutable SanaDesk root
/// key embedded in the binary, then stores the operational key monotonically.
pub fn accept_sanadesk_server_key_certificate(
    certificate: &ServerKeyCertificate,
) -> ResultType<bool> {
    if certificate.epoch == 0 || certificate.public_key.len() != sign::PUBLICKEYBYTES {
        bail!("Invalid SanaDesk server-key certificate fields");
    }
    let root_bytes = base64::decode(config::RS_PUB_KEY)
        .map_err(|_| anyhow!("Invalid embedded SanaDesk root public key"))?;
    let root_pk = sign::PublicKey::from_slice(&root_bytes)
        .ok_or_else(|| anyhow!("Invalid embedded SanaDesk root public-key length"))?;
    let mut signed_payload = b"SanaDesk-ID-Key-Certificate-v1\\0".to_vec();
    signed_payload.extend_from_slice(&certificate.epoch.to_le_bytes());
    signed_payload.extend_from_slice(&certificate.issued_at.to_le_bytes());
    signed_payload.extend_from_slice(&certificate.public_key);
    let verified_payload = sign::verify(&certificate.signature, &root_pk)
        .map_err(|_| anyhow!("SanaDesk server-key certificate signature verification failed"))?;
    if verified_payload != signed_payload {
        bail!("SanaDesk server-key certificate payload mismatch");
    }
    let operational_key = base64::encode(&certificate.public_key);
    Config::set_sanadesk_server_key(&operational_key, certificate.epoch)
        .map_err(|message| anyhow!(message))
}
""",
)

mediator_rel = "src/rendezvous_mediator.rs"
patch_once(
    mediator_rel,
    """            Some(rendezvous_message::Union::RegisterPkResponse(rpr)) => {
                update_latency();
                match rpr.result.enum_value() {""",
    """            Some(rendezvous_message::Union::RegisterPkResponse(rpr)) => {
                update_latency();
                if let Some(certificate) = rpr.server_key_certificate.as_ref() {
                    crate::common::accept_sanadesk_server_key_certificate(certificate)?;
                }
                match rpr.result.enum_value() {""",
)

# Refuse partial application: all three layers must be present in the final tree.
proto = (root / proto_rel).read_text(encoding="utf-8")
config = (root / config_rel).read_text(encoding="utf-8")
common = (root / common_rel).read_text(encoding="utf-8")
mediator = (root / mediator_rel).read_text(encoding="utf-8")
checks = (
    (proto, "ServerKeyCertificate server_key_certificate = 4;", "response certificate field is missing"),
    (proto, "uint64 epoch = 1;", "certificate generation field is missing"),
    (config, "sanadesk_server_key_epoch: u64", "persistent generation is missing"),
    (config, "SanaDesk server-key rollback rejected", "anti-rollback check is missing"),
    (common, "sign::verify(&certificate.signature, &root_pk)", "root signature verification is missing"),
    (common, "Config::get_sanadesk_server_key(config::RS_PUB_KEY)", "dynamic verified-key lookup is missing"),
    (mediator, "accept_sanadesk_server_key_certificate(certificate)?", "registration response does not process certificates"),
)
missing = [message for source, needle, message in checks if needle not in source]
if missing:
    raise SystemExit("ERROR: SanaDesk client key-rotation validation failed: " + "; ".join(missing))

print("SUCCESS: SanaDesk client key-rotation patch validated.")
print(" - The current public key comes only from the configured SanaDesk ID server response.")
print(" - Certificates are verified against the pinned embedded root key.")
print(" - Verified keys are persisted and lower generations are rejected.")
print(" - No domain, URL, HTTP API, or external key service is used.")
