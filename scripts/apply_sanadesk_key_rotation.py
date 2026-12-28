#!/usr/bin/env python3
"""Patch the pinned SanaDesk client for root-certified operational ID-key rotation."""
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

# RegisterPkResponse.id field 3 is added by the preceding SanaDesk
# server-assigned-ID patch. Preserve it and add the certificate in a new field.
proto_rel = "libs/hbb_common/protos/rendezvous.proto"
patch_once(
    proto_rel,
    """  int32 keep_alive = 2;
  string id = 3;
}""",
    """  int32 keep_alive = 2;
  string id = 3;
  ServerKeyCertificate server_key_certificate = 4;
}""",
)
patch_once(
    proto_rel,
    """  ServerKeyCertificate server_key_certificate = 4;
}

message PunchHoleResponse {""",
    """  ServerKeyCertificate server_key_certificate = 4;
}

message ServerKeyCertificate {
  uint64 epoch = 1;
  uint64 issued_at = 2;
  bytes public_key = 3;
  // Ed25519 signed message: domain || epoch || issued_at || expires_at || public_key.
  bytes signature = 4;
  uint64 expires_at = 5;
}

message PunchHoleResponse {""",
)
patch_once(
    proto_rel,
    """  string webrtc_sdp_answer = 12;
}

message ConfigUpdate {""",
    """  string webrtc_sdp_answer = 12;
  // New-client identity signature; field 2 remains the legacy root-key signature.
  bytes sanadesk_pk = 13;
  ServerKeyCertificate server_key_certificate = 14;
}

message ConfigUpdate {""",
)
patch_once(
    proto_rel,
    """  string webrtc_sdp_answer = 12;
}

message SoftwareUpdate {""",
    """  string webrtc_sdp_answer = 12;
  // New-client identity signature; the existing pk oneof remains unchanged.
  bytes sanadesk_pk = 13;
  ServerKeyCertificate server_key_certificate = 14;
}

message SoftwareUpdate {""",
)

config_rel = "libs/hbb_common/src/config.rs"
patch_once(
    config_rel,
    """    #[serde(default, deserialize_with = "deserialize_hashmap_string_bool")]
    keys_confirmed: HashMap<String, bool>,""",
    """    #[serde(default, deserialize_with = "deserialize_hashmap_string_bool")]
    keys_confirmed: HashMap<String, bool>,
    // SanaDesk operational signing key. The licence/authentication root key is
    // deliberately not replaced by this value.
    #[serde(default, deserialize_with = "deserialize_string")]
    sanadesk_active_server_key: String,
    #[serde(default)]
    sanadesk_active_server_key_epoch: u64,
    #[serde(default)]
    sanadesk_previous_server_key_epoch: u64,
    // Preserve a bounded history for handshakes already in flight during rotation.
    #[serde(default)]
    sanadesk_previous_server_keys: Vec<String>,""",
)
patch_once(
    config_rel,
    """    pub fn get_host_key_confirmed(host: &str) -> bool {""",
    """    /// Returns the last root-certified SanaDesk operational signing key.
    /// Falls back to the immutable embedded root for old servers and first contact.
    pub fn get_sanadesk_server_signing_keys(root_key: &str) -> Vec<String> {
        let config = CONFIG.read().unwrap();
        let mut keys = Vec::new();
        if !config.sanadesk_active_server_key.is_empty() {
            keys.push(config.sanadesk_active_server_key.clone());
        }
        for key in config.sanadesk_previous_server_keys.iter().rev() {
            if !keys.contains(key) {
                keys.push(key.clone());
            }
        }
        if keys.is_empty() {
            keys.push(root_key.to_owned());
        }
        keys
    }

    /// Persists an operational key only after its certificate was verified.
    /// A generation can never be rolled back or rebound to a different key.
    pub fn set_sanadesk_active_server_key(
        key: &str,
        epoch: u64,
    ) -> Result<bool, String> {
        if key.is_empty() || epoch == 0 {
            return Err("empty SanaDesk operational key or invalid generation".to_owned());
        }
        let mut config = CONFIG.write().unwrap();
        if epoch < config.sanadesk_active_server_key_epoch {
            // A response for an already-in-flight connection may arrive after a
            // newer certificate. Accept only the immediately previous key already
            // pinned in local history; never change the active generation backwards.
            if epoch == config.sanadesk_previous_server_key_epoch
                && config.sanadesk_previous_server_keys.iter().any(|known| known == key)
            {
                return Ok(false);
            }
            return Err(format!(
                "SanaDesk server-key rollback rejected: received generation {}, stored {}",
                epoch, config.sanadesk_active_server_key_epoch
            ));
        }
        if epoch == config.sanadesk_active_server_key_epoch
            && !config.sanadesk_active_server_key.is_empty()
            && config.sanadesk_active_server_key != key
        {
            return Err("SanaDesk server-key generation was rebound to a different key".to_owned());
        }
        if epoch > config.sanadesk_active_server_key_epoch
            && !config.sanadesk_active_server_key.is_empty()
            && config.sanadesk_active_server_key == key
        {
            return Err("SanaDesk server-key generation did not rotate the public key".to_owned());
        }
        if config.sanadesk_active_server_key == key
            && config.sanadesk_active_server_key_epoch == epoch
        {
            return Ok(false);
        }
        if !config.sanadesk_active_server_key.is_empty()
            && config.sanadesk_active_server_key != key
            && !config.sanadesk_previous_server_keys.contains(&config.sanadesk_active_server_key)
        {
            config.sanadesk_previous_server_key_epoch =
                config.sanadesk_active_server_key_epoch;
            config.sanadesk_previous_server_keys
                .push(config.sanadesk_active_server_key.clone());
            // The previous generation is retained only for the 35-day
            // certificate overlap. Older certs are expired by validation.
            const MAX_PREVIOUS_KEYS: usize = 1;
            if config.sanadesk_previous_server_keys.len() > MAX_PREVIOUS_KEYS {
                let excess = config.sanadesk_previous_server_keys.len() - MAX_PREVIOUS_KEYS;
                config.sanadesk_previous_server_keys.drain(0..excess);
            }
        }
        config.sanadesk_active_server_key = key.to_owned();
        config.sanadesk_active_server_key_epoch = epoch;
        // Do not clear key_confirmed or keys_confirmed: those confirm the stable
        // root/licence identity, not the replaceable peer-identity signing key.
        config.store();
        Ok(true)
    }

    pub fn get_host_key_confirmed(host: &str) -> bool {""",
)

common_rel = "src/common.rs"
patch_once(
    common_rel,
    """pub fn pk_to_fingerprint(pk: Vec<u8>) -> String {""",
    r"""/// Verifies a SanaDesk operational-key certificate against the embedded root.
/// The certificate uses a domain-separated Ed25519 signed message, a monotonic
/// generation, and a bounded validity period (365-day rotation + 35-day grace).
pub fn verify_sanadesk_server_key_certificate(
    certificate: &ServerKeyCertificate,
    root_key: &str,
    now: u64,
) -> ResultType<(String, u64)> {
    const MAX_CERT_LIFETIME: u64 = 400 * 24 * 60 * 60;
    const ALLOWED_CLOCK_SKEW: u64 = 30 * 24 * 60 * 60;

    if certificate.epoch == 0 || certificate.public_key.len() != sign::PUBLICKEYBYTES {
        bail!("Invalid SanaDesk server-key certificate fields");
    }
    if certificate.expires_at <= certificate.issued_at
        || certificate.expires_at - certificate.issued_at > MAX_CERT_LIFETIME
    {
        bail!("Invalid SanaDesk server-key certificate validity interval");
    }
    if certificate.issued_at > now.saturating_add(ALLOWED_CLOCK_SKEW) {
        bail!("SanaDesk server-key certificate is dated too far in the future");
    }
    if certificate.expires_at <= now {
        bail!("SanaDesk server-key certificate has expired");
    }

    let root_pk = get_rs_pk(root_key)
        .ok_or_else(|| anyhow!("Invalid embedded SanaDesk root public key"))?;

    let mut signed_payload = b"SanaDesk-ID-Key-Certificate-v1\0".to_vec();
    signed_payload.extend_from_slice(&certificate.epoch.to_le_bytes());
    signed_payload.extend_from_slice(&certificate.issued_at.to_le_bytes());
    signed_payload.extend_from_slice(&certificate.expires_at.to_le_bytes());
    signed_payload.extend_from_slice(&certificate.public_key);

    let verified_payload = sign::verify(&certificate.signature, &root_pk)
        .map_err(|_| anyhow!("SanaDesk server-key certificate signature verification failed"))?;
    if verified_payload != signed_payload {
        bail!("SanaDesk server-key certificate payload mismatch");
    }

    Ok((base64::encode(&certificate.public_key), certificate.epoch))
}

/// Verifies and persists a certificate received over the normal SanaDesk
/// rendezvous protocol. No HTTP, domain, or external key service is used.
pub fn accept_sanadesk_server_key_certificate(
    certificate: &ServerKeyCertificate,
) -> ResultType<bool> {
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_err(|_| anyhow!("System clock is before the Unix epoch"))?
        .as_secs();
    let (key, epoch) =
        verify_sanadesk_server_key_certificate(certificate, config::RS_PUB_KEY, now)?;
    let changed = Config::set_sanadesk_active_server_key(
        &key,
        epoch,
    )
    .map_err(|message| anyhow!(message))?;
    if changed {
        log::info!(
            "Accepted SanaDesk ID-server operational signing key generation {}",
            epoch
        );
    }
    Ok(changed)
}

/// Selects the signed peer identity sent beside the matching server certificate.
/// An old server has no certificate and continues using its legacy root signature.
pub fn select_sanadesk_peer_signature(
    certificate: Option<&ServerKeyCertificate>,
    operational_signature: &[u8],
    legacy_root_signature: &[u8],
    expected_peer_id: &str,
) -> ResultType<Vec<u8>> {
    match certificate {
        Some(certificate) => {
            accept_sanadesk_server_key_certificate(certificate)?;
            if operational_signature.is_empty() {
                bail!("SanaDesk server sent a key certificate without an operational peer signature");
            }
            let active_key = get_rs_pk(&base64::encode(&certificate.public_key))
                .ok_or_else(|| anyhow!("Invalid SanaDesk operational public key"))?;
            let (signed_peer_id, _) = decode_id_pk(operational_signature, &active_key)
                .map_err(|_| anyhow!("SanaDesk operational peer signature is invalid"))?;
            if signed_peer_id != expected_peer_id {
                bail!("SanaDesk operational signature is for a different peer ID");
            }
            Ok(operational_signature.to_vec())
        }
        None => {
            // Backward compatibility: old servers know only the legacy root-signed pk field.
            Ok(legacy_root_signature.to_vec())
        }
    }
}

pub fn pk_to_fingerprint(pk: Vec<u8>) -> String {""",
)

patch_once(
    common_rel,
    """mod tests {
    use super::*;""",
    """mod tests {
    use super::*;

    #[test]
    fn sanadesk_key_certificate_is_root_authenticated_and_time_limited() {
        let now = 1_800_000_000u64;
        let (root_pk, root_sk) = sign::gen_keypair();
        let (active_pk, _) = sign::gen_keypair();
        let epoch = 9u64;
        let issued_at = now - 60;
        let expires_at = now + 86_400;
        let public_key = active_pk.0.to_vec();
        let mut payload = b"SanaDesk-ID-Key-Certificate-v1\\0".to_vec();
        payload.extend_from_slice(&epoch.to_le_bytes());
        payload.extend_from_slice(&issued_at.to_le_bytes());
        payload.extend_from_slice(&expires_at.to_le_bytes());
        payload.extend_from_slice(&public_key);
        let certificate = ServerKeyCertificate {
            epoch,
            issued_at,
            expires_at,
            public_key: public_key.clone().into(),
            signature: sign::sign(&payload, &root_sk).into(),
            ..Default::default()
        };

        let (verified_key, verified_epoch) =
            verify_sanadesk_server_key_certificate(
                &certificate,
                &base64::encode(&root_pk.0),
                now,
            )
            .unwrap();
        assert_eq!(verified_key, base64::encode(&public_key));
        assert_eq!(verified_epoch, epoch);

        let mut tampered = certificate.clone();
        tampered.signature = vec![0u8; 64].into();
        assert!(verify_sanadesk_server_key_certificate(
            &tampered,
            &base64::encode(&root_pk.0),
            now,
        ).is_err());

        let mut expired = certificate.clone();
        expired.expires_at = now - 1;
        assert!(verify_sanadesk_server_key_certificate(
            &expired,
            &base64::encode(&root_pk.0),
            now,
        ).is_err());

        let (other_root_pk, _) = sign::gen_keypair();
        assert!(verify_sanadesk_server_key_certificate(
            &certificate,
            &base64::encode(&other_root_pk.0),
            now,
        ).is_err());
    }

    #[test]
    fn legacy_server_signature_remains_available_without_certificate() {
        let legacy = b"legacy-root-signed-idpk";
        let selected = select_sanadesk_peer_signature(None, b"", legacy, "legacy-peer").unwrap();
        assert_eq!(selected.as_slice(), &legacy[..]);
    }""",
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

client_rel = "src/client.rs"
patch_once(
    client_rel,
    "                            signed_id_pk = ph.pk.into();",
    """                            signed_id_pk = crate::common::select_sanadesk_peer_signature(
                                ph.server_key_certificate.as_ref(),
                                &ph.sanadesk_pk,
                                &ph.pk,
                                peer,
                            )?;""",
)
patch_once(
    client_rel,
    "                        signed_id_pk = rr.pk().into();",
    """                        signed_id_pk = crate::common::select_sanadesk_peer_signature(
                            rr.server_key_certificate.as_ref(),
                            &rr.sanadesk_pk,
                            rr.pk(),
                            peer,
                        )?;""",
)
patch_once(
    client_rel,
    """        let rs_pk = get_rs_pk(if key.is_empty() {
            config::RS_PUB_KEY
        } else {
            key
        });""",
    """        // Keep the embedded root as the licence/authentication key. The
        // operational key is used only to verify new SanaDesk peer identities.
        let root_key = if key.is_empty() { config::RS_PUB_KEY } else { key };
        let active_keys = Config::get_sanadesk_server_signing_keys(root_key);
        let mut signing_keys = Vec::new();
        for active_key in &active_keys {
            if let Some(active_pk) = get_rs_pk(active_key) {
                signing_keys.push(active_pk);
            }
        }
        // Try the immutable root as a compatibility fallback for old servers.
        if !active_keys.iter().any(|active_key| active_key == root_key) {
            if let Some(root_pk) = get_rs_pk(root_key) {
                signing_keys.push(root_pk);
            }
        }""",
)
patch_once(
    client_rel,
    """        if !signed_id_pk.is_empty() {
            if let Some(rs_pk) = rs_pk {
                if let Ok((id, pk)) = decode_id_pk(&signed_id_pk, &rs_pk) {
                    if id == peer_id {
                        sign_pk = Some(sign::PublicKey(pk));
                        option_pk = Some(pk.to_vec());
                    }
                }
            }
            if sign_pk.is_none() {
                log::error!("Handshake failed: invalid public key from rendezvous server");
            }
        }""",
    """        if !signed_id_pk.is_empty() {
            for rs_pk in &signing_keys {
                if let Ok((id, pk)) = decode_id_pk(&signed_id_pk, rs_pk) {
                    if id == peer_id {
                        sign_pk = Some(sign::PublicKey(pk));
                        option_pk = Some(pk.to_vec());
                        break;
                    }
                }
            }
            if sign_pk.is_none() {
                log::error!("Handshake failed: invalid public key from SanaDesk rendezvous server");
            }
        }""",
)

# Client-side contract checks. The root key resolver must remain untouched:
# it authenticates licence_key requests and must not become the rotating key.
proto = (root / proto_rel).read_text(encoding="utf-8")
config = (root / config_rel).read_text(encoding="utf-8")
common = (root / common_rel).read_text(encoding="utf-8")
mediator = (root / mediator_rel).read_text(encoding="utf-8")
client = (root / client_rel).read_text(encoding="utf-8")
checks = (
    (proto, "ServerKeyCertificate server_key_certificate = 4;", "RegisterPkResponse certificate field is missing"),
    (proto, "bytes sanadesk_pk = 13;", "operational signature fields are missing"),
    (proto, "ServerKeyCertificate server_key_certificate = 14;", "peer-response certificate fields are missing"),
    (proto, "uint64 expires_at = 5;", "certificate expiration is missing"),
    (config, "sanadesk_active_server_key_epoch: u64", "persistent active-key generation is missing"),
    (config, "sanadesk_previous_server_keys: Vec<String>", "in-flight key-rotation history is missing"),
    (config, "sanadesk_previous_server_key_epoch: u64", "previous generation number is not persisted"),
    (config, "MAX_PREVIOUS_KEYS: usize = 1", "bounded previous-key retention is missing"),
    (config, "epoch == config.sanadesk_previous_server_key_epoch", "stale-certificate overlap is not restricted to the immediately previous generation"),
    (config, "SanaDesk server-key rollback rejected", "anti-rollback check is missing"),
    (config, "Do not clear key_confirmed or keys_confirmed", "root confirmation must survive active-key rotation"),
    (common, "sign::verify(&certificate.signature, &root_pk)", "root signature verification is missing"),
    (common, "SanaDesk-ID-Key-Certificate-v1\\0", "certificate domain separation is missing"),
    (common, "certificate.expires_at <= now", "certificate expiration validation is missing"),
    (common, "select_sanadesk_peer_signature", "peer signature selection is missing"),
    (common, "decode_id_pk(operational_signature, &active_key)", "active peer assertion is not cryptographically verified"),
    (common, "already-in-flight connection", "older certified key overlap is not supported"),
    (common, "sanadesk_key_certificate_is_root_authenticated_and_time_limited", "certificate validation unit test is missing"),
    (common, "legacy_server_signature_remains_available_without_certificate", "legacy compatibility unit test is missing"),
    (mediator, "accept_sanadesk_server_key_certificate(certificate)?", "RegisterPkResponse does not update the active key"),
    (client, "ph.server_key_certificate.as_ref()", "PunchHoleResponse certificate is not processed"),
    (client, "rr.server_key_certificate.as_ref()", "RelayResponse certificate is not processed"),
    (client, "let root_key = if key.is_empty()", "root and operational verification keys are not separated"),
    (client, "Config::get_sanadesk_server_signing_keys(root_key)", "previous certified signing keys are not considered"),
    (client, "for rs_pk in &signing_keys", "root fallback for old servers is missing"),
)
missing = [message for source, needle, message in checks if needle not in source]
if missing:
    raise SystemExit("ERROR: SanaDesk client key-rotation validation failed: " + "; ".join(missing))

# Guard the licence path: get_key() must still return RS_PUB_KEY, not the
# cached operational key. It is the value sent as licence_key to the server.
get_key_start = common.find("pub async fn get_key")
get_key_end = common.find("pub fn verify_sanadesk_server_key_certificate", get_key_start)
get_key_body = common[get_key_start:get_key_end]
if "config::RS_PUB_KEY.to_owned()" not in get_key_body:
    raise SystemExit("ERROR: SanaDesk root/licence key resolver was modified by key rotation")
if "Config::get_sanadesk_server_signing_key" in get_key_body:
    raise SystemExit("ERROR: operational key must never replace the root/licence key")

print("SUCCESS: SanaDesk client operational-key rotation patch validated.")
print(" - Root/licence authentication stays on the pinned key.")
print(" - Peer identity signatures use the certified operational key.")
print(" - Legacy root signatures remain accepted for older servers.")
print(" - UDP/TCP registration, direct/P2P and relay responses carry the certificate.")
print(" - Invalid, expired, replayed or rolled-back generations are rejected.")
print(" - No domain, URL, HTTP API, or external key service is used.")
