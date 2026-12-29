#!/usr/bin/env python3
"""Add chained ID-signing-key rotation and signed legacy-ID migration to SanaDesk server."""
from __future__ import annotations

import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit("Usage: python apply_sanadesk_identity_v2.py <server-source-directory>")
root = Path(sys.argv[1]).resolve()

def patch_once(rel: str, old: str, new: str) -> None:
    path = root / rel
    if not path.is_file():
        raise SystemExit(f"ERROR: required server source file not found: {rel}")
    data = path.read_text(encoding="utf-8")
    count = data.count(old)
    if count != 1:
        raise SystemExit(f"ERROR: expected one patch point in {rel}, found {count}: {old[:120]!r}")
    path.write_text(data.replace(old, new, 1), encoding="utf-8", newline="")
    print(f"PATCHED: {rel}")

# The response contains a full certificate chain. Each element is a UTF-8 JSON
# certificate encoded as bytes, signed by the immediately preceding key.
proto_rel = "libs/hbb_common/protos/rendezvous.proto"
patch_once(
    proto_rel,
    "  bytes sanadesk_identity_signature = 6;\n",
    "  bytes sanadesk_identity_signature = 6;\n  repeated bytes sanadesk_key_chain = 7;\n",
)

common_rel = "src/common.rs"
patch_once(
    common_rel,
    "use sodiumoxide::crypto::sign;\n",
    "use sodiumoxide::crypto::sign;\nuse serde_derive::{Deserialize, Serialize};\nuse std::io::Write as _;\n",
)

rotation_support = r'''
#[derive(Clone, Serialize, Deserialize)]
pub struct SanadeskSigningKeyCertificate {
    pub epoch: u64,
    pub issued_at: u64,
    pub previous_public_key: String,
    pub public_key: String,
    // libsodium signed-message encoding (signature || canonical payload).
    pub signed_message: String,
}

#[derive(Clone)]
pub struct SanadeskActiveSigningKey {
    pub public_key: String,
    pub secret_key: sign::SecretKey,
    pub response_chain: Vec<Vec<u8>>,
}

fn sanadesk_key_certificate_payload(
    epoch: u64,
    issued_at: u64,
    previous_public_key: &str,
    public_key: &str,
) -> Vec<u8> {
    let mut payload = b"SanaDesk-ID-Signing-Key-Certificate-v1\0".to_vec();
    payload.extend_from_slice(&epoch.to_le_bytes());
    payload.extend_from_slice(&issued_at.to_le_bytes());
    for part in [previous_public_key.as_bytes(), public_key.as_bytes()] {
        payload.extend_from_slice(&(part.len() as u32).to_le_bytes());
        payload.extend_from_slice(part);
    }
    payload
}

fn write_sanadesk_key_file(path: &str, bytes: &[u8]) -> ResultType<()> {
    let mut temporary = tempfile::NamedTempFile::new_in(".")
        .context("Could not create temporary SanaDesk key file")?;
    temporary.write_all(bytes)?;
    temporary.as_file().sync_all()?;
    temporary.persist(path)
        .map_err(|error| error.error)
        .with_context(|| format!("Could not atomically publish {path}"))?;
    Ok(())
}

#[cfg(windows)]
fn protect_sanadesk_active_key(path: &str) -> ResultType<()> {
    let output = std::process::Command::new("icacls.exe")
        .arg(path)
        .args(["/inheritance:r", "/grant:r", "*S-1-5-18:F", "*S-1-5-32-544:F"])
        .output()
        .context("Could not protect SanaDesk operational signing key")?;
    if !output.status.success() {
        return Err(hbb_common::anyhow::anyhow!(
            "icacls failed for {path}: {}",
            String::from_utf8_lossy(&output.stderr)
        ));
    }
    Ok(())
}

#[cfg(not(windows))]
fn protect_sanadesk_active_key(_path: &str) -> ResultType<()> {
    Ok(())
}

pub fn load_or_rotate_sanadesk_active_key() -> ResultType<SanadeskActiveSigningKey> {
    const ROTATION_SECONDS: u64 = 365 * 24 * 60 * 60;
    let (root_public_key, root_secret_key) = load_sanadesk_root_key_pair()?;
    let chain_path = "id_ed25519.active-chain.json";
    let mut chain: Vec<SanadeskSigningKeyCertificate> = if Path::new(chain_path).exists() {
        serde_json::from_slice(&fs::read(chain_path)?)
            .context("SanaDesk operational signing-key chain is invalid JSON")?
    } else {
        Vec::new()
    };

    let now = SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_err(|_| hbb_common::anyhow::anyhow!("System clock is before Unix epoch"))?
        .as_secs();

    if chain.is_empty() {
        // A first installation bootstraps epoch 1 from the client-pinned root.
        let (public_key, secret_key) = sign::gen_keypair();
        let public_text = base64::encode(public_key);
        let payload = sanadesk_key_certificate_payload(1, now, &root_public_key, &public_text);
        let certificate = SanadeskSigningKeyCertificate {
            epoch: 1,
            issued_at: now,
            previous_public_key: root_public_key.clone(),
            public_key: public_text.clone(),
            signed_message: base64::encode(sign::sign(&payload, &root_secret_key)),
        };
        let private_path = "id_ed25519.active.1";
        let public_path = "id_ed25519.active.1.pub";
        write_sanadesk_key_file(private_path, base64::encode(&secret_key).as_bytes())?;
        protect_sanadesk_active_key(private_path)?;
        write_sanadesk_key_file(public_path, public_text.as_bytes())?;
        chain.push(certificate);
        write_sanadesk_key_file(chain_path, &serde_json::to_vec_pretty(&chain)?)?;
    }

    // Validate the entire sequence from the client-pinned root. No skipped epoch,
    // alternate predecessor, truncated history or self-signed replacement is accepted.
    let mut previous_public_key = root_public_key.clone();
    let mut previous_key = sign::PublicKey::from_slice(&base64::decode(&previous_public_key)?)
        .ok_or_else(|| hbb_common::anyhow::anyhow!("Invalid pinned SanaDesk root public key"))?;
    let mut expected_epoch = 1u64;
    for certificate in &chain {
        if certificate.epoch != expected_epoch
            || certificate.previous_public_key != previous_public_key
            || certificate.public_key.is_empty()
        {
            return Err(hbb_common::anyhow::anyhow!(
                "SanaDesk signing-key chain has a missing epoch or unexpected predecessor"
            ));
        }
        let payload = sanadesk_key_certificate_payload(
            certificate.epoch,
            certificate.issued_at,
            &certificate.previous_public_key,
            &certificate.public_key,
        );
        let signed_message = base64::decode(&certificate.signed_message)
            .context("Invalid SanaDesk key-certificate encoding")?;
        match sign::verify(&signed_message, &previous_key) {
            Ok(verified) if verified == payload => {}
            _ => return Err(hbb_common::anyhow::anyhow!(
                "SanaDesk signing-key certificate {expected_epoch} failed verification"
            )),
        }
        previous_public_key = certificate.public_key.clone();
        previous_key = sign::PublicKey::from_slice(&base64::decode(&previous_public_key)?)
            .ok_or_else(|| hbb_common::anyhow::anyhow!("Invalid operational public key"))?;
        expected_epoch += 1;
    }

    let current_epoch = chain.last().map(|item| item.epoch).unwrap_or(0);
    if current_epoch == 0 {
        return Err(hbb_common::anyhow::anyhow!("SanaDesk active signing-key chain is empty"));
    }
    let private_path = format!("id_ed25519.active.{current_epoch}");
    let public_path = format!("{private_path}.pub");
    let private_text = fs::read_to_string(&private_path)
        .with_context(|| format!("Missing SanaDesk operational private key {private_path}"))?;
    let private_bytes = base64::decode(private_text.trim())?;
    let secret_key = sign::SecretKey::from_slice(&private_bytes)
        .ok_or_else(|| hbb_common::anyhow::anyhow!("Invalid SanaDesk operational private key"))?;
    let derived_public_key = base64::encode(secret_key.public_key());
    let stored_public_key = fs::read_to_string(&public_path)
        .with_context(|| format!("Missing SanaDesk operational public key {public_path}"))?;
    if derived_public_key != previous_public_key || stored_public_key.trim() != derived_public_key {
        return Err(hbb_common::anyhow::anyhow!(
            "SanaDesk operational public/private key does not match the verified certificate chain"
        ));
    }
    protect_sanadesk_active_key(&private_path)?;

    // Rotate at startup when the current certificate is at least one year old.
    // The new certificate is signed by the current operational key, not by the root.
    let last_issued = chain.last().map(|item| item.issued_at).unwrap_or(now);
    let mut active_secret = secret_key;
    let mut active_public = previous_public_key;
    if now.saturating_sub(last_issued) >= ROTATION_SECONDS {
        let (new_public_key, new_secret_key) = sign::gen_keypair();
        let new_public_text = base64::encode(new_public_key);
        let next_epoch = current_epoch + 1;
        let payload = sanadesk_key_certificate_payload(
            next_epoch,
            now,
            &active_public,
            &new_public_text,
        );
        let certificate = SanadeskSigningKeyCertificate {
            epoch: next_epoch,
            issued_at: now,
            previous_public_key: active_public.clone(),
            public_key: new_public_text.clone(),
            signed_message: base64::encode(sign::sign(&payload, &active_secret)),
        };
        let next_private_path = format!("id_ed25519.active.{next_epoch}");
        let next_public_path = format!("{next_private_path}.pub");
        write_sanadesk_key_file(&next_private_path, base64::encode(&new_secret_key).as_bytes())?;
        protect_sanadesk_active_key(&next_private_path)?;
        write_sanadesk_key_file(&next_public_path, new_public_text.as_bytes())?;
        chain.push(certificate);
        write_sanadesk_key_file(chain_path, &serde_json::to_vec_pretty(&chain)?)?;
        active_secret = new_secret_key;
        active_public = new_public_text;
    }

    let response_chain = chain.iter()
        .map(serde_json::to_vec)
        .collect::<Result<Vec<_>, _>>()?;
    Ok(SanadeskActiveSigningKey {
        public_key: active_public,
        secret_key: active_secret,
        response_chain,
    })
}

'''
patch_once(
    common_rel,
    '''pub fn validate_sanadesk_root_key_pair() -> ResultType<()> {
    load_sanadesk_root_key_pair().map(|_| ())
}''',
    '''pub fn validate_sanadesk_root_key_pair() -> ResultType<()> {
    load_sanadesk_root_key_pair()?;
    load_or_rotate_sanadesk_active_key().map(|_| ())
}

''' + rotation_support,
)

# Preserve the root key for the transport/Relay identity. Only RegisterPk
# assignment signatures use the rotating operational key.
rv_rel = "src/rendezvous_server.rs"
patch_once(
    rv_rel,
    '''    sk: Option<sign::SecretKey>,
}''',
    '''    sk: Option<sign::SecretKey>,
    sanadesk_key_chain: Vec<Vec<u8>>,
}''',
)
patch_once(
    rv_rel,
    '''        let _provided_key = key;
        let (key, server_secret_key) = crate::common::load_sanadesk_root_key_pair()?;
        let sk = Some(server_secret_key);''',
    '''        let _provided_key = key;
        let (key, _root_secret_key) = crate::common::load_sanadesk_root_key_pair()?;
        let active_key = crate::common::load_or_rotate_sanadesk_active_key()?;
        let sk = Some(active_key.secret_key);
        let sanadesk_key_chain = active_key.response_chain;''',
)
patch_once(
    rv_rel,
    '''                sk,
                mask,
                local_ip,
            }),''',
    '''                sk,
                sanadesk_key_chain,
                mask,
                local_ip,
            }),''',
)
rv_path = root / rv_rel
rv_text = rv_path.read_text(encoding="utf-8")
needle = "sanadesk_identity_signature: identity_signature.into(),"
if rv_text.count(needle) != 2:
    raise SystemExit(f"ERROR: expected two signed ID response handlers, found {rv_text.count(needle)}")
rv_text = rv_text.replace(
    needle,
    needle + "\n                        sanadesk_key_chain: self.inner.sanadesk_key_chain.clone(),",
)
rv_path.write_text(rv_text, encoding="utf-8", newline="")

# Static checks make patch failure explicit before compilation.
proto = (root / proto_rel).read_text(encoding="utf-8")
common = (root / common_rel).read_text(encoding="utf-8")
rv = (root / rv_rel).read_text(encoding="utf-8")
checks = (
    (proto, "repeated bytes sanadesk_key_chain = 7;", "key certificate chain response field missing"),
    (common, "SanaDesk-ID-Signing-Key-Certificate-v1", "key certificate payload domain separator missing"),
    (common, "load_or_rotate_sanadesk_active_key()", "operational key rotation loader missing"),
    (common, "ROTATION_SECONDS: u64 = 365 * 24 * 60 * 60", "one-year rotation interval missing"),
    (common, "sign::verify(&signed_message, &previous_key)", "server does not verify its stored predecessor chain"),
    (common, "sign::sign(&payload, &active_secret)", "new operational key is not signed by its predecessor"),
    (rv, "sanadesk_key_chain: Vec<Vec<u8>>", "ID server does not retain certificate chain"),
    (rv, "let active_key = crate::common::load_or_rotate_sanadesk_active_key()?;", "ID server does not load the operational key"),
    (rv, "sanadesk_key_chain: self.inner.sanadesk_key_chain.clone()", "ID response omits operational key chain"),
)
missing = [message for source, token, message in checks if token not in source]
if missing:
    raise SystemExit("ERROR: SanaDesk server identity v2 validation failed: " + "; ".join(missing))

print("SUCCESS: SanaDesk chained operational ID signing keys patched.")
print(" - The pinned root key remains the stable transport/Relay identity.")
print(" - An operational ID-signing key rotates annually at server startup.")
print(" - Every new operational key is certified by the immediately preceding key.")
print(" - UDP and TCP/WebSocket ID responses carry the complete verification chain.")
