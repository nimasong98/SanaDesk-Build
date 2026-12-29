#!/usr/bin/env python3
"""Assign stable SanaDesk IDs from authenticated device keys; no ID mapping DB."""
from __future__ import annotations

import re
import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit("Usage: python apply_sanadesk_server_id_allocator.py <server-source-directory>")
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
  // id is retained for wire compatibility and is ignored by SanaDesk servers.
  string id = 1;
  bytes uuid = 2;
  bytes pk = 3;
  string old_id = 4;
  bool no_register_device = 5;
  bytes sanadesk_nonce = 6;
  bytes sanadesk_identity_proof = 7;
}""",
)
patch_once(
    proto_rel,
    """  int32 keep_alive = 2;
  string id = 3;
}""",
    """  int32 keep_alive = 2;
  // Server-computed deterministic ID. The client must not generate or choose this value.
  string id = 3;
  bytes sanadesk_nonce = 5;
  bytes sanadesk_identity_signature = 6;
}""",
)

rv_rel = "src/rendezvous_server.rs"
registration_helper = r'''    fn sanadesk_registration_request_payload(uuid: &[u8], pk: &[u8], nonce: &[u8]) -> Vec<u8> {
        let mut payload = b"SanaDesk-Register-Request-v1\0".to_vec();
        for part in [uuid, pk, nonce] {
            payload.extend_from_slice(&(part.len() as u32).to_le_bytes());
            payload.extend_from_slice(part);
        }
        payload
    }

    fn sanadesk_registration_response_payload(
        id: &str,
        uuid: &[u8],
        pk: &[u8],
        nonce: &[u8],
        epoch: u64,
    ) -> Vec<u8> {
        let mut payload = b"SanaDesk-Register-Response-v1\0".to_vec();
        for part in [id.as_bytes(), uuid, pk, nonce] {
            payload.extend_from_slice(&(part.len() as u32).to_le_bytes());
            payload.extend_from_slice(part);
        }
        payload.extend_from_slice(&epoch.to_le_bytes());
        payload
    }

    /// The ID is derived only by the server from the persistent device public key.
    /// 75 bits are retained in a 16-character ID accepted by RustDesk's validator.
    fn sanadesk_id_from_public_key(pk: &[u8]) -> String {
        use hbb_common::sha2::{Digest, Sha256};
        const ALPHABET: &[u8; 32] = b"ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
        let digest = Sha256::digest(pk);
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

    /// Verifies client ownership of PK, computes the ID, updates the peer record,
    /// and signs the exact assignment response. UUID is metadata; PK is identity.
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
        {
            return (register_pk_response::Result::SERVER_ERROR, String::new(), Vec::new(), Vec::new());
        }
        let Some(public_key) = sign::PublicKey::from_slice(&rk.pk) else {
            return (register_pk_response::Result::SERVER_ERROR, String::new(), Vec::new(), Vec::new());
        };
        let Some(identity_proof) = sign::Signature::from_slice(&rk.sanadesk_identity_proof) else {
            return (register_pk_response::Result::SERVER_ERROR, String::new(), Vec::new(), Vec::new());
        };
        let expected_proof = Self::sanadesk_registration_request_payload(
            &rk.uuid,
            &rk.pk,
            &rk.sanadesk_nonce,
        );
        match sign::verify(&identity_proof, &public_key) {
            Ok(verified) if verified == expected_proof => {}
            _ => {
                log::warn!("Rejected SanaDesk RegisterPk without proof of device-key ownership from {}", addr);
                return (register_pk_response::Result::UUID_MISMATCH, String::new(), Vec::new(), Vec::new());
            }
        }

        let id = Self::sanadesk_id_from_public_key(&rk.pk);
        if !hbb_common::is_valid_custom_id(&id) || id.len() != 16 {
            log::error!("Internal SanaDesk deterministic ID is invalid");
            return (register_pk_response::Result::SERVER_ERROR, String::new(), Vec::new(), Vec::new());
        }

        let ip = addr.ip().to_string();
        // Apply abuse/rate controls before creating or modifying any peer record.
        if !self.check_ip_blocker(&ip, &id).await {
            return (register_pk_response::Result::TOO_FREQUENT, id, rk.sanadesk_nonce.to_vec(), Vec::new());
        }

        let peer = self.pm.get_or(&id).await;
        let (changed, ip_changed) = {
            let state = peer.read().await;
            if !state.pk.is_empty() && state.pk != rk.pk {
                log::error!("SanaDesk deterministic-ID collision detected for {}", id);
                return (register_pk_response::Result::SERVER_ERROR, id, rk.sanadesk_nonce.to_vec(), Vec::new());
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
            return (register_pk_response::Result::TOO_FREQUENT, id, rk.sanadesk_nonce.to_vec(), Vec::new());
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
                return (result, id, rk.sanadesk_nonce.to_vec(), Vec::new());
            }
        }

        let active = self.inner.active_key.read().await;
        let response_payload = Self::sanadesk_registration_response_payload(
            &id,
            &rk.uuid,
            &rk.pk,
            &rk.sanadesk_nonce,
            active.epoch,
        );
        let signature = sign::sign(&response_payload, &active.secret_key);
        (
            register_pk_response::Result::OK,
            id,
            rk.sanadesk_nonce.to_vec(),
            signature.to_vec(),
        )
    }

'''
patch_once(
    rv_rel,
    """    #[inline]
    async fn handle_udp(""",
    registration_helper + """    #[inline]
    async fn handle_udp(""",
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
    (proto, "bytes sanadesk_identity_signature = 6;", "server assignment signature field missing"),
    (rv, "fn sanadesk_id_from_public_key", "deterministic server ID generator missing"),
    (rv, "SanaDesk-Register-Request-v1", "client proof domain separator missing"),
    (rv, "SanaDesk-Register-Response-v1", "server response signature domain separator missing"),
    (rv, "sign::verify(&identity_proof, &public_key)", "server does not verify client PK ownership"),
    (rv, "self.inner.active_key.read().await", "server response is not signed by its certified operational key"),
    (rv, "state.pk != rk.pk", "deterministic ID collision protection missing"),
    (rv, "self.check_ip_blocker(&ip, &id).await", "rate limiting must run before peer mutation"),
    (rv, "sanadesk_identity_signature: identity_signature.into()", "UDP/TCP response omits server assignment signature"),
    (rv, "return true;", "TCP/WebSocket registration must keep the connection alive"),
)
missing = [message for source, needle, message in checks if needle not in source]
if missing:
    raise SystemExit("ERROR: SanaDesk identity protocol validation failed: " + "; ".join(missing))

db = (root / "src/database.rs").read_text(encoding="utf-8")
if "sanadesk_device_ids" in db or "get_or_assign_id" in db or "remember_device_id" in db:
    raise SystemExit("ERROR: legacy server-side ID mapping table/allocation remains in database.rs")
print("SUCCESS: deterministic server-issued identity protocol patched.")
print(" - IDs are computed only by the server from the stable device public key.")
print(" - No ID mapping table or previous server database is required.")
print(" - RegisterPk proves client-key ownership and the server signs the exact ID response.")
print(" - UDP and TCP/WebSocket use the same registration handler.")
