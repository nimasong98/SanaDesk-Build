#!/usr/bin/env python3
"""Use the two persistent SanaDesk root-key files and issue IDs server-side."""
from __future__ import annotations

import re
import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit("Usage: python apply_sanadesk_server_id_allocator.py <server-source-directory>")
root = Path(sys.argv[1]).resolve()

ROOT_PUBLIC_KEY = "szSFCIbNPOTva22j1162DKbvJjk1kRiWMq4U3jBhKNU="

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
  // Signed Unix timestamp bounds the lifetime of a captured registration packet.
  uint64 sanadesk_issued_at = 8;
}""",
)
patch_once(
    proto_rel,
    """message RegisterPkResponse {
  enum Result {""",
    """message RegisterPkResponse {
  // ID is computed by the SanaDesk server from the persistent device public key.
  string id = 3;
  reserved 4;
  bytes sanadesk_nonce = 5;
  bytes sanadesk_identity_signature = 6;
  enum Result {""",
)

common_rel = "src/common.rs"
root_key_preflight = """#[cfg(windows)]
fn set_sanadesk_private_key_acl() -> ResultType<()> {
    let apply = |args: &[&str]| -> ResultType<()> {
        let output = std::process::Command::new("icacls.exe")
            .arg("id_ed25519")
            .args(args)
            .output()
            .context("Could not run icacls.exe to protect SanaDesk's server private key")?;
        if !output.status.success() {
            return Err(hbb_common::anyhow::anyhow!(
                "icacls {:?} failed: {}",
                args,
                String::from_utf8_lossy(&output.stderr)
            ));
        }
        Ok(())
    };
    apply(&["/reset"])?;
    apply(&["/setowner", "*S-1-5-18"])?;
    apply(&[
        "/inheritance:r",
        "/grant:r",
        "*S-1-5-18:F",
        "*S-1-5-32-544:F",
    ])?;
    Ok(())
}

#[cfg(not(windows))]
fn set_sanadesk_private_key_acl() -> ResultType<()> {
    Ok(())
}

pub fn load_sanadesk_root_key_pair() -> ResultType<(String, sign::SecretKey)> {
    const EXPECTED_ROOT_PUBLIC_KEY: &str =
        "szSFCIbNPOTva22j1162DKbvJjk1kRiWMq4U3jBhKNU=";
    sodiumoxide::init()
        .map_err(|_| hbb_common::anyhow::anyhow!("Could not initialize libsodium for SanaDesk root-key validation"))?;
    set_sanadesk_private_key_acl()?;
    let private_key_text = fs::read_to_string("id_ed25519")
        .context("SanaDesk id_ed25519 private key is missing or unreadable")?;
    let private_key_bytes = base64::decode(private_key_text.trim())
        .context("SanaDesk id_ed25519 is not valid Base64")?;
    let Some(secret_key) = sign::SecretKey::from_slice(&private_key_bytes) else {
        return Err(hbb_common::anyhow::anyhow!("SanaDesk id_ed25519 is not a valid Ed25519 secret key"));
    };
    let derived_public_key = base64::encode(secret_key.public_key());
    let stored_public_key = fs::read_to_string("id_ed25519.pub")
        .context("SanaDesk id_ed25519.pub public key is missing or unreadable")?;
    if stored_public_key.trim() != derived_public_key {
        return Err(hbb_common::anyhow::anyhow!("SanaDesk id_ed25519.pub does not match id_ed25519"));
    }
    if derived_public_key != EXPECTED_ROOT_PUBLIC_KEY {
        return Err(hbb_common::anyhow::anyhow!("SanaDesk root public key does not match the key embedded in clients"));
    }
    Ok((derived_public_key, secret_key))
}

pub fn validate_sanadesk_root_key_pair() -> ResultType<()> {
    load_sanadesk_root_key_pair().map(|_| ())
}

"""
patch_once(
    common_rel,
    "pub fn gen_sk(wait: u64) -> ResultType<(String, Option<sign::SecretKey>)> {",
    root_key_preflight + "pub fn gen_sk(wait: u64) -> ResultType<(String, Option<sign::SecretKey>)> {",
)
patch_once(
    "src/main.rs",
    "        -k, --key=[KEY] 'Only allow the client with the same key'",
    "        -k, --key=[KEY] 'Only allow the client with the same key'\n        --sanadesk-key-check=[VALUE] 'Validate the existing SanaDesk root-key pair and exit'",
)
patch_once(
    "src/main.rs",
    '''    init_args(&args, "hbbs", "RustDesk ID/Rendezvous Server");
    let port = get_arg_or("port", RENDEZVOUS_PORT.to_string()).parse::<i32>()?;''',
    '''    init_args(&args, "hbbs", "RustDesk ID/Rendezvous Server");
    if get_arg("sanadesk-key-check") == "verify" {
        hbbs::common::validate_sanadesk_root_key_pair()?;
        println!("SanaDesk root key pair is valid and matches the client-pinned public key.");
        return Ok(());
    }
    let port = get_arg_or("port", RENDEZVOUS_PORT.to_string()).parse::<i32>()?;''',
)

rv_rel = "src/rendezvous_server.rs"
# A missing or mismatched key pair must stop the ID server. Never silently
# generate a new identity on a fresh machine or when the key was not copied.
patch_once(
    rv_rel,
    "        let (key, sk) = Self::get_server_sk(key)?;",
    f'''        // The permanent root key pair is shared by the GUI preflight and ID service.
        // Never invoke upstream's automatic key-generation path.
        let _provided_key = key;
        let (key, server_secret_key) = crate::common::load_sanadesk_root_key_pair()?;
        let sk = Some(server_secret_key);''',
)

# The original helper silently generated a replacement root key when the file
# was absent. It is now unreachable and removed to avoid dead code/warnings.
patch_once(
    "src/relay_server.rs",
    """fn get_server_sk(key: &str) -> ResultType<String> {
    let mut key = key.to_owned();
    if let Ok(sk) = base64::decode(&key) {
        if sk.len() == sign::SECRETKEYBYTES {
            log::info!("The key is a crypto private key");
            key = base64::encode(&sk[(sign::SECRETKEYBYTES / 2)..]);
        }
    }

    if key == "-" || key == "_" {
        let (pk, _) = crate::common::gen_sk(300)?;
        key = pk;
    }

    if !key.is_empty() {
        log::info!("Key: {}", key);
    }

    Ok(key)
}

""",
    """fn get_server_sk(_key: &str) -> ResultType<String> {
    // Relay and ID share exactly the same persistent SanaDesk root identity.
    // Never invoke upstream gen_sk(), which creates a key if the file is absent.
    let (public_key, _secret_key) = crate::common::load_sanadesk_root_key_pair()?;
    Ok(public_key)
}

""",
)
patch_once(
    rv_rel,
    """    #[inline]
    fn get_server_sk(key: &str) -> ResultType<(String, Option<sign::SecretKey>)> {
        let mut out_sk = None;
        let mut key = key.to_owned();
        if let Ok(sk) = base64::decode(&key) {
            if sk.len() == sign::SECRETKEYBYTES {
                log::info!("The key is a crypto private key");
                key = base64::encode(&sk[(sign::SECRETKEYBYTES / 2)..]);
                let mut tmp = [0u8; sign::SECRETKEYBYTES];
                tmp[..].copy_from_slice(&sk);
                out_sk = Some(sign::SecretKey(tmp));
            }
        }

        if key.is_empty() || key == "-" || key == "_" {
            let (pk, sk) = crate::common::gen_sk(0)?;
            out_sk = sk;
            if !key.is_empty() {
                key = pk;
            }
        }

        if !key.is_empty() {
            log::info!("Key: {}", key);
        }
        Ok((key, out_sk))
    }

""",
    "",
)

# Bound, short-lived nonce cache prevents the same signed UDP RegisterPk
# packet from being replayed to move a peer's recorded address.
patch_once(
    rv_rel,
    """static PUNCH_REQS: Lazy<TokioMutex<VecDeque<PunchReqEntry>>> = Lazy::new(|| TokioMutex::new(VecDeque::new()));""",
    """static PUNCH_REQS: Lazy<TokioMutex<VecDeque<PunchReqEntry>>> = Lazy::new(|| TokioMutex::new(VecDeque::new()));
static SANADESK_REGISTRATION_NONCES: Lazy<TokioMutex<HashMap<Vec<u8>, Instant>>> =
    Lazy::new(|| TokioMutex::new(HashMap::new()));
const SANADESK_NONCE_TTL_SECS: u64 = 900;
const SANADESK_NONCE_CACHE_CAP: usize = 65_536;""",
)

registration_helper = r'''    fn sanadesk_registration_request_payload(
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

    /// The ID is computed only by the server from the stable client public key.
    /// 75 bits fit a 16-character value accepted by RustDesk's custom-ID validator.
    fn sanadesk_id_from_public_key(pk: &[u8]) -> String {
        const ALPHABET: &[u8; 32] = b"ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
        let digest = sodiumoxide::crypto::hash::sha256::hash(pk).0;
        let mut id = String::with_capacity(16);
        id.push('S');
        let mut accumulator = 0u32;
        let mut bits = 0u32;
        for byte in digest.iter().take(10) {
            accumulator = (accumulator << 8) | (*byte as u32);
            bits += 8;
            while bits >= 5 && id.len() < 16 {
                bits -= 5;
                let index = ((accumulator >> bits) & 0x1f) as usize;
                id.push(ALPHABET[index] as char);
            }
        }
        id
    }

    /// Verifies proof of possession, assigns the deterministic ID, updates the
    /// existing peer registry, then signs the exact assignment with id_ed25519.
    async fn register_pk(
        &mut self,
        rk: RegisterPk,
        addr: SocketAddr,
    ) -> (register_pk_response::Result, String, Vec<u8>, Vec<u8>) {
        if rk.no_register_device {
            return (register_pk_response::Result::NOT_SUPPORT, String::new(), Vec::new(), Vec::new());
        }
        if rk.uuid.is_empty()
            || rk.uuid.len() > 128
            || rk.pk.len() != sign::PUBLICKEYBYTES
            || rk.sanadesk_nonce.len() != 32
            || rk.sanadesk_issued_at == 0
        {
            return (register_pk_response::Result::SERVER_ERROR, String::new(), Vec::new(), Vec::new());
        }
        let now = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|value| value.as_secs())
            .unwrap_or_default();
        let clock_skew = if now >= rk.sanadesk_issued_at {
            now - rk.sanadesk_issued_at
        } else {
            rk.sanadesk_issued_at - now
        };
        // Reject stale signed packets even after the in-memory cache expires;
        // the nonce cache blocks duplicate delivery inside the accepted time window.
        if clock_skew > 600 {
            // A clock problem is not an identity mismatch; do not make the client
            // discard its already-issued ID while it retries registration.
            return (register_pk_response::Result::SERVER_ERROR, String::new(), Vec::new(), Vec::new());
        }
        let Some(public_key) = sign::PublicKey::from_slice(&rk.pk) else {
            return (register_pk_response::Result::SERVER_ERROR, String::new(), Vec::new(), Vec::new());
        };
        // Client sends libsodium's signed-message format (signature || payload),
        // not a detached Signature object. Verify the complete signed message.
        let expected_proof = Self::sanadesk_registration_request_payload(
            &rk.uuid,
            &rk.pk,
            &rk.sanadesk_nonce,
            rk.sanadesk_issued_at,
        );
        match sign::verify(&rk.sanadesk_identity_proof, &public_key) {
            Ok(verified) if verified == expected_proof => {}
            _ => {
                log::warn!("Rejected SanaDesk RegisterPk without proof of device-key ownership from {}", addr);
                return (register_pk_response::Result::SERVER_ERROR, String::new(), Vec::new(), Vec::new());
            }
        }

        let id = Self::sanadesk_id_from_public_key(&rk.pk);
        if !hbb_common::is_valid_custom_id(&id) || id.len() != 16 {
            log::error!("Internal SanaDesk deterministic ID is invalid");
            return (register_pk_response::Result::SERVER_ERROR, String::new(), Vec::new(), Vec::new());
        }

        let ip = addr.ip().to_string();
        // Limit abuse before creating peer state or writing the DB.
        if !self.check_ip_blocker(&ip, &id).await {
            return (register_pk_response::Result::TOO_FREQUENT, String::new(), Vec::new(), Vec::new());
        }


        // Reject a repeated nonce for the lifetime of the signed request.
        // Entries are bounded and expire before the request timestamp becomes stale.
        let nonce = rk.sanadesk_nonce.to_vec();
        {
            let mut used_nonces = SANADESK_REGISTRATION_NONCES.lock().await;
            used_nonces.retain(|_, created| created.elapsed().as_secs() < SANADESK_NONCE_TTL_SECS);
            if used_nonces.contains_key(&nonce) || used_nonces.len() >= SANADESK_NONCE_CACHE_CAP {
                return (register_pk_response::Result::TOO_FREQUENT, String::new(), Vec::new(), Vec::new());
            }
            used_nonces.insert(nonce, Instant::now());
        }

        let peer = self.pm.get_or(&id).await;
        let (changed, ip_changed) = {
            let state = peer.read().await;
            if !state.pk.is_empty() && state.pk != rk.pk {
                log::error!("SanaDesk deterministic-ID collision detected for {}", id);
                return (register_pk_response::Result::SERVER_ERROR, String::new(), Vec::new(), Vec::new());
            }
            (
                state.socket_addr.port() == 0
                    || state.uuid != rk.uuid
                    || state.pk != rk.pk
                    || state.info.ip != ip,
                state.info.ip != ip,
            )
        };

        let mut req_pk = peer.read().await.reg_pk;
        if req_pk.1.elapsed().as_secs() > 6 {
            req_pk.0 = 0;
        } else if req_pk.0 > 2 {
            return (register_pk_response::Result::TOO_FREQUENT, String::new(), Vec::new(), Vec::new());
        }
        req_pk.0 += 1;
        req_pk.1 = Instant::now();
        peer.write().await.reg_pk = req_pk;

        if ip_changed {
            let mut lock = IP_CHANGES.lock().await;
            if let Some((tm, ips)) = lock.get_mut(&id) {
                if tm.elapsed().as_secs() > IP_CHANGE_DUR {
                    *tm = Instant::now();
                    ips.clear();
                    ips.insert(ip.clone(), 1);
                } else if let Some(value) = ips.get_mut(&ip) {
                    *value += 1;
                } else {
                    ips.insert(ip.clone(), 1);
                }
            } else {
                lock.insert(id.clone(), (Instant::now(), HashMap::from([(ip.clone(), 1)])));
            }
        }

        if changed {
            let result = self.pm.update_pk(
                id.clone(),
                peer,
                addr,
                rk.uuid.clone(),
                rk.pk.clone(),
                ip,
            ).await;
            if result != register_pk_response::Result::OK {
                return (result, String::new(), Vec::new(), Vec::new());
            }
        }

        let Some(server_secret_key) = self.inner.sk.as_ref() else {
            log::error!("SanaDesk root signing key is unavailable after startup");
            return (register_pk_response::Result::SERVER_ERROR, String::new(), Vec::new(), Vec::new());
        };
        let response_payload = Self::sanadesk_registration_response_payload(
            &id,
            &rk.uuid,
            &rk.pk,
            &rk.sanadesk_nonce,
            rk.sanadesk_issued_at,
        );
        let signature = sign::sign(&response_payload, server_secret_key);
        (
            register_pk_response::Result::OK,
            id,
            rk.sanadesk_nonce.to_vec(),
            signature,
        )
    }

'''
patch_once(
    rv_rel,
    "    #[inline]\n    async fn handle_udp(",
    registration_helper + "    #[inline]\n    async fn handle_udp(",
)

rv_path = root / rv_rel
rv_text = rv_path.read_text(encoding="utf-8")
udp_pattern = re.compile(
    r'                Some\(rendezvous_message::Union::RegisterPk\(rk\)\) => \{\n'
    r'.*?'
    r'(?=                Some\(rendezvous_message::Union::PunchHoleRequest\(ph\)\) => \{)',
    re.S,
)
udp_replacement = '''                Some(rendezvous_message::Union::RegisterPk(rk)) => {
                    let (result, id, nonce, identity_signature) = self.register_pk(rk, addr).await;
                    let mut msg_out = RendezvousMessage::new();
                    msg_out.set_register_pk_response(RegisterPkResponse {
                        result: result.into(),
                        id,
                        sanadesk_nonce: nonce.into(),
                        sanadesk_identity_signature: identity_signature.into(),
                        ..Default::default()
                    });
                    socket.send(&msg_out, addr).await?
                }
'''
rv_text, udp_count = udp_pattern.subn(udp_replacement, rv_text, count=1)
if udp_count != 1:
    raise SystemExit(f"ERROR: expected one UDP RegisterPk handler, replaced {udp_count}")
rv_path.write_text(rv_text, encoding="utf-8", newline="")
print("PATCHED: src/rendezvous_server.rs (authenticated UDP registration)")

patch_once(
    rv_rel,
    '''                Some(rendezvous_message::Union::RegisterPk(_)) => {
                    let res = register_pk_response::Result::NOT_SUPPORT;
                    let mut msg_out = RendezvousMessage::new();
                    msg_out.set_register_pk_response(RegisterPkResponse {
                        result: res.into(),
                        ..Default::default()
                    });
                    Self::send_to_sink(sink, msg_out).await;
                }''',
    '''                Some(rendezvous_message::Union::RegisterPk(rk)) => {
                    let (result, id, nonce, identity_signature) = self.register_pk(rk, addr).await;
                    let mut msg_out = RendezvousMessage::new();
                    msg_out.set_register_pk_response(RegisterPkResponse {
                        result: result.into(),
                        id,
                        sanadesk_nonce: nonce.into(),
                        sanadesk_identity_signature: identity_signature.into(),
                        ..Default::default()
                    });
                    Self::send_to_sink(sink, msg_out).await;
                    return true;
                }''',
)
patch_once(
    rv_rel,
    '''    ) -> bool {
        if let Ok(msg_in) = RendezvousMessage::parse_from_bytes(bytes) {''',
    '''    ) -> bool {
        // Empty WebSocket binary frames are the client's TCP-mode heartbeat.
        if bytes.is_empty() {
            return true;
        }
        if let Ok(msg_in) = RendezvousMessage::parse_from_bytes(bytes) {''',
)

proto = (root / proto_rel).read_text(encoding="utf-8")
rv = (root / rv_rel).read_text(encoding="utf-8")
checks = (
    (proto, "bytes sanadesk_nonce = 6;", "client registration nonce field missing"),
    (proto, "bytes sanadesk_identity_proof = 7;", "client key-ownership proof field missing"),
    (proto, "uint64 sanadesk_issued_at = 8;", "signed registration timestamp field missing"),
    (proto, "bytes sanadesk_identity_signature = 6;", "server assignment signature field missing"),
    (rv, "fn sanadesk_id_from_public_key", "deterministic server ID generator missing"),
    (rv, "SanaDesk-Register-Request-v1", "client proof domain separator missing"),
    (rv, "SANADESK_REGISTRATION_NONCES", "server replay cache missing"),
    (rv, "self.check_ip_blocker(&ip, &id).await", "rate limiting must run before peer mutation"),

    (rv, "clock_skew > 600", "server replay timestamp window missing"),
    (rv, "clock_skew > 600 {\n            // A clock problem is not an identity mismatch", "clock skew must not clear an already assigned client ID"),
    (rv, "SanaDesk-Register-Response-v1", "server response signature domain separator missing"),
    (rv, "sign::verify(&rk.sanadesk_identity_proof, &public_key)", "server does not verify the complete signed client proof-of-possession message"),
    (rv, "sign::sign(&response_payload, server_secret_key)", "assignment is not signed with the persistent root private key"),
    (rv, "state.pk != rk.pk", "deterministic ID collision protection missing"),
    (rv, "self.check_ip_blocker(&ip, &id).await", "rate limiting must run before peer mutation"),
    (rv, "sanadesk_identity_signature: identity_signature.into()", "UDP/TCP response omits server assignment signature"),
    ((root / common_rel).read_text(encoding="utf-8"), "pub fn load_sanadesk_root_key_pair()", "root-key loader is missing"),
    ((root / common_rel).read_text(encoding="utf-8"), "pub fn validate_sanadesk_root_key_pair()", "GUI root-key preflight helper is missing"),
    (rv, "load_sanadesk_root_key_pair()", "ID service startup does not use the shared root-key validator"),
    ((root / common_rel).read_text(encoding="utf-8"), "pub fn validate_sanadesk_root_key_pair()", "shared root-key preflight helper is missing"),
    ((root / common_rel).read_text(encoding="utf-8"), "sodiumoxide::init()", "libsodium is not initialized before deriving the root public key"),
    ((root / common_rel).read_text(encoding="utf-8"), "set_sanadesk_private_key_acl()?;", "server root private key is not protected before use"),
    ((root / common_rel).read_text(encoding="utf-8"), "*S-1-5-18:F", "Windows SYSTEM ACL grant is missing"),
    ((root / common_rel).read_text(encoding="utf-8"), "*S-1-5-32-544:F", "Windows Administrators ACL grant is missing"),
    ((root / "src/main.rs").read_text(encoding="utf-8"), "--sanadesk-key-check=[VALUE]", "headless root-key preflight CLI option is missing"),
    ((root / "src/main.rs").read_text(encoding="utf-8"), 'get_arg("sanadesk-key-check") == "verify"', "headless root-key preflight does not exit before starting listeners"),
    ((root / common_rel).read_text(encoding="utf-8"), "stored_public_key.trim() != derived_public_key", "server does not cross-check the public/private key pair"),
)
missing = [message for source, needle, message in checks if needle not in source]
if missing:
    raise SystemExit("ERROR: SanaDesk stable-root identity validation failed: " + "; ".join(missing))

db = (root / "src/database.rs").read_text(encoding="utf-8")
if any(token in db for token in ("sanadesk_device_ids", "get_or_assign_id", "remember_device_id")):
    raise SystemExit("ERROR: an ID mapping table/allocation remains in database.rs")
if any(token in rv for token in ("active_key", "SanaDeskActiveKey", "sanadesk_epoch")):
    raise SystemExit("ERROR: operational key rotation remains in the ID server")
if "fn get_server_sk(" in rv or "crate::common::gen_sk(" in rv:
    raise SystemExit("ERROR: upstream automatic root-key generation path remains reachable")
relay = (root / "src/relay_server.rs").read_text(encoding="utf-8")
if "crate::common::gen_sk(" in relay or "crate::common::load_sanadesk_root_key_pair()" not in relay:
    raise SystemExit("ERROR: Relay still generates its own server key instead of using the persistent SanaDesk root key")
if "Signature::from_slice(&rk.sanadesk_identity_proof)" in rv:
    raise SystemExit("ERROR: RegisterPk proof is being parsed as a detached signature instead of a signed message")

print("SUCCESS: SanaDesk stable-root ID protocol patched.")
print(" - Only id_ed25519 and id_ed25519.pub define the persistent server identity.")
print(" - Server startup fails closed if either file is missing or the pair is not pinned.")
print(" - Device IDs are computed by the server from the persistent client public key.")
print(" - RegisterPk proves client-key ownership; the exact assignment is signed by id_ed25519.")
print(" - UDP and TCP/WebSocket use the same registration handler.")
