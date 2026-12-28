#!/usr/bin/env python3
"""Patch the pinned Windows server source to SanaDesk's server identity and ports."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit("Usage: python apply_sanadesk_server_defaults.py <server-source-directory>")
root = Path(sys.argv[1]).resolve()
host = os.environ.get("SANADESK_SERVER_IP", "37.255.254.139").strip()
if not host or len(host) > 253 or not re.fullmatch(r"[A-Za-z0-9.-]+", host):
    raise SystemExit(f"Invalid SANADESK_SERVER_IP: {host!r}")
endpoint = f"{host}:9950"
primary_endpoint = "9950.sanacosoft.ir:9950"
public_key = "szSFCIbNPOTva22j1162DKbvJjk1kRiWMq4U3jBhKNU="
config_path = root / "libs/hbb_common/src/config.rs"
if not config_path.is_file():
    raise SystemExit(f"Missing pinned server common configuration: {config_path}")
data = config_path.read_text(encoding="utf-8")

changes = (
    (
        'pub const RENDEZVOUS_SERVERS: &[&str] = &["rs-ny.rustdesk.com"];',
        f'pub const RENDEZVOUS_SERVERS: &[&str] = &["{primary_endpoint}", "{endpoint}"];',
    ),
    (
        'pub const RS_PUB_KEY: &str = "OeVuKk5nlHiXp+APNn0Y3pC1Iwpwn44JGqrQCsWqmBw=";',
        f'pub const RS_PUB_KEY: &str = "{public_key}";',
    ),
    ("pub const RENDEZVOUS_PORT: i32 = 21116;", "pub const RENDEZVOUS_PORT: i32 = 9950;"),
    ("pub const RELAY_PORT: i32 = 21117;", "pub const RELAY_PORT: i32 = 9951;"),
    ("pub const WS_RENDEZVOUS_PORT: i32 = 21118;", "pub const WS_RENDEZVOUS_PORT: i32 = 9952;"),
    ("pub const WS_RELAY_PORT: i32 = 21119;", "pub const WS_RELAY_PORT: i32 = 9953;"),
    (
        'pub static ref APP_NAME: RwLock<String> = RwLock::new("RustDesk".to_owned());',
        'pub static ref APP_NAME: RwLock<String> = RwLock::new("SanaDesk".to_owned());',
    ),
)
for old, new in changes:
    count = data.count(old)
    if count != 1:
        raise SystemExit(f"Expected one matching server setting, found {count}: {old}")
    data = data.replace(old, new, 1)
config_path.write_text(data, encoding="utf-8", newline="")

for required in (
    f'"{primary_endpoint}"',
    f'"{endpoint}"',
    f'"{public_key}"',
    "RENDEZVOUS_PORT: i32 = 9950",
    "RELAY_PORT: i32 = 9951",
    "WS_RENDEZVOUS_PORT: i32 = 9952",
    "WS_RELAY_PORT: i32 = 9953",
    'RwLock::new("SanaDesk".to_owned())',
):
    if required not in data:
        raise SystemExit(f"Post-patch verification failed: {required}")


# SQLx 0.6's procedural macro DLL fails to initialize in the Windows MSVC
# runner (LoadLibraryExW error 1114). The server uses four straightforward SQL
# operations only, so avoid compile-time query macros and use SQLx runtime APIs.
manifest = root / "Cargo.toml"
manifest_text = manifest.read_text(encoding="utf-8")
old_sqlx = 'sqlx = { version = "0.6", features = [ "runtime-tokio-rustls", "sqlite", "macros", "chrono", "json" ] }'
new_sqlx = 'sqlx = { version = "0.6", default-features = false, features = [ "runtime-tokio-rustls", "sqlite", "chrono", "json" ] }'
if manifest_text.count(old_sqlx) != 1:
    raise SystemExit("Expected the pinned SQLx dependency with macros feature in server Cargo.toml")
manifest.write_text(manifest_text.replace(old_sqlx, new_sqlx, 1), encoding="utf-8", newline="")

database_source = r'''use async_trait::async_trait;
use hbb_common::{log, ResultType};
use sqlx::{
    sqlite::{SqliteConnectOptions, SqliteRow},
    ConnectOptions, Connection, Error as SqlxError, FromRow, Row, SqliteConnection,
};
use std::{ops::DerefMut, str::FromStr};

type Pool = deadpool::managed::Pool<DbPool>;

pub struct DbPool {
    url: String,
}

#[async_trait]
impl deadpool::managed::Manager for DbPool {
    type Type = SqliteConnection;
    type Error = SqlxError;
    async fn create(&self) -> Result<SqliteConnection, SqlxError> {
        let mut opt = SqliteConnectOptions::from_str(&self.url).unwrap();
        opt.log_statements(log::LevelFilter::Debug);
        SqliteConnection::connect_with(&opt).await
    }
    async fn recycle(
        &self,
        obj: &mut SqliteConnection,
    ) -> deadpool::managed::RecycleResult<SqlxError> {
        Ok(obj.ping().await?)
    }
}

#[derive(Clone)]
pub struct Database {
    pool: Pool,
}

#[derive(Default)]
pub struct Peer {
    pub guid: Vec<u8>,
    pub id: String,
    pub uuid: Vec<u8>,
    pub pk: Vec<u8>,
    pub user: Option<Vec<u8>>,
    pub info: String,
    pub status: Option<i64>,
}

impl<'r> FromRow<'r, SqliteRow> for Peer {
    fn from_row(row: &'r SqliteRow) -> Result<Self, SqlxError> {
        Ok(Self {
            guid: row.try_get("guid")?,
            id: row.try_get("id")?,
            uuid: row.try_get("uuid")?,
            pk: row.try_get("pk")?,
            user: row.try_get("user")?,
            info: row.try_get("info")?,
            status: row.try_get("status")?,
        })
    }
}

impl Database {
    pub async fn new(url: &str) -> ResultType<Database> {
        if !std::path::Path::new(url).exists() {
            std::fs::File::create(url).ok();
        }
        let n: usize = crate::common::get_arg_or("MAX_DATABASE_CONNECTIONS", "1".to_owned())
            .parse()
            .unwrap_or(1);
        log::debug!("MAX_DATABASE_CONNECTIONS={}", n);
        let pool = Pool::new(
            DbPool {
                url: url.to_owned(),
            },
            n,
        );
        let _ = pool.get().await?;
        let db = Database { pool };
        db.create_tables().await?;
        Ok(db)
    }

    async fn create_tables(&self) -> ResultType<()> {
        let mut connection = self.pool.get().await?;
        for statement in [
            "create table if not exists peer (
                guid blob primary key not null,
                id varchar(100) not null,
                uuid blob not null,
                pk blob not null,
                created_at datetime not null default(current_timestamp),
                user blob,
                status tinyint,
                note varchar(300),
                info text not null
            ) without rowid",
            "create unique index if not exists index_peer_id on peer (id)",
            "create index if not exists index_peer_user on peer (user)",
            "create index if not exists index_peer_created_at on peer (created_at)",
            "create index if not exists index_peer_status on peer (status)",
        ] {
            sqlx::query(statement).execute(connection.deref_mut()).await?;
        }
        Ok(())
    }

    pub async fn get_peer(&self, id: &str) -> ResultType<Option<Peer>> {
        Ok(sqlx::query_as::<_, Peer>(
            "select guid, id, uuid, pk, user, status, info from peer where id = ?",
        )
        .bind(id)
        .fetch_optional(self.pool.get().await?.deref_mut())
        .await?)
    }

    pub async fn insert_peer(
        &self,
        id: &str,
        uuid: &[u8],
        pk: &[u8],
        info: &str,
    ) -> ResultType<Vec<u8>> {
        let guid = uuid::Uuid::new_v4().as_bytes().to_vec();
        sqlx::query("insert into peer(guid, id, uuid, pk, info) values(?, ?, ?, ?, ?)")
            .bind(guid.as_slice())
            .bind(id)
            .bind(uuid)
            .bind(pk)
            .bind(info)
            .execute(self.pool.get().await?.deref_mut())
            .await?;
        Ok(guid)
    }

    pub async fn update_pk(
        &self,
        guid: &Vec<u8>,
        id: &str,
        pk: &[u8],
        info: &str,
    ) -> ResultType<()> {
        sqlx::query("update peer set id=?, pk=?, info=? where guid=?")
            .bind(id)
            .bind(pk)
            .bind(info)
            .bind(guid.as_slice())
            .execute(self.pool.get().await?.deref_mut())
            .await?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use hbb_common::tokio;
    #[test]
    fn test_insert() {
        insert();
    }

    #[tokio::main(flavor = "multi_thread")]
    async fn insert() {
        let db = super::Database::new("test.sqlite3").await.unwrap();
        let mut jobs = vec![];
        for i in 0..10000 {
            let cloned = db.clone();
            let id = i.to_string();
            let a = tokio::spawn(async move {
                let empty_vec = Vec::new();
                cloned
                    .insert_peer(&id, &empty_vec, &empty_vec, "")
                    .await
                    .unwrap();
            });
            jobs.push(a);
        }
        for i in 0..10000 {
            let cloned = db.clone();
            let id = i.to_string();
            let a = tokio::spawn(async move {
                cloned.get_peer(&id).await.unwrap();
            });
            jobs.push(a);
        }
        hbb_common::futures::future::join_all(jobs).await;
    }
}
'''
database_path = root / "src/database.rs"
if not database_path.is_file():
    raise SystemExit(f"Missing server database module: {database_path}")
database_path.write_text(database_source, encoding="utf-8", newline="")
print("PATCHED: removed SQLx proc macros; server database uses runtime queries.")

print(f"SUCCESS: SanaDesk server endpoints verified; primary ID={primary_endpoint}, backup ID={endpoint}; relay port=9951.")
print("No private key was copied, regenerated, or embedded.")
