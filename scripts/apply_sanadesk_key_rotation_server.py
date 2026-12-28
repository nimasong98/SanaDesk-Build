#!/usr/bin/env python3
"""Add automatic root-certified operational signing-key rotation to SanaDesk ID server."""
from __future__ import annotations

import re
import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit("Usage: python apply_sanadesk_key_rotation_server.py <server-source-directory>")
root = Path(sys.argv[1]).resolve()

ROOT_PUBLIC_KEY = "szSFCIbNPOTva22j1162DKbvJjk1kRiWMq4U3jBhKNU="

def patch_once(rel: str, old: str, new: str) -> None:
    path = root / rel
    if not path.is_file():
        raise SystemExit(f"ERROR: required server source file not found: {rel}")
    data = path.read_text(encoding="utf-8")
    count = data.count(old)
    if count != 1:
        raise SystemExit(
            f"ERROR: expected exactly one key-rotation patch point in {rel}, found {count}: {old[:140]!r}"
        )
    path.write_text(data.replace(old, new, 1), encoding="utf-8", newline="")
    print(f"PATCHED: {rel}")

# The preceding server-assigned-ID patch already added RegisterPkResponse.id=3.
# Add the signed certificate plus dual-signature fields. Legacy fields are kept.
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
  // Root-signed message: domain || epoch || issued_at || expires_at || public_key.
  bytes signature = 4;
  uint64 expires_at = 5;
}

message PunchHoleResponse {""",
)
patch_once(
    proto_rel,
    """  bytes socket_addr_v6 = 11;
}

message ConfigUpdate {""",
    """  bytes socket_addr_v6 = 11;
  string webrtc_sdp_answer = 12;
  // New-client peer identity signature. The legacy pk field remains root-signed.
  bytes sanadesk_pk = 13;
  ServerKeyCertificate server_key_certificate = 14;
}

message ConfigUpdate {""",
)
patch_once(
    proto_rel,
    """  int32 upnp_port = 11;
}

message SoftwareUpdate {""",
    """  int32 upnp_port = 11;
  string webrtc_sdp_answer = 12;
  // New-client peer identity signature. The existing pk oneof remains unchanged.
  bytes sanadesk_pk = 13;
  ServerKeyCertificate server_key_certificate = 14;
}

message SoftwareUpdate {""",
)

common_rel = "src/common.rs"
patch_once(
    common_rel,
    "use sodiumoxide::crypto::sign;",
    "use sodiumoxide::crypto::sign;\nuse hbb_common::rendezvous_proto::ServerKeyCertificate;",
)
patch_once(
    common_rel,
    "const MAX_KEY_SYMLINKS: usize = 40;",
    f"""const MAX_KEY_SYMLINKS: usize = 40;

/// The client-pinned Ed25519 root key. Its private key remains id_ed25519 and
/// is never rotated by the automatic operational-key lifecycle.
pub const SANADESK_ROOT_PUBLIC_KEY: &str = "{ROOT_PUBLIC_KEY}";
pub const SANADESK_ACTIVE_ROTATION_SECS: u64 = 365 * 24 * 60 * 60;
pub const SANADESK_CERT_VALIDITY_SECS: u64 = 400 * 24 * 60 * 60;
const SANADESK_ACTIVE_KEY_PREFIX: &str = "id_ed25519.active.";
const SANADESK_ACTIVE_EPOCH_LEDGER: &str = "id_ed25519.active.epoch";

#[derive(Clone)]
pub struct SanaDeskActiveKey {{
    pub epoch: u64,
    pub issued_at: u64,
    pub expires_at: u64,
    pub public_key: Vec<u8>,
    pub secret_key: sign::SecretKey,
    pub certificate: ServerKeyCertificate,
}}

fn sanadesk_active_key_path(dir: &Path, epoch: u64) -> PathBuf {{
    dir.join(format!("{{SANADESK_ACTIVE_KEY_PREFIX}}{{epoch}}"))
}}

fn read_sanadesk_epoch_ledger(dir: &Path) -> ResultType<Option<u64>> {{
    let path = dir.join(SANADESK_ACTIVE_EPOCH_LEDGER);
    let contents = match fs::read_to_string(&path) {{
        Ok(contents) => contents,
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(err) => return Err(err).context("Failed to read SanaDesk active-key epoch ledger"),
    }};
    // An interrupted append may leave only its final line incomplete. Keep
    // every newline-terminated generation and truncate only that uncommitted tail.
    let complete_len = if contents.ends_with('\n') {
        contents.len()
    } else {
        contents.rfind('\n').map(|index| index + 1).unwrap_or(0)
    };
    if complete_len < contents.len() {
        let file = fs::OpenOptions::new().write(true).open(&path)?;
        file.set_len(complete_len as u64)?;
        file.sync_all()?;
    }
    let committed = &contents[..complete_len];
    let mut maximum = 0u64;
    for line in committed.lines() {
        let value = line
            .trim()
            .parse::<u64>()
            .context("Malformed SanaDesk active-key epoch ledger")?;
        hbb_common::anyhow::ensure!(value > 0, "Invalid zero generation in SanaDesk active-key epoch ledger");
        maximum = maximum.max(value);
    }
    // Some ledger file exists even if the very first append was torn. Returning
    // Some(0) preserves the fact that generations had been committed before;
    // missing key files must never be treated as a fresh server identity.
    Ok(Some(maximum))
}}

fn append_sanadesk_epoch_ledger(dir: &Path, epoch: u64) -> ResultType<()> {{
    use std::io::Write;
    let path = dir.join(SANADESK_ACTIVE_EPOCH_LEDGER);
    let mut file = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(&path)
        .with_context(|| format!("Failed to open {{}}", path.display()))?;
    writeln!(file, "{{epoch}}")?;
    file.sync_all()?;
    Ok(())
}}

fn scan_sanadesk_active_key_epochs(dir: &Path) -> ResultType<Vec<(u64, PathBuf)>> {{
    let mut found = Vec::new();
    for entry in fs::read_dir(dir)? {{
        let entry = entry?;
        let Some(name) = entry.file_name().to_str().map(str::to_owned) else {{
            continue;
        }};
        let Some(suffix) = name.strip_prefix(SANADESK_ACTIVE_KEY_PREFIX) else {{
            continue;
        }};
        if suffix.is_empty() || !suffix.bytes().all(|b| b.is_ascii_digit()) {{
            continue;
        }}
        let epoch = suffix
            .parse::<u64>()
            .context("Invalid SanaDesk active-key filename generation")?;
        hbb_common::anyhow::ensure!(epoch > 0, "Invalid zero generation in SanaDesk active-key filename");
        if entry.file_type()?.is_file() {{
            found.push((epoch, entry.path()));
        }}
    }}
    found.sort_by_key(|item| item.0);
    Ok(found)
}}

fn sign_sanadesk_key_certificate(
    root_sk: &sign::SecretKey,
    epoch: u64,
    issued_at: u64,
    expires_at: u64,
    public_key: &[u8],
) -> ServerKeyCertificate {{
    let mut payload = b"SanaDesk-ID-Key-Certificate-v1\\0".to_vec();
    payload.extend_from_slice(&epoch.to_le_bytes());
    payload.extend_from_slice(&issued_at.to_le_bytes());
    payload.extend_from_slice(&expires_at.to_le_bytes());
    payload.extend_from_slice(public_key);
    ServerKeyCertificate {{
        epoch,
        issued_at,
        expires_at,
        public_key: public_key.to_vec().into(),
        signature: sign::sign(&payload, root_sk).into(),
        ..Default::default()
    }}
}}

fn read_sanadesk_active_key(
    dir: &Path,
    epoch: u64,
    root_sk: &sign::SecretKey,
) -> ResultType<SanaDeskActiveKey> {{
    let path = sanadesk_active_key_path(dir, epoch);
    let contents = fs::read_to_string(&path)
        .with_context(|| format!("Failed to read SanaDesk active key {{}}", path.display()))?;
    let lines: Vec<&str> = contents.lines().collect();
    hbb_common::anyhow::ensure!(
        lines.len() == 4 && lines[0] == "SANADESK-ACTIVE-KEY-V1",
        "Malformed SanaDesk active-key file: {{}}",
        path.display()
    );
    let stored_epoch = lines[1]
        .parse::<u64>()
        .context("Malformed generation in SanaDesk active-key file")?;
    hbb_common::anyhow::ensure!(
        stored_epoch == epoch,
        "SanaDesk active-key file generation does not match its filename"
    );
    let issued_at = lines[2]
        .parse::<u64>()
        .context("Malformed creation timestamp in SanaDesk active-key file")?;
    let secret_line = lines[3];
    // Version 1 format is header, epoch, timestamp, secret on four lines.
    hbb_common::anyhow::ensure!(
        !secret_line.is_empty(),
        "Missing secret material in SanaDesk active-key file"
    );
    let secret_bytes = base64::decode(secret_line)
        .context("Malformed SanaDesk active-key base64 secret")?;
    let secret_key = sign::SecretKey::from_slice(&secret_bytes)
        .ok_or_else(|| hbb_common::anyhow::anyhow!("Malformed SanaDesk active Ed25519 private key"))?;
    let public_key = secret_key.public_key().0.to_vec();
    let public_path = PathBuf::from(format!("{}.pub", path.display()));
    let public_b64 = base64::encode(&public_key);
    write_public_key(
        &public_path.to_string_lossy(),
        &public_b64,
        true,
    )?;
    let expires_at = issued_at.saturating_add(SANADESK_CERT_VALIDITY_SECS);
    let certificate = sign_sanadesk_key_certificate(
        root_sk,
        epoch,
        issued_at,
        expires_at,
        &public_key,
    );
    Ok(SanaDeskActiveKey {{
        epoch,
        issued_at,
        expires_at,
        public_key,
        secret_key,
        certificate,
    }})
}}

fn create_sanadesk_active_key(
    dir: &Path,
    epoch: u64,
    issued_at: u64,
    root_sk: &sign::SecretKey,
) -> ResultType<SanaDeskActiveKey> {{
    let (public_key, secret_key) = sign::gen_keypair();
    let path = sanadesk_active_key_path(dir, epoch);
    let temporary_path = dir.join(format!(
        ".sanadesk-active-{}.tmp",
        uuid::Uuid::new_v4()
    ));
    let contents = format!(
        "SANADESK-ACTIVE-KEY-V1\\n{{epoch}}\\n{{issued_at}}\\n{{}}\\n",
        base64::encode(&secret_key)
    );
    create_private_key_file(
        &temporary_path.to_string_lossy(),
        contents.as_bytes(),
    )
    .with_context(|| format!("Failed to write temporary SanaDesk active key {{}}", temporary_path.display()))?;

    // A same-volume hard link publishes the already-flushed file atomically and
    // fails if this epoch already exists; it never replaces an existing key.
    if let Err(err) = fs::hard_link(&temporary_path, &path) {
        let _ = fs::remove_file(&temporary_path);
        return Err(err).with_context(|| format!(
            "Failed to publish SanaDesk active key generation {} without overwrite",
            epoch
        ));
    }
    fs::remove_file(&temporary_path)
        .context("Failed to remove temporary SanaDesk active-key link")?;
    let public_b64 = base64::encode(&public_key.0);
    let public_path = PathBuf::from(format!("{}.pub", path.display()));
    write_public_key(
        &public_path.to_string_lossy(),
        &public_b64,
        true,
    )?;
    append_sanadesk_epoch_ledger(dir, epoch)?;
    let expires_at = issued_at.saturating_add(SANADESK_CERT_VALIDITY_SECS);
    let certificate = sign_sanadesk_key_certificate(
        root_sk,
        epoch,
        issued_at,
        expires_at,
        &public_key.0,
    );
    Ok(SanaDeskActiveKey {{
        epoch,
        issued_at,
        expires_at,
        public_key: public_key.0.to_vec(),
        secret_key,
        certificate,
    }})
}}

/// Loads the highest persisted SanaDesk operational key and rotates it after
/// 365 days. Every generation is a new create-only file, and the append-only
/// epoch ledger prevents silent rollback if a newer private key is deleted.
pub fn load_or_rotate_sanadesk_active_key(
    root_sk: &sign::SecretKey,
    dir: &Path,
    now: u64,
) -> ResultType<SanaDeskActiveKey> {{
    let ledger_epoch = read_sanadesk_epoch_ledger(dir)?;
    let key_files = scan_sanadesk_active_key_epochs(dir)?;

    if key_files.is_empty() {{
        hbb_common::anyhow::ensure!(
            ledger_epoch.is_none(),
            "SanaDesk active-key files are missing while the epoch ledger records a prior generation; refusing to reset the key"
        );
        return create_sanadesk_active_key(dir, 1, now, root_sk);
    }}

    let (highest_epoch, _) = key_files.last().unwrap();
    if let Some(ledger) = ledger_epoch {{
        hbb_common::anyhow::ensure!(
            ledger <= *highest_epoch,
            "SanaDesk active-key rollback detected: epoch ledger is {{ledger}}, latest key file is {{highest_epoch}}"
        );
        hbb_common::anyhow::ensure!(
            *highest_epoch <= ledger.saturating_add(1),
            "SanaDesk active-key generation jumped beyond the epoch ledger"
        );
    }} else {{
        hbb_common::anyhow::ensure!(
            *highest_epoch == 1,
            "SanaDesk active-key epoch ledger is missing for a non-initial generation"
        );
    }}

    let mut active = read_sanadesk_active_key(dir, *highest_epoch, root_sk)?;
    if ledger_epoch.unwrap_or(0) < active.epoch {{
        // Recover a crash after the create-only key file was committed but before
        // the corresponding ledger append completed.
        append_sanadesk_epoch_ledger(dir, active.epoch)?;
    }}

    if now.saturating_sub(active.issued_at) >= SANADESK_ACTIVE_ROTATION_SECS {{
        let next_epoch = active
            .epoch
            .checked_add(1)
            .ok_or_else(|| hbb_common::anyhow::anyhow!("SanaDesk active-key generation exhausted"))?;
        active = create_sanadesk_active_key(dir, next_epoch, now, root_sk)?;
        log::info!(
            "Automatically rotated SanaDesk operational signing key to generation {}",
            active.epoch
        );
    }}
    Ok(active)
}
""",
)
patch_once(
    common_rel,
    """const SANADESK_ACTIVE_KEY_PREFIX: &str = "id_ed25519.active.";""",
    """const SANADESK_ACTIVE_KEY_PREFIX: &str = "id_ed25519.active.";

#[cfg(windows)]
fn set_windows_private_key_permissions(path: &Path) -> ResultType<()> {
    use std::process::Command;

    let executable = std::env::var_os("SystemRoot")
        .map(PathBuf::from)
        .map(|root| root.join("System32").join("icacls.exe"))
        .unwrap_or_else(|| PathBuf::from("icacls.exe"));
    let apply_acl = |arguments: &[&str]| -> ResultType<()> {
        let output = Command::new(&executable)
            .arg(path)
            .args(arguments)
            .output()
            .context("Failed to execute icacls.exe to protect SanaDesk private key")?;
        hbb_common::anyhow::ensure!(
            output.status.success(),
            "icacls {:?} failed for {}: {}",
            arguments,
            path.display(),
            String::from_utf8_lossy(&output.stderr)
        );
        Ok(())
    };

    // Reset first so explicit ACEs from an old owner cannot survive. Then set
    // SYSTEM as owner, disable inherited ACLs and grant only SYSTEM/Admins.
    apply_acl(&["/reset"])?;
    apply_acl(&["/setowner", "*S-1-5-18"])?;
    apply_acl(&[
        "/inheritance:r",
        "/grant:r",
        "*S-1-5-18:F",
        "*S-1-5-32-544:F",
    ])?;
    Ok(())
}

#[cfg(not(windows))]
fn set_windows_private_key_permissions(_path: &Path) -> ResultType<()> {
    Ok(())
}
""",
)
patch_once(
    common_rel,
    """        #[cfg(unix)]
        set_private_key_permissions(&file, true)?;
        file.write_all(contents)""",
    """        #[cfg(unix)]
        set_private_key_permissions(&file, true)?;
        #[cfg(windows)]
        set_windows_private_key_permissions(&path)?;
        file.write_all(contents)""",
)
patch_once(
    common_rel,
    """        file.write_all(contents)
            .context("Failed to write private key")""",
    """        file.write_all(contents)
            .context("Failed to write private key")?;
        file.sync_all()
            .context("Failed to flush private key to stable storage")""",
)
patch_once(
    common_rel,
    """        Ok(mut file) => {
            #[cfg(unix)]
            set_private_key_permissions(&file, false)?;""",
    """        Ok(mut file) => {
            #[cfg(unix)]
            set_private_key_permissions(&file, false)?;
            #[cfg(windows)]
            set_windows_private_key_permissions(&resolve_key_path(Path::new(sk_file))?)?;""",
)
patch_once(
    common_rel,
    """    let path = dir.join(SANADESK_ACTIVE_EPOCH_LEDGER);
    let contents = match fs::read_to_string(&path) {""",
    """    let path = dir.join(SANADESK_ACTIVE_EPOCH_LEDGER);
    if path.exists() {
        set_windows_private_key_permissions(&path)?;
    }
    let contents = match fs::read_to_string(&path) {""",
)
patch_once(
    common_rel,
    """        .open(&path)
        .with_context(|| format!("Failed to open {}", path.display()))?;
    writeln!(file, "{epoch}")?;""",
    """        .open(&path)
        .with_context(|| format!("Failed to open {}", path.display()))?;
    set_windows_private_key_permissions(&path)?;
    writeln!(file, "{epoch}")?;""",
)
patch_once(
    common_rel,
    """    let path = sanadesk_active_key_path(dir, epoch);
    let contents = fs::read_to_string(&path)""",
    """    let path = sanadesk_active_key_path(dir, epoch);
    set_windows_private_key_permissions(&path)?;
    let contents = fs::read_to_string(&path)""",
)

patch_once(
    common_rel,
    """#[cfg(test)]
mod tests {""",
    """#[cfg(test)]
mod sanadesk_key_rotation_tests {
    use super::*;
    use tempfile::tempdir;

    #[test]
    fn operational_key_persists_and_rotates_after_365_days() {
        let directory = tempdir().unwrap();
        let (_, root_secret) = sign::gen_keypair();
        let now = 1_700_000_000u64;

        let first = load_or_rotate_sanadesk_active_key(
            &root_secret, directory.path(), now
        ).unwrap();
        assert_eq!(first.epoch, 1);

        let before_rotation = load_or_rotate_sanadesk_active_key(
            &root_secret,
            directory.path(),
            now + SANADESK_ACTIVE_ROTATION_SECS - 1,
        ).unwrap();
        assert_eq!(before_rotation.epoch, 1);
        assert_eq!(before_rotation.public_key, first.public_key);

        let rotated = load_or_rotate_sanadesk_active_key(
            &root_secret,
            directory.path(),
            now + SANADESK_ACTIVE_ROTATION_SECS + 1,
        ).unwrap();
        assert_eq!(rotated.epoch, 2);
        assert_ne!(rotated.public_key, first.public_key);

        let restarted = load_or_rotate_sanadesk_active_key(
            &root_secret,
            directory.path(),
            now + SANADESK_ACTIVE_ROTATION_SECS + 2,
        ).unwrap();
        assert_eq!(restarted.epoch, rotated.epoch);
        assert_eq!(restarted.public_key, rotated.public_key);
        assert_eq!(restarted.certificate.signature, rotated.certificate.signature);
    }

    #[test]
    fn torn_epoch_ledger_tail_is_truncated_to_last_committed_generation() {
        let directory = tempdir().unwrap();
        let (_, root_secret) = sign::gen_keypair();
        let active = load_or_rotate_sanadesk_active_key(
            &root_secret, directory.path(), 1_700_000_000
        ).unwrap();
        let ledger = directory.path().join(SANADESK_ACTIVE_EPOCH_LEDGER);
        {
            use std::io::Write;
            let mut file = fs::OpenOptions::new().append(true).open(&ledger).unwrap();
            file.write_all(b"2").unwrap(); // no newline: simulate an interrupted append
            file.sync_all().unwrap();
        }
        let recovered = load_or_rotate_sanadesk_active_key(
            &root_secret, directory.path(), 1_700_000_100
        ).unwrap();
        assert_eq!(recovered.epoch, active.epoch);
        assert_eq!(fs::read_to_string(&ledger).unwrap(), "1\n");
    }

    #[test]
    fn legacy_and_operational_idpk_signatures_cover_the_same_identity() {
        use hbb_common::{message_proto::IdPk, protobuf::Message as _};

        let (root_public, root_secret) = sign::gen_keypair();
        let (active_public, active_secret) = sign::gen_keypair();
        let idpk = IdPk {
            id: "1234567890".to_owned(),
            pk: active_public.0.to_vec().into(),
            ..Default::default()
        };
        let payload = idpk.write_to_bytes().unwrap();

        let legacy_signature = sign::sign(&payload, &root_secret);
        let operational_signature = sign::sign(&payload, &active_secret);

        assert_eq!(
            sign::verify(&legacy_signature, &root_public).unwrap(),
            payload
        );
        assert_eq!(
            sign::verify(&operational_signature, &active_public).unwrap(),
            payload
        );

        let certificate = sign_sanadesk_key_certificate(
            &root_secret,
            1,
            1_700_000_000,
            1_700_000_000 + SANADESK_CERT_VALIDITY_SECS,
            &active_public.0,
        );
        let mut certificate_payload = b"SanaDesk-ID-Key-Certificate-v1\\0".to_vec();
        certificate_payload.extend_from_slice(&certificate.epoch.to_le_bytes());
        certificate_payload.extend_from_slice(&certificate.issued_at.to_le_bytes());
        certificate_payload.extend_from_slice(&certificate.expires_at.to_le_bytes());
        certificate_payload.extend_from_slice(&certificate.public_key);
        assert_eq!(
            sign::verify(&certificate.signature, &root_public).unwrap(),
            certificate_payload
        );
    }

    #[test]
    fn missing_latest_active_key_never_resets_the_epoch() {
        let directory = tempdir().unwrap();
        let (_, root_secret) = sign::gen_keypair();
        let active = load_or_rotate_sanadesk_active_key(
            &root_secret, directory.path(), 1_700_000_000
        ).unwrap();
        fs::remove_file(sanadesk_active_key_path(directory.path(), active.epoch)).unwrap();
        assert!(load_or_rotate_sanadesk_active_key(
            &root_secret, directory.path(), 1_700_000_100
        ).is_err());
    }
}

#[cfg(test)]
mod tests {""",
)
rv_rel = "src/rendezvous_server.rs"
patch_once(
    rv_rel,
    "        sync::{mpsc, Mutex},",
    "        sync::{mpsc, Mutex, RwLock},",
)
patch_once(
    rv_rel,
    "    net::{IpAddr, Ipv4Addr, Ipv6Addr, SocketAddr},",
    "    net::{IpAddr, Ipv4Addr, Ipv6Addr, SocketAddr},\n    path::Path,",
)
patch_once(
    rv_rel,
    """    local_ip: String,
    sk: Option<sign::SecretKey>,
}""",
    """    local_ip: String,
    sk: Option<sign::SecretKey>,
    active_key: Arc<RwLock<SanaDeskActiveKey>>,
}""",
)
startup_block = r"""        if !Path::new("id_ed25519").is_file() {
            bail!(
                "SanaDesk root private key id_ed25519 is missing. Restore the existing key pair; the pinned root key is never regenerated."
            );
        }
        if !key.is_empty() && key != "-" && key != "_" {
            log::warn!(
                "Ignoring the configured key override; SanaDesk always loads its pinned root identity from id_ed25519."
            );
        }
        let (key, sk) = Self::get_server_sk("-")?;
        if key != SANADESK_ROOT_PUBLIC_KEY {
            bail!(
                "SanaDesk root-key mismatch. Expected the public key pinned in the clients; refusing to start with a different server identity."
            );
        }
        let root_sk = sk
            .as_ref()
            .ok_or_else(|| hbb_common::anyhow::anyhow!("SanaDesk root private signing key is unavailable"))?
            .clone();
        let initial_active_key =
            load_or_rotate_sanadesk_active_key(&root_sk, Path::new("."), now())?;
        let active_key = Arc::new(RwLock::new(initial_active_key));
        let rotation_state = active_key.clone();
        let rotation_root = root_sk.clone();
        tokio::spawn(async move {
            let mut rotation_check = interval(Duration::from_secs(60 * 60));
            loop {
                rotation_check.tick().await;
                let root_for_worker = rotation_root.clone();
                let result = tokio::task::spawn_blocking(move || {
                    load_or_rotate_sanadesk_active_key(
                        &root_for_worker,
                        Path::new("."),
                        now(),
                    )
                })
                .await;
                match result {
                    Ok(Ok(updated)) => {
                        let previous_epoch = rotation_state.read().await.epoch;
                        if updated.epoch > previous_epoch {
                            log::info!(
                                "SanaDesk operational key rotation completed: generation {}",
                                updated.epoch
                            );
                        }
                        *rotation_state.write().await = updated;
                    }
                    Ok(Err(err)) => {
                        log::error!("SanaDesk operational-key maintenance failed: {:#}", err);
                    }
                    Err(err) => {
                        log::error!("SanaDesk operational-key maintenance task failed: {}", err);
                    }
                }
            }
        });
"""
patch_once(
    rv_rel,
    "        let (key, sk) = Self::get_server_sk(key)?;\n",
    startup_block,
)
patch_once(
    rv_rel,
    """                sk,
                mask,
                local_ip,""",
    """                sk,
                mask,
                local_ip,
                active_key,""",
)

# The UDP and TCP registration replies both carry the same current certificate.
rv_path = root / rv_rel
rv_text = rv_path.read_text(encoding="utf-8")
register_pattern = re.compile(
    r'(msg_out\.set_register_pk_response\(RegisterPkResponse \{\n'
    r'\s+result: result\.into\(\),\n'
    r'\s+id,\n)'
    r'(\s+\.\.Default::default\(\)\n\s+\}\);)'
)
rv_text, register_count = register_pattern.subn(
    r'\1                        server_key_certificate: MessageField::from_option(Some(self.current_server_key_certificate().await)),\n\2',
    rv_text,
)
if register_count != 2:
    raise SystemExit(
        f"ERROR: expected two server-issued-ID RegisterPkResponse handlers, patched {register_count}"
    )
rv_path.write_text(rv_text, encoding="utf-8", newline="")
print("PATCHED: src/rendezvous_server.rs (registration certificate delivery)")

patch_once(
    rv_rel,
    """                    if !id.is_empty() {
                        let pk = self.get_pk(&rr.version, id.to_owned()).await;
                        rr.set_pk(pk);
                    }""",
    """                    if !id.is_empty() {
                        let (legacy_pk, operational_pk, certificate) =
                            self.get_signed_peer_identity(&rr.version, id.to_owned()).await;
                        rr.set_pk(legacy_pk);
                        rr.sanadesk_pk = operational_pk;
                        rr.server_key_certificate = certificate;
                    }""",
)
patch_once(
    rv_rel,
    """        let mut msg_out = RendezvousMessage::new();
        let mut p = PunchHoleResponse {
            socket_addr: AddrMangle::encode(addr).into(),
            pk: self.get_pk(&phs.version, phs.id).await,
            relay_server: phs.relay_server.clone(),
            ..Default::default()
        };""",
    """        let (legacy_pk, operational_pk, certificate) =
            self.get_signed_peer_identity(&phs.version, phs.id).await;
        let mut msg_out = RendezvousMessage::new();
        let mut p = PunchHoleResponse {
            socket_addr: AddrMangle::encode(addr).into(),
            pk: legacy_pk,
            sanadesk_pk: operational_pk,
            server_key_certificate: certificate,
            relay_server: phs.relay_server.clone(),
            ..Default::default()
        };""",
)
patch_once(
    rv_rel,
    """        let mut msg_out = RendezvousMessage::new();
        let mut p = PunchHoleResponse {
            socket_addr: la.local_addr.clone(),
            pk: self.get_pk(&la.version, la.id).await,
            relay_server: la.relay_server,
            ..Default::default()
        };""",
    """        let (legacy_pk, operational_pk, certificate) =
            self.get_signed_peer_identity(&la.version, la.id).await;
        let mut msg_out = RendezvousMessage::new();
        let mut p = PunchHoleResponse {
            socket_addr: la.local_addr.clone(),
            pk: legacy_pk,
            sanadesk_pk: operational_pk,
            server_key_certificate: certificate,
            relay_server: la.relay_server,
            ..Default::default()
        };""",
)
old_get_pk = r"""    #[inline]
    async fn get_pk(&mut self, version: &str, id: String) -> Bytes {
        if version.is_empty() || self.inner.sk.is_none() {
            Bytes::new()
        } else {
            match self.pm.get(&id).await {
                Some(peer) => {
                    let pk = peer.read().await.pk.clone();
                    sign::sign(
                        &hbb_common::message_proto::IdPk {
                            id,
                            pk,
                            ..Default::default()
                        }
                        .write_to_bytes()
                        .unwrap_or_default(),
                        self.inner.sk.as_ref().unwrap(),
                    )
                    .into()
                }
                _ => Bytes::new(),
            }
        }
    }"""
new_get_pk = r"""    async fn current_server_key_certificate(&self) -> ServerKeyCertificate {
        self.inner.active_key.read().await.certificate.clone()
    }

    /// Returns both signatures for wire compatibility:
    /// legacy clients verify the root-signed pk field; new clients verify the
    /// operational signature only after validating the adjacent root certificate.
    async fn get_signed_peer_identity(
        &self,
        version: &str,
        id: String,
    ) -> (Bytes, Bytes, MessageField<ServerKeyCertificate>) {
        if version.is_empty() || self.inner.sk.is_none() {
            return (Bytes::new(), Bytes::new(), MessageField::none());
        }
        let Some(peer) = self.pm.get(&id).await else {
            return (Bytes::new(), Bytes::new(), MessageField::none());
        };
        let peer_pk = peer.read().await.pk.clone();
        let payload = hbb_common::message_proto::IdPk {
            id,
            pk: peer_pk,
            ..Default::default()
        }
        .write_to_bytes()
        .unwrap_or_default();
        let legacy_signature: Bytes =
            sign::sign(&payload, self.inner.sk.as_ref().unwrap()).into();
        let active = self.inner.active_key.read().await;
        let operational_signature: Bytes = sign::sign(&payload, &active.secret_key).into();
        let certificate =
            MessageField::from_option(Some(active.certificate.clone()));
        (legacy_signature, operational_signature, certificate)
    }"""
patch_once(rv_rel, old_get_pk, new_get_pk)

# Validate all request/response paths and fail closed if any legacy-only server
# signing path remains wired into the new server response handlers.
db = (root / "src/database.rs").read_text(encoding="utf-8")
rv = (root / rv_rel).read_text(encoding="utf-8")
proto = (root / proto_rel).read_text(encoding="utf-8")
common = (root / common_rel).read_text(encoding="utf-8")
checks = (
    (proto, "ServerKeyCertificate server_key_certificate = 4;", "RegisterPkResponse certificate field missing"),
    (proto, "bytes sanadesk_pk = 13;", "operational identity signature field missing"),
    (proto, "string webrtc_sdp_answer = 12;", "client-compatible WebRTC field 12 is not reserved/declared"),
    (proto, "int32 upnp_port = 11;\n  string webrtc_sdp_answer = 12;\n  // New-client peer identity signature. The existing pk oneof remains unchanged.", "RelayResponse extension does not preserve the client field numbering"),
    (proto, "ServerKeyCertificate server_key_certificate = 14;", "peer response certificate field missing"),
    (proto, "uint64 expires_at = 5;", "certificate expiration field missing"),
    (common, "pub const SANADESK_ROOT_PUBLIC_KEY", "pinned root-key check missing"),
    (common, "SANADESK_ACTIVE_ROTATION_SECS", "automatic rotation interval missing"),
    (common, "SANADESK_ACTIVE_EPOCH_LEDGER", "anti-rollback server ledger missing"),
    (common, "load_or_rotate_sanadesk_active_key", "active-key lifecycle missing"),
    (common, "operational_key_persists_and_rotates_after_365_days", "operational-key lifecycle unit test is missing"),
    (common, "missing_latest_active_key_never_resets_the_epoch", "active-key rollback recovery unit test is missing"),
    (common, "legacy_and_operational_idpk_signatures_cover_the_same_identity", "dual-signature identity consistency test is missing"),
    (common, "torn_epoch_ledger_tail_is_truncated_to_last_committed_generation", "torn epoch-ledger recovery test is missing"),
    (common, "let complete_len = if contents.ends_with", "torn epoch-ledger recovery logic is missing"),
    (common, "create_private_key_file", "create-only private-key storage missing"),
    (common, "fs::hard_link(&temporary_path, &path)", "atomic no-overwrite publication of the active private key is missing"),
    (common, "Failed to flush private key to stable storage", "private-key durability flush is missing"),
    (common, "fn set_windows_private_key_permissions", "Windows private-key ACL hardening is missing"),
    (common, "S-1-5-18:F", "Windows SYSTEM ACL grant is missing"),
    (common, "S-1-5-32-544:F", "Windows Administrators ACL grant is missing"),
    (common, "apply_acl(&[\"/reset\"])?;", "existing explicit Windows ACL entries are not reset"),
    (common, "apply_acl(&[\"/setowner\", \"*S-1-5-18\"])?;", "Windows private-key owner is not SYSTEM"),
    (common, "set_windows_private_key_permissions(&path)?;", "Windows key/epoch file ACL application is missing"),
    (common, "set_windows_private_key_permissions(&path)?;\\n    writeln!(file, \"{epoch}\")?;", "Windows ACL is not applied to the epoch ledger before its generation is committed"),
    (common, "set_windows_private_key_permissions(&path)?;\\n        file.write_all(contents)", "Windows ACL is not applied before writing newly-created private-key material"),
    (rv, "SanaDesk root-key mismatch", "server root-key startup check missing"),
    (rv, "Ignoring the configured key override", "root-key command-line/.env override is not ignored in favour of id_ed25519"),
    (rv, "active_key: Arc<RwLock<SanaDeskActiveKey>>", "shared active-key state missing"),
    (rv, "server_key_certificate: MessageField::from_option(Some(self.current_server_key_certificate().await))", "registration certificate is missing"),
    (rv, "self.get_signed_peer_identity(&rr.version", "RelayResponse is not dual-signed"),
    (rv, "self.get_signed_peer_identity(&phs.version", "PunchHoleResponse is not dual-signed"),
    (rv, "self.get_signed_peer_identity(&la.version", "LocalAddr/PunchHoleResponse is not dual-signed"),
    (rv, "async fn get_signed_peer_identity(", "dual-signing implementation missing"),
    (rv, "sign::sign(&payload, &active.secret_key)", "active key is not used to sign peer identities"),
    (rv, "sign::sign(&payload, self.inner.sk.as_ref().unwrap())", "legacy root signature was not preserved"),
    (rv, "self.get_pk(", "obsolete get_pk call remains"),
)
missing = [message for source, needle, message in checks if needle not in source]
if missing:
    raise SystemExit("ERROR: SanaDesk server key-rotation validation failed: " + "; ".join(missing))

print("SUCCESS: SanaDesk server operational-key rotation patch validated.")
print(" - id_ed25519 remains the pinned root/licence key and is never regenerated.")
print(" - A separate versioned operational key rotates automatically every 365 days.")
print(" - A root-signed certificate is delivered over RegisterPkResponse, PunchHoleResponse and RelayResponse.")
print(" - Legacy root signatures are preserved beside the new operational signatures.")
print(" - The append-only epoch ledger prevents server-side key rollback.")
print(" - No domain, URL, HTTP API, or external key service is used.")
