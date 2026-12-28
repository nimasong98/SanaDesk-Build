#!/usr/bin/env python3
"""Add persistent server-issued device IDs to the pinned SanaDesk rendezvous server."""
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
        raise SystemExit(f"ERROR: expected exactly one match in {rel}, found {count}: {old[:140]!r}")
    path.write_text(data.replace(old, new, 1), encoding="utf-8", newline="")
    print(f"PATCHED: {rel}")

proto_rel = "libs/hbb_common/protos/rendezvous.proto"
patch_once(
    proto_rel,
    "  int32 keep_alive = 2;\n}",
    "  int32 keep_alive = 2;\n  // Set by SanaDesk when the rendezvous server assigns a device ID.\n  string id = 3;\n}",
)

db_rel = "src/database.rs"
patch_once(
    db_rel,
    "use hbb_common::{log, ResultType};",
    "use hbb_common::{anyhow, log, ResultType};",
)
patch_once(
    db_rel,
    '            "create index if not exists index_peer_status on peer (status)",\n        ] {',
    '''            "create index if not exists index_peer_status on peer (status)",
            "create table if not exists sanadesk_device_ids (
                uuid blob not null,
                pk blob not null,
                id varchar(100) not null unique,
                created_at datetime not null default(current_timestamp),
                primary key (uuid, pk)
            ) without rowid",
        ] {''',
)
patch_once(
    db_rel,
    '''        }
        Ok(())
    }

    pub async fn get_peer(&self, id: &str) -> ResultType<Option<Peer>> {''',
    '''        }
        // Migrate IDs already present in the existing peer database before any
        // new client asks for an ID. INSERT OR IGNORE preserves the first stable
        // UUID/public-key mapping and leaves all existing peer rows untouched.
        sqlx::query(
            "insert or ignore into sanadesk_device_ids(uuid, pk, id)
             select uuid, pk, id from peer
             where length(uuid) > 0 and length(pk) > 0 and length(id) >= 6
             order by created_at asc",
        )
        .execute(connection.deref_mut())
        .await?;
        Ok(())
    }

    pub async fn get_peer(&self, id: &str) -> ResultType<Option<Peer>> {''',
)
patch_once(
    db_rel,
    '''
}

#[cfg(test)]
mod tests {''',
    '''
    /// Returns the stable ID already assigned to this device, or atomically
    /// allocates a new ten-digit ID. The composite UUID/public-key key prevents
    /// MAC changes from changing a device's identity; unique constraints handle
    /// concurrent first registrations and the extremely unlikely numeric collision.
    pub async fn get_or_assign_id(&self, uuid: &[u8], pk: &[u8]) -> ResultType<String> {
        if uuid.is_empty() || pk.is_empty() {
            return Err(anyhow::anyhow!("device UUID and public key are required for ID assignment"));
        }
        let mut connection = self.pool.get().await?;

        // Reuse a previous assignment unless its peer row now belongs to a
        // different cryptographic identity (e.g. a stale cloned-image mapping).
        if let Some(row) = sqlx::query(
            "select id from sanadesk_device_ids where uuid = ? and pk = ?",
        )
        .bind(uuid)
        .bind(pk)
        .fetch_optional(connection.deref_mut())
        .await?
        {
            let existing_id = row.try_get::<String, _>("id")?;
            let peer = sqlx::query("select uuid, pk from peer where id = ?")
                .bind(&existing_id)
                .fetch_optional(connection.deref_mut())
                .await?;
            let occupied_by_other_device = if let Some(peer) = peer {
                let owner_uuid = peer.try_get::<Vec<u8>, _>("uuid")?;
                let owner_pk = peer.try_get::<Vec<u8>, _>("pk")?;
                owner_uuid.as_slice() != uuid || owner_pk.as_slice() != pk
            } else {
                false
            };
            if !occupied_by_other_device {
                return Ok(existing_id);
            }
            log::warn!(
                "Stored SanaDesk ID {} is occupied by a different device; allocating a replacement",
                existing_id
            );
            sqlx::query(
                "delete from sanadesk_device_ids where uuid = ? and pk = ?",
            )
            .bind(uuid)
            .bind(pk)
            .execute(connection.deref_mut())
            .await?;
        }

        // Recover legacy peer rows not yet represented in the mapping table.
        if let Some(row) = sqlx::query(
            "select id from peer where uuid = ? and pk = ? order by created_at asc limit 1",
        )
        .bind(uuid)
        .bind(pk)
        .fetch_optional(connection.deref_mut())
        .await?
        {
            let legacy_id = row.try_get::<String, _>("id")?;
            let inserted = sqlx::query(
                "insert or ignore into sanadesk_device_ids(uuid, pk, id) values(?, ?, ?)",
            )
            .bind(uuid)
            .bind(pk)
            .bind(&legacy_id)
            .execute(connection.deref_mut())
            .await?;
            if inserted.rows_affected() == 1 {
                return Ok(legacy_id);
            }
            if let Some(row) = sqlx::query(
                "select id from sanadesk_device_ids where uuid = ? and pk = ?",
            )
            .bind(uuid)
            .bind(pk)
            .fetch_optional(connection.deref_mut())
            .await?
            {
                return Ok(row.try_get::<String, _>("id")?);
            }
        }

        // The unique ID index, the composite device key, and the peer-table
        // occupancy check cover parallel requests and legacy/manual peer rows.
        for _ in 0..128 {
            let number = (uuid::Uuid::new_v4().as_u128() % 1_000_000_000) + 1_000_000_000;
            let candidate = number.to_string();
            let occupied = sqlx::query("select 1 as found from peer where id = ?")
                .bind(&candidate)
                .fetch_optional(connection.deref_mut())
                .await?;
            if occupied.is_some() {
                continue;
            }

            let inserted = sqlx::query(
                "insert or ignore into sanadesk_device_ids(uuid, pk, id) values(?, ?, ?)",
            )
            .bind(uuid)
            .bind(pk)
            .bind(&candidate)
            .execute(connection.deref_mut())
            .await?;

            if inserted.rows_affected() == 1 {
                return Ok(candidate);
            }

            // Another request for the same device may have won the race.
            if let Some(row) = sqlx::query(
                "select id from sanadesk_device_ids where uuid = ? and pk = ?",
            )
            .bind(uuid)
            .bind(pk)
            .fetch_optional(connection.deref_mut())
            .await?
            {
                return Ok(row.try_get::<String, _>("id")?);
            }
        }
        Err(anyhow::anyhow!("could not allocate a unique SanaDesk device ID after 128 attempts"))
    }

    /// Records an ID only when it is not already owned by another device
    /// and does not contradict the immutable UUID/public-key assignment.
    pub async fn remember_device_id(&self, uuid: &[u8], pk: &[u8], id: &str) -> ResultType<()> {
        if uuid.is_empty() || pk.is_empty() || id.is_empty() {
            return Err(anyhow::anyhow!("device UUID, public key and assigned ID are required"));
        }
        let mut connection = self.pool.get().await?;

        if let Some(row) = sqlx::query(
            "select id from sanadesk_device_ids where uuid = ? and pk = ?",
        )
        .bind(uuid)
        .bind(pk)
        .fetch_optional(connection.deref_mut())
        .await?
        {
            let existing = row.try_get::<String, _>("id")?;
            if existing != id {
                return Err(anyhow::anyhow!(
                    "SanaDesk device identity already owns ID {}, refusing conflicting ID {}",
                    existing,
                    id
                ));
            }
            return Ok(());
        }

        if let Some(row) = sqlx::query(
            "select uuid, pk from sanadesk_device_ids where id = ?",
        )
        .bind(id)
        .fetch_optional(connection.deref_mut())
        .await?
        {
            let owner_uuid = row.try_get::<Vec<u8>, _>("uuid")?;
            let owner_pk = row.try_get::<Vec<u8>, _>("pk")?;
            if owner_uuid.as_slice() != uuid || owner_pk.as_slice() != pk {
                return Err(anyhow::anyhow!(
                    "SanaDesk ID {} is already mapped to a different device identity",
                    id
                ));
            }
        }

        if let Some(row) = sqlx::query("select uuid, pk from peer where id = ?")
            .bind(id)
            .fetch_optional(connection.deref_mut())
            .await?
        {
            let owner_uuid = row.try_get::<Vec<u8>, _>("uuid")?;
            let owner_pk = row.try_get::<Vec<u8>, _>("pk")?;
            if owner_uuid.as_slice() != uuid || owner_pk.as_slice() != pk {
                return Err(anyhow::anyhow!(
                    "SanaDesk ID {} is already used by a different peer row",
                    id
                ));
            }
        }

        sqlx::query(
            "insert into sanadesk_device_ids(uuid, pk, id) values(?, ?, ?)",
        )
        .bind(uuid)
        .bind(pk)
        .bind(id)
        .execute(connection.deref_mut())
        .await?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {''',
)
# Extend the existing database test with stable/repeatable allocation and uniqueness checks.
patch_once(
    db_rel,
    '''        let db = super::Database::new("test.sqlite3").await.unwrap();
        let mut jobs = vec![];''',
    '''        let db = super::Database::new("test.sqlite3").await.unwrap();
        let id_a = db.get_or_assign_id(b"sanadesk-test-device-a", b"sanadesk-test-pk-a").await.unwrap();
        let id_a_retry = db.get_or_assign_id(b"sanadesk-test-device-a", b"sanadesk-test-pk-a").await.unwrap();
        let id_b = db.get_or_assign_id(b"sanadesk-test-device-b", b"sanadesk-test-pk-b").await.unwrap();
        assert_eq!(id_a, id_a_retry, "a device must keep the same assigned ID");
        assert_ne!(id_a, id_b, "different device identities must not share an ID");
        assert_eq!(id_a.len(), 10, "new server-assigned IDs must be ten digits");
        assert!(id_a.bytes().all(|c| c.is_ascii_digit()));
        assert!(
            db.remember_device_id(b"sanadesk-test-device-b", b"sanadesk-test-pk-b", &id_a)
                .await
                .is_err(),
            "a different device must not be able to claim an existing ID"
        );
        let mut jobs = vec![];''',
)

rv_rel = "src/rendezvous_server.rs"
registration_helper = r'''    /// Authenticates a device and returns the stable ID assigned to its
    /// machine-UUID/public-key identity. Shared by UDP and TCP/WebSocket paths.
    async fn register_pk(
        &mut self,
        rk: RegisterPk,
        addr: SocketAddr,
    ) -> (register_pk_response::Result, String) {
        if rk.uuid.is_empty() || rk.pk.is_empty() {
            return (register_pk_response::Result::SERVER_ERROR, String::new());
        }

        // The server database is authoritative. Existing IDs are recovered from
        // the UUID/public-key mapping; client-supplied values never override it.
        let id = match self.pm.db.get_or_assign_id(&rk.uuid, &rk.pk).await {
            Ok(id) => id,
            Err(err) => {
                log::error!("Failed to assign SanaDesk device ID: {}", err);
                return (register_pk_response::Result::SERVER_ERROR, String::new());
            }
        };
        if !rk.id.is_empty() && rk.id != id {
            log::warn!(
                "Ignoring client-supplied ID {} for device identity; server assignment is {}",
                rk.id,
                id
            );
        }

        let ip = addr.ip().to_string();
        if id.len() < 6 || id.len() > MAX_PEER_ID_LEN {
            return (register_pk_response::Result::UUID_MISMATCH, id);
        }
        if !self.check_ip_blocker(&ip, &id).await {
            return (register_pk_response::Result::TOO_FREQUENT, id);
        }

        let peer = self.pm.get_or(&id).await;
        let (changed, ip_changed) = {
            let peer_state = peer.read().await;
            if peer_state.uuid.is_empty() {
                (true, false)
            } else if peer_state.uuid == rk.uuid {
                if peer_state.info.ip != ip && peer_state.pk != rk.pk {
                    log::warn!(
                        "Peer {} ip/pk mismatch: {}/{:?} vs {}/{:?}",
                        id,
                        ip,
                        rk.pk,
                        peer_state.info.ip,
                        peer_state.pk,
                    );
                    return (register_pk_response::Result::UUID_MISMATCH, id);
                }
                let ip_changed = peer_state.info.ip != ip;
                (
                    peer_state.socket_addr.port() == 0
                        || peer_state.uuid != rk.uuid
                        || peer_state.pk != rk.pk
                        || ip_changed,
                    ip_changed,
                )
            } else {
                log::warn!(
                    "Peer {} uuid mismatch: {:?} vs {:?}",
                    id,
                    rk.uuid,
                    peer_state.uuid
                );
                return (register_pk_response::Result::UUID_MISMATCH, id);
            }
        };

        let mut req_pk = peer.read().await.reg_pk;
        if req_pk.1.elapsed().as_secs() > 6 {
            req_pk.0 = 0;
        } else if req_pk.0 > 2 {
            return (register_pk_response::Result::TOO_FREQUENT, id);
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
            let result = self
                .pm
                .update_pk(
                    id.clone(),
                    peer,
                    addr,
                    rk.uuid.clone(),
                    rk.pk.clone(),
                    ip.clone(),
                )
                .await;
            if result != register_pk_response::Result::OK {
                return (result, id);
            }
        }

        if let Err(err) = self.pm.db.remember_device_id(&rk.uuid, &rk.pk, &id).await {
            log::error!("Failed to persist SanaDesk device ID mapping for {}: {}", id, err);
            return (register_pk_response::Result::SERVER_ERROR, id);
        }
        (register_pk_response::Result::OK, id)
    }

'''
patch_once(
    rv_rel,
    '''    #[inline]
    async fn handle_udp(''',
    registration_helper + '''    #[inline]
    async fn handle_udp(''',
)

# UDP registration now obtains/recovers the ID first, then stores it in the
# standard peer map and returns it in the extended RegisterPkResponse.
rv_path = root / rv_rel
rv_text = rv_path.read_text(encoding="utf-8")
udp_pattern = re.compile(
    r'                Some\(rendezvous_message::Union::RegisterPk\(rk\)\) => \{\n'
    r'.*?'
    r'(?=                Some\(rendezvous_message::Union::PunchHoleRequest\(ph\)\) => \{)',
    re.S,
)
udp_replacement = '''                Some(rendezvous_message::Union::RegisterPk(rk)) => {
                    let (result, id) = self.register_pk(rk, addr).await;
                    let mut msg_out = RendezvousMessage::new();
                    msg_out.set_register_pk_response(RegisterPkResponse {
                        result: result.into(),
                        id,
                        ..Default::default()
                    });
                    socket.send(&msg_out, addr).await?
                }
'''
rv_text, udp_count = udp_pattern.subn(udp_replacement, rv_text, count=1)
if udp_count != 1:
    raise SystemExit(f"ERROR: expected one UDP RegisterPk handler to replace, found {udp_count}")
rv_path.write_text(rv_text, encoding="utf-8", newline="")
print("PATCHED: src/rendezvous_server.rs (UDP RegisterPk)")

# TCP and WebSocket registration must use the exact same allocator; keep the
# connection alive after a successful registration for the normal heartbeat loop.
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
                    let (result, id) = self.register_pk(rk, addr).await;
                    let mut msg_out = RendezvousMessage::new();
                    msg_out.set_register_pk_response(RegisterPkResponse {
                        result: result.into(),
                        id,
                        ..Default::default()
                    });
                    Self::send_to_sink(sink, msg_out).await;
                    // Keep the rendezvous transport open after all registration
                    // responses; clients may retry or continue with heartbeat frames.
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

# Final static checks reject a half-applied patch before cargo build starts.
db = (root / db_rel).read_text(encoding="utf-8")
rv = (root / rv_rel).read_text(encoding="utf-8")
proto = (root / proto_rel).read_text(encoding="utf-8")
checks = (
    (proto, "string id = 3;", "RegisterPkResponse.id is absent from server protocol"),
    (db, "create table if not exists sanadesk_device_ids", "persistent ID mapping table is absent"),
    (db, "order by created_at asc", "legacy ID migration is absent"),
    (db, "pub async fn get_or_assign_id", "atomic ID allocator is absent"),
    (db, "pub async fn remember_device_id", "legacy client ID mapping persistence is absent"),
    (db, "assert_eq!(id_a, id_a_retry", "ID persistence test is absent"),
    (rv, "async fn register_pk(", "shared server registration handler is absent"),
    (rv, "self.pm.db.get_or_assign_id(&rk.uuid, &rk.pk)", "server-issued ID lookup/allocation is not wired"),
    (rv, "rk.id != id", "client-supplied IDs can override the server-assigned identity"),
    (db, "already owns ID", "conflicting device-to-ID mappings are not rejected"),
    (db, "already mapped to a different device identity", "duplicate ID ownership is not rejected"),
    (rv, "Some(rendezvous_message::Union::RegisterPk(rk)) =>", "TCP RegisterPk support is absent"),
    (rv, "id,\n                        ..Default::default()", "server response does not return the assigned ID"),
    (rv, "if bytes.is_empty() {\n            return true;", "TCP/WebSocket heartbeat handling is absent"),
)
missing = [message for source, needle, message in checks if needle not in source]
if missing:
    raise SystemExit("ERROR: server-assigned ID patch validation failed: " + "; ".join(missing))

print("SUCCESS: SanaDesk server-assigned ID allocator patch validated.")
print(" - Existing peer IDs are migrated without changing the existing peer table.")
print(" - New IDs are unique, persistent, numeric, and keyed by machine UUID + public key.")
print(" - UDP, TCP, and WebSocket registration return the same assigned ID.")
