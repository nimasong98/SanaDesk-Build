#!/usr/bin/env python3
"""Add ordered SanaDesk domain-first/IP-backup transport handling to the pinned RustDesk client."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit("Usage: python apply_sanadesk_failover.py <source-directory>")
root = Path(sys.argv[1]).resolve()

PRIMARY_ID = "9950.sanacosoft.ir:9950"
PRIMARY_NAT = "9949.sanacosoft.ir:9949"
PRIMARY_RELAY = "9951.sanacosoft.ir:9951"
BACKUP_HOST = os.environ.get("SANADESK_SERVER_IP", "37.255.254.139").strip()
if not BACKUP_HOST or len(BACKUP_HOST) > 253 or not re.fullmatch(r"[A-Za-z0-9.-]+", BACKUP_HOST):
    raise SystemExit(f"Invalid SANADESK_SERVER_IP backup endpoint: {BACKUP_HOST!r}")
BACKUP_ID = f"{BACKUP_HOST}:9950"
BACKUP_NAT = f"{BACKUP_HOST}:9949"
BACKUP_RELAY = f"{BACKUP_HOST}:9951"


def patch_once(rel: str, old: str, new: str) -> None:
    path = root / rel
    if not path.is_file():
        raise SystemExit(f"ERROR: required source file not found: {rel}")
    data = path.read_text(encoding="utf-8")
    count = data.count(old)
    if count != 1:
        raise SystemExit(f"ERROR: expected exactly one match in {rel}, found {count}: {old[:140]!r}")
    path.write_text(data.replace(old, new, 1), encoding="utf-8", newline="")
    print(f"PATCHED: {rel}")


# The stock mediator starts every configured rendezvous server concurrently.
# SanaDesk requires deterministic primary-first behavior. A transport error
# moves to the next endpoint; a manual restart returns to the primary.
mediator_rel = "src/rendezvous_mediator.rs"
patch_once(
    mediator_rel,
    "    futures::future::join_all,\n",
    "",
)
old_mediator = '''                let mut futs = Vec::new();
                let servers = Config::get_rendezvous_servers();
                SHOULD_EXIT.store(false, Ordering::SeqCst);
                MANUAL_RESTARTED.store(false, Ordering::SeqCst);
                for host in servers.clone() {
                    let server = server.clone();
                    let timeout = timeout.clone();
                    futs.push(tokio::spawn(async move {
                        if let Err(err) = Self::start(server, host).await {
                            #[cfg(target_os = "macos")]
                            if crate::platform::is_host_unreachable_error(&err) {
                                // An app update can briefly invalidate its Local Network policy.
                                *timeout.write().unwrap() = FAST_RETRY_TIMEOUT;
                            }
                            let err = format!("rendezvous mediator error: {err}");
                            // When user reboot, there might be below error, waiting too long
                            // (CONNECT_TIMEOUT 18s) will make user think there is bug
                            if err.contains("10054") || err.contains("11001") {
                                // No such host is known. (os error 11001)
                                // An existing connection was forcibly closed by the remote host. (os error 10054): also happens for UDP
                                *timeout.write().unwrap() = FAST_RETRY_TIMEOUT;
                            }
                            log::error!("{err}");
                        }
                        // SHOULD_EXIT here is to ensure once one exits, the others also exit.
                        SHOULD_EXIT.store(true, Ordering::SeqCst);
                    }));
                }
                join_all(futs).await;'''
new_mediator = '''                let servers = Config::get_rendezvous_servers();
                SHOULD_EXIT.store(false, Ordering::SeqCst);
                MANUAL_RESTARTED.store(false, Ordering::SeqCst);
                let mut connected_endpoint = false;
                for host in servers {
                    if SHOULD_EXIT.load(Ordering::SeqCst) {
                        break;
                    }
                    log::info!("Trying SanaDesk rendezvous endpoint in configured priority order: {}", host);
                    match Self::start(server.clone(), host.clone()).await {
                        Ok(()) => {
                            // A clean return is normally a manual service restart.
                            connected_endpoint = true;
                            break;
                        }
                        Err(err) => {
                            let error_chain = format!("{:#}", err).to_ascii_lowercase();
                            // Never downgrade to the IP route for an identity,
                            // licence, or cryptographic verification failure.
                            let non_transport_failure = [
                                "certificate", "signature", "signature mismatch", "failed to verify", "invalid public key",
                                "public key does not match", "wrong their public length", "invalid key exchange",
                                "public key", "key mismatch",
                                "uuid mismatch", "license mismatch", "licence mismatch",
                                "not deployed", "too frequent", "permission denied",
                            ]
                            .iter()
                            .any(|marker| error_chain.contains(marker));
                            if non_transport_failure {
                                log::error!(
                                    "SanaDesk endpoint {} rejected the session for a non-transport reason; refusing endpoint fallback: {:#}",
                                    host,
                                    err
                                );
                                connected_endpoint = true;
                                break;
                            }
                            #[cfg(target_os = "macos")]
                            if crate::platform::is_host_unreachable_error(&err) {
                                *timeout.write().unwrap() = FAST_RETRY_TIMEOUT;
                            }
                            let message = format!("rendezvous mediator error for {}: {err}", host);
                            if message.contains("10054") || message.contains("11001") {
                                *timeout.write().unwrap() = FAST_RETRY_TIMEOUT;
                            }
                            log::error!("{message}; trying the next SanaDesk endpoint if available");
                        }
                    }
                    if SHOULD_EXIT.load(Ordering::SeqCst) {
                        connected_endpoint = true;
                        break;
                    }
                }
                if !connected_endpoint && !SHOULD_EXIT.load(Ordering::SeqCst) {
                    log::error!("All configured SanaDesk rendezvous endpoints failed; retrying the primary after the normal backoff");
                }'''
patch_once(mediator_rel, old_mediator, new_mediator)

# UDP itself is connectionless: socket creation succeeds even when the server
# is down. After eight unanswered registration attempts, return an error so the
# ordered mediator loop can activate the IP backup instead of staying stuck.
patch_once(
    mediator_rel,
    "        const MAX_FAILS2: i64 = 4;\n        const DNS_INTERVAL: i64 = 60_000;",
    "        const MAX_FAILS2: i64 = 4;\n        const MAX_ENDPOINT_FAILS: i64 = 8;\n        const DNS_INTERVAL: i64 = 60_000;",
)
patch_once(
    mediator_rel,
    '''                        if timeout {
                            fails += 1;
                            if fails >= MAX_FAILS2 {
                                Config::update_latency(&host, -1);
                                old_latency = 0;
                                if last_dns_check.elapsed().as_millis() as i64 > DNS_INTERVAL {
                                    // in some case of network reconnect (dial IP network),
                                    // old UDP socket not work any more after network recover
                                    if let Some((s, new_addr)) = socket_client::rebind_udp_for(&rz.host).await? {
                                        socket = s;
                                        rz.addr = new_addr.clone();
                                        addr = new_addr;
                                    }
                                    last_dns_check = Instant::now();
                                }
                            } else if fails >= MAX_FAILS1 {
                                Config::update_latency(&host, 0);
                                old_latency = 0;
                            }
                        }
                        rz.register_peer(Sink::Framed(&mut socket, &addr)).await?;''',
    '''                        if timeout {
                            fails += 1;
                            if fails >= MAX_FAILS2 {
                                Config::update_latency(&host, -1);
                                old_latency = 0;
                                if last_dns_check.elapsed().as_millis() as i64 > DNS_INTERVAL {
                                    // in some case of network reconnect (dial IP network),
                                    // old UDP socket not work any more after network recover
                                    if let Some((s, new_addr)) = socket_client::rebind_udp_for(&rz.host).await? {
                                        socket = s;
                                        rz.addr = new_addr.clone();
                                        addr = new_addr;
                                    }
                                    last_dns_check = Instant::now();
                                }
                            } else if fails >= MAX_FAILS1 {
                                Config::update_latency(&host, 0);
                                old_latency = 0;
                            }
                            if fails >= MAX_ENDPOINT_FAILS {
                                bail!(
                                    "SanaDesk rendezvous endpoint {} did not answer {} consecutive UDP registrations",
                                    host,
                                    fails
                                );
                            }
                        }
                        rz.register_peer(Sink::Framed(&mut socket, &addr)).await?;''',
)

# NAT TCP has two different service hostnames. The old increase_port approach
# retained the ID hostname and accidentally tried 9950-domain:9949.
common_rel = "src/common.rs"
common_path = root / common_rel
if not common_path.is_file():
    raise SystemExit(f"ERROR: required source file not found: {common_rel}")
common_text = common_path.read_text(encoding="utf-8")
nat_pattern = re.compile(
    r"    let server1 = Config::get_rendezvous_server\(\);\n"
    r".*?"
    r"    let ok = port1 > 0 && port2 > 0;",
    re.S,
)
nat_replacement = '''    let mut endpoint_pairs = Vec::<(String, String)>::new();
    for configured in Config::get_rendezvous_servers() {
        let id_endpoint = socket_client::check_port(&configured, RENDEZVOUS_PORT);
        let nat_endpoint = if id_endpoint.starts_with("9950.sanacosoft.ir") {
            "9949.sanacosoft.ir:9949".to_owned()
        } else {
            crate::increase_port(&id_endpoint, -1)
        };
        if !endpoint_pairs.iter().any(|pair| pair.0 == id_endpoint) {
            endpoint_pairs.push((id_endpoint, nat_endpoint));
        }
    }
    if endpoint_pairs.is_empty() {
        let id_endpoint = Config::get_rendezvous_server();
        let nat_endpoint = crate::increase_port(&id_endpoint, -1);
        endpoint_pairs.push((id_endpoint, nat_endpoint));
    }

    let mut msg_out = RendezvousMessage::new();
    let serial = Config::get_serial();
    msg_out.set_test_nat_request(TestNatRequest {
        serial,
        ..Default::default()
    });
    let mut port1 = 0;
    let mut port2 = 0;
    let mut local_addr = None;
    for (id_endpoint, nat_endpoint) in endpoint_pairs {
        let mut pair_ports = [0i32; 2];
        let mut pair_ok = true;
        for (index, server) in [id_endpoint, nat_endpoint].into_iter().enumerate() {
            let mut socket = match socket_client::connect_tcp_local(
                &server,
                local_addr,
                CONNECT_TIMEOUT,
            )
            .await
            {
                Ok(socket) => socket,
                Err(err) => {
                    log::warn!("NAT TCP probe to {} failed: {}", server, err);
                    pair_ok = false;
                    break;
                }
            };
            if local_addr.is_none() {
                local_addr = Some(socket.local_addr());
                Config::set_option(
                    "local-ip-addr".to_owned(),
                    socket.local_addr().ip().to_string(),
                );
            }
            if let Err(err) = socket.send(&msg_out).await {
                log::warn!("NAT TCP request to {} failed: {}", server, err);
                pair_ok = false;
                break;
            }
            if let Some(msg_in) = get_next_nonkeyexchange_msg(&mut socket, None).await {
                if let Some(rendezvous_message::Union::TestNatResponse(tnr)) = msg_in.union {
                    log::debug!("Got NAT response from {}: port={}", server, tnr.port);
                    pair_ports[index] = tnr.port;
                }
            }
            if pair_ports[index] <= 0 {
                pair_ok = false;
                break;
            }
        }
        if pair_ok && pair_ports[0] > 0 && pair_ports[1] > 0 {
            port1 = pair_ports[0];
            port2 = pair_ports[1];
            break;
        }
    }
    let ok = port1 > 0 && port2 > 0;'''
common_text, nat_count = nat_pattern.subn(nat_replacement, common_text, count=1)
if nat_count != 1:
    raise SystemExit(f"ERROR: expected one NAT probe implementation in {common_rel}, found {nat_count}")
common_path.write_text(common_text, encoding="utf-8", newline="")
print("PATCHED: src/common.rs (service-specific NAT TCP endpoints and fallback)")


# Keep SanaDesk's domain first even if the upstream latency cache previously
# selected the fixed IP. A custom/licensed rendezvous host is left untouched.
patch_once(
    common_rel,
    '''    let mut b: Vec<String> = b
        .drain(..)
        .map(|x| socket_client::check_port(x, config::RENDEZVOUS_PORT))
        .collect();
    let c = if b.contains(&a) {
        b = b.drain(..).filter(|x| x != &a).collect();
        true
    } else {
        a = b.pop().unwrap_or(a);
        false
    };
    (a, b, c)''',
    '''    let mut b: Vec<String> = b
        .drain(..)
        .map(|x| socket_client::check_port(x, config::RENDEZVOUS_PORT))
        .collect();
    let primary = "{PRIMARY_ID}";
    let backup = "{BACKUP_ID}";
    if socket_client::check_port(&a, config::RENDEZVOUS_PORT)
        .eq_ignore_ascii_case(backup)
        && b.iter().any(|candidate| candidate.eq_ignore_ascii_case(primary))
    {
        a = primary.to_owned();
        b = b
            .drain(..)
            .filter(|candidate| !candidate.eq_ignore_ascii_case(primary))
            .collect();
        if !b.iter().any(|candidate| candidate.eq_ignore_ascii_case(backup)) {
            b.push(backup.to_owned());
        }
        return (a, b, true);
    }
    let c = if b.contains(&a) {
        b = b.drain(..).filter(|x| x != &a).collect();
        true
    } else {
        a = b.pop().unwrap_or(a);
        false
    };
    (a, b, c)'''.replace("{PRIMARY_ID}", PRIMARY_ID).replace("{BACKUP_ID}", BACKUP_ID),
)

# A relay peer may advertise the SanaDesk relay hostname. Only that exact
# service is given the fixed-IP backup; arbitrary peer-provided relay servers
# retain upstream behavior and are never silently redirected.
client_rel = "src/client.rs"
patch_once(
    client_rel,
    '''        let relay_server = check_port(relay_server, RELAY_PORT);
        let use_ws_proxy = Config::is_proxy() && is_ws_endpoint(&check_ws(&relay_server));
        let mut conn = connect_tcp(
            ipv4_to_ipv6(relay_server, ipv4 || use_ws_proxy),
            CONNECT_TIMEOUT,
        )
        .await
        .with_context(|| "Failed to connect to relay server")?;
        let mut msg_out = RendezvousMessage::new();
        msg_out.set_request_relay(RequestRelay {
            licence_key: key.to_owned(),
            id: peer.to_owned(),
            uuid,
            conn_type: conn_type.into(),
            ..Default::default()
        });
        conn.send(&msg_out).await?;
        Ok(conn)''',
    '''        let relay_server = check_port(relay_server, RELAY_PORT);
        let mut relay_candidates = vec![relay_server.clone()];
        if relay_server.eq_ignore_ascii_case("9951.sanacosoft.ir:9951") {
            relay_candidates.push("{BACKUP_RELAY}".to_owned());
        }
        let mut last_error: Option<hbb_common::anyhow::Error> = None;
        for endpoint in relay_candidates {
            let use_ws_proxy = Config::is_proxy() && is_ws_endpoint(&check_ws(&endpoint));
            let mut conn = match connect_tcp(
                ipv4_to_ipv6(endpoint.clone(), ipv4 || use_ws_proxy),
                CONNECT_TIMEOUT,
            )
            .await
            {
                Ok(conn) => conn,
                Err(err) => {
                    log::warn!("Relay endpoint {} failed: {}", endpoint, err);
                    last_error = Some(err);
                    continue;
                }
            };
            let mut msg_out = RendezvousMessage::new();
            msg_out.set_request_relay(RequestRelay {
                licence_key: key.to_owned(),
                id: peer.to_owned(),
                uuid: uuid.clone(),
                conn_type: conn_type.into(),
                ..Default::default()
            });
            if let Err(err) = conn.send(&msg_out).await {
                log::warn!("Relay request to {} failed: {}", endpoint, err);
                last_error = Some(err);
                continue;
            }
            log::info!("Connected to SanaDesk relay endpoint {}", endpoint);
            return Ok(conn);
        }
        Err(last_error.unwrap_or_else(|| anyhow!("All SanaDesk relay endpoints failed")))'''.replace("{BACKUP_RELAY}", BACKUP_RELAY),
)

# The rendezvous request used to retry three times against exactly one endpoint.
# On transport errors/timeout, rotate through the configured rendezvous list.
patch_once(
    client_rel,
    '''        let mut ipv4 = true;

        for i in 1..=3 {
            // use different socket due to current hbbs implementation requiring different nat address for each attempt
            let mut socket = connect_tcp(rendezvous_server, CONNECT_TIMEOUT)
                .await
                .with_context(|| "Failed to connect to rendezvous server")?;''',
    '''        let mut ipv4 = true;
        let mut rendezvous_candidates = vec![check_port(rendezvous_server, RENDEZVOUS_PORT)];
        for configured in Config::get_rendezvous_servers() {
            let endpoint = check_port(&configured, RENDEZVOUS_PORT);
            if !rendezvous_candidates.contains(&endpoint) {
                rendezvous_candidates.push(endpoint);
            }
        }
        let mut last_transport_error: Option<String> = None;

        for i in 1..=3 {
            // Use a different socket on each attempt because hbbs expects a new NAT address.
            let endpoint = &rendezvous_candidates[(i as usize - 1) % rendezvous_candidates.len()];
            let mut socket = match connect_tcp(endpoint, CONNECT_TIMEOUT).await {
                Ok(socket) => socket,
                Err(err) => {
                    last_transport_error = Some(format!("{}: {}", endpoint, err));
                    continue;
                }
            };''',
)

patch_once(
    client_rel,
    '''            if !key.is_empty() && (!token.is_empty() || !switch_code.is_empty()) {
                secure_tcp(&mut socket, key).await?;
            }''',
    '''            if !key.is_empty() && (!token.is_empty() || !switch_code.is_empty()) {
                if let Err(err) = secure_tcp(&mut socket, key).await {
                    let message = format!("{:#}", err).to_ascii_lowercase();
                    if [
                        "certificate", "signature verification", "signature mismatch", "failed to verify",
                        "verification failed", "invalid signature", "invalid public key",
                        "public key does not match", "wrong their public length", "invalid key exchange",
                        "missing or invalid signed key exchange", "public key mismatch",
                        "key mismatch", "hostname mismatch", "unknown issuer",
                    ]
                    .iter()
                    .any(|marker| message.contains(marker))
                    {
                        bail!("Refusing rendezvous IP fallback after secure key verification failure: {}", err);
                    }
                    last_transport_error = Some(format!("{} secure handshake: {}", endpoint, err));
                    continue;
                }
            }''',
)

patch_once(
    client_rel,
    '''            socket.send(&msg_out).await?;

            if let Some(msg_in) =
                crate::get_next_nonkeyexchange_msg(&mut socket, Some(CONNECT_TIMEOUT)).await
            {
                if let Some(rendezvous_message::Union::RelayResponse(rs)) = msg_in.union {
                    if !rs.refuse_reason.is_empty() {
                        bail!(rs.refuse_reason);
                    }
                    succeed = true;
                    break;
                }
            }''',
    '''            if let Err(err) = socket.send(&msg_out).await {
                last_transport_error = Some(format!("{}: {}", endpoint, err));
                continue;
            }

            if let Some(msg_in) =
                crate::get_next_nonkeyexchange_msg(&mut socket, Some(CONNECT_TIMEOUT)).await
            {
                if let Some(rendezvous_message::Union::RelayResponse(rs)) = msg_in.union {
                    if !rs.refuse_reason.is_empty() {
                        // Authentication, peer-offline and policy refusals are not failover signals.
                        bail!(rs.refuse_reason);
                    }
                    succeed = true;
                    break;
                }
            } else {
                last_transport_error = Some(format!("No relay response from {}", endpoint));
            }''',
)
patch_once(
    client_rel,
    '''        if !succeed {
            bail!("Timeout");
        }
        Self::create_relay(peer, uuid, relay_server, key, conn_type, ipv4).await''',
    '''        if !succeed {
            bail!(
                "Rendezvous relay request failed on configured endpoints: {}",
                last_transport_error.unwrap_or_else(|| "Timeout".to_owned())
            );
        }
        Self::create_relay(peer, uuid, relay_server, key, conn_type, ipv4).await''',
)


# Prefer the baked SanaDesk primary over a cached backup when beginning a
# new relay request. Explicit custom rendezvous endpoints keep their precedence.
patch_once(
    client_rel,
    '''        let mut rendezvous_candidates = vec![check_port(rendezvous_server, RENDEZVOUS_PORT)];
        for configured in Config::get_rendezvous_servers() {
            let endpoint = check_port(&configured, RENDEZVOUS_PORT);
            if !rendezvous_candidates.contains(&endpoint) {
                rendezvous_candidates.push(endpoint);
            }
        }''',
    '''        let current_endpoint = check_port(rendezvous_server, RENDEZVOUS_PORT);
        let configured_endpoints: Vec<String> = Config::get_rendezvous_servers()
            .iter()
            .map(|configured| check_port(configured, RENDEZVOUS_PORT))
            .collect();
        let has_sanadesk_primary = configured_endpoints
            .iter()
            .any(|endpoint| endpoint.eq_ignore_ascii_case("9950.sanacosoft.ir:9950"));
        let mut rendezvous_candidates = if has_sanadesk_primary {
            configured_endpoints
        } else {
            vec![current_endpoint.clone()]
        };
        if !rendezvous_candidates.contains(&current_endpoint) {
            rendezvous_candidates.push(current_endpoint);
        }''',
)
# If the initial rendezvous TCP connection fails over to the IP backup, restart
# the parallel UDP NAT probe on that same selected endpoint. This avoids
# advertising UDP punch data from a different/unreachable rendezvous hostname.
patch_once(
    client_rel,
    "        stop_udp_tx: Option<oneshot::Sender<()>>,\n",
    "        mut stop_udp_tx: Option<oneshot::Sender<()>>,\n",
)
patch_once(
    client_rel,
    "        let udp_nat_wait_from = Instant::now();",
    "        let mut udp_nat_wait_from = Instant::now();",
)
patch_once(
    client_rel,
    '''        let mut webrtc_offerer = webrtc_offerer.map(OffererGuard::new);
        let mut start = Instant::now();
        let mut socket = connect_tcp(&*rendezvous_server, CONNECT_TIMEOUT).await;''',
    '''        let mut webrtc_offerer = webrtc_offerer.map(OffererGuard::new);
        let requested_rendezvous_server = rendezvous_server.clone();
        let mut udp_endpoint = requested_rendezvous_server.clone();
        let mut start = Instant::now();
        let mut socket = connect_tcp(&*rendezvous_server, CONNECT_TIMEOUT).await;''',
)
patch_once(
    client_rel,
    '''            crate::refresh_rendezvous_server();
        } else if !contained {
            crate::refresh_rendezvous_server();
        }
        log::info!("rendezvous server: {}", rendezvous_server);''',
    '''            crate::refresh_rendezvous_server();
        } else if !contained {
            crate::refresh_rendezvous_server();
        }
        log::info!("rendezvous server: {}", rendezvous_server);''',
)


patch_once(
    client_rel,
    "        if carries_offer {\n            // An offer puts both sides' ICE candidates, every interface address of both\n            // machines, on this socket, so it goes out only once the server's key exchange\n            // has encrypted it. When the server does not complete one, an hbbs from before\n            // the exchange, the offer is dropped and this becomes a punch without WebRTC,\n            // on a fresh socket since the failed exchange may have consumed a message on this one.\n            match secure_tcp_required(&mut socket, &key).await {\n                Ok(()) => exchanged = true,\n                Err(err) => {\n                    log::warn!(\n                        \"WebRTC signalling to {} cannot be encrypted, punching without WebRTC: {}\",\n                        rendezvous_server,\n                        err\n                    );\n                    webrtc_offerer = None;\n                    socket = connect_tcp(&*rendezvous_server, CONNECT_TIMEOUT).await?;\n                    my_addr = socket.local_addr();\n                }\n            }\n        }\n        if !exchanged && legacy_secure {\n            secure_tcp(&mut socket, &key)\n                .await\n                .map_err(|e| anyhow!(\"Failed to secure tcp: {}\", e))?;\n        }",
    "        if carries_offer {\n            match secure_tcp_required(&mut socket, &key).await {\n                Ok(()) => exchanged = true,\n                Err(err) => {\n                    let message = format!(\"{:#}\", err).to_ascii_lowercase();\n                    let security_failure = [\n                        \"certificate\", \"signature\", \"signature mismatch\", \"failed to verify\",\n                        \"verification failed\", \"invalid signature\", \"invalid public key\",\n                        \"public key does not match\", \"wrong their public length\",\n                        \"invalid key exchange\", \"missing or invalid signed key exchange\",\n                        \"key exchange version or public key does not match\",\n                    ]\n                    .iter()\n                    .any(|marker| message.contains(marker));\n                    if security_failure {\n                        return Err(err);\n                    }\n                    let mut backup_secured = false;\n                    for candidate in servers.clone() {\n                        let candidate = check_port(candidate, RENDEZVOUS_PORT);\n                        if candidate.eq_ignore_ascii_case(&rendezvous_server) {\n                            continue;\n                        }\n                        let mut backup_socket = match connect_tcp(&*candidate, CONNECT_TIMEOUT).await {\n                            Ok(socket) => socket,\n                            Err(connect_err) => {\n                                let connect_message = format!(\"{:#}\", connect_err).to_ascii_lowercase();\n                                if [\"certificate\", \"signature\", \"invalid public key\", \"public key mismatch\", \"hostname mismatch\", \"unknown issuer\"]\n                                    .iter().any(|marker| connect_message.contains(marker))\n                                {\n                                    return Err(connect_err);\n                                }\n                                log::warn!(\"SanaDesk backup {} connection failed: {}\", candidate, connect_err);\n                                continue;\n                            }\n                        };\n                        match secure_tcp_required(&mut backup_socket, &key).await {\n                            Ok(()) => {\n                                rendezvous_server = candidate;\n                                socket = backup_socket;\n                                my_addr = socket.local_addr();\n                                exchanged = true;\n                                backup_secured = true;\n                                break;\n                            }\n                            Err(backup_err) => {\n                                let backup_message = format!(\"{:#}\", backup_err).to_ascii_lowercase();\n                                if [\n                                    \"certificate\", \"signature\", \"signature mismatch\", \"failed to verify\",\n                                    \"verification failed\", \"invalid signature\", \"invalid public key\",\n                                    \"public key does not match\", \"wrong their public length\",\n                                    \"invalid key exchange\", \"missing or invalid signed key exchange\",\n                                    \"key exchange version or public key does not match\",\n                                ]\n                                .iter()\n                                .any(|marker| backup_message.contains(marker))\n                                {\n                                    return Err(backup_err);\n                                }\n                                log::warn!(\"SanaDesk backup {} key exchange failed: {}\", candidate, backup_err);\n                            }\n                        }\n                    }\n                    if !backup_secured {\n                        webrtc_offerer = None;\n                        socket = connect_tcp(&*rendezvous_server, CONNECT_TIMEOUT).await?;\n                        my_addr = socket.local_addr();\n                    }\n                }\n            }\n        }\n        if !exchanged && legacy_secure {\n            if let Err(err) = secure_tcp(&mut socket, &key).await {\n                let message = format!(\"{:#}\", err).to_ascii_lowercase();\n                let security_failure = [\n                    \"certificate\", \"signature\", \"signature mismatch\", \"failed to verify\",\n                    \"verification failed\", \"invalid signature\", \"invalid public key\",\n                    \"public key does not match\", \"wrong their public length\",\n                    \"invalid key exchange\", \"missing or invalid signed key exchange\",\n                    \"key exchange version or public key does not match\",\n                ]\n                .iter()\n                .any(|marker| message.contains(marker));\n                if security_failure {\n                    return Err(err);\n                }\n                let mut recovered = false;\n                for candidate in servers.clone() {\n                    let candidate = check_port(candidate, RENDEZVOUS_PORT);\n                    if candidate.eq_ignore_ascii_case(&rendezvous_server) {\n                        continue;\n                    }\n                    let mut backup_socket = match connect_tcp(&*candidate, CONNECT_TIMEOUT).await {\n                        Ok(socket) => socket,\n                        Err(connect_err) => {\n                            log::warn!(\"SanaDesk backup {} connection failed: {}\", candidate, connect_err);\n                            continue;\n                        }\n                    };\n                    match secure_tcp(&mut backup_socket, &key).await {\n                        Ok(()) => {\n                            rendezvous_server = candidate;\n                            socket = backup_socket;\n                            my_addr = socket.local_addr();\n                            recovered = true;\n                            break;\n                        }\n                        Err(backup_err) => {\n                            let backup_message = format!(\"{:#}\", backup_err).to_ascii_lowercase();\n                            if [\n                                \"certificate\", \"signature\", \"signature mismatch\", \"failed to verify\",\n                                \"verification failed\", \"invalid signature\", \"invalid public key\",\n                                \"public key does not match\", \"wrong their public length\",\n                                \"invalid key exchange\", \"missing or invalid signed key exchange\",\n                                \"key exchange version or public key does not match\",\n                            ]\n                            .iter()\n                            .any(|marker| backup_message.contains(marker))\n                            {\n                                return Err(backup_err);\n                            }\n                            log::warn!(\"SanaDesk backup {} secure transport failed: {}\", candidate, backup_err);\n                        }\n                    }\n                }\n                if !recovered {\n                    return Err(anyhow!(\"Failed to secure rendezvous TCP on primary and backup: {}\", err));\n                }\n            }\n        }",
)

patch_once(
    client_rel,
    "        if carries_offer {\n            match secure_tcp_required(&mut socket, &key).await {\n                Ok(()) => exchanged = true,\n                Err(err) => {\n                    let message = format!(\"{:#}\", err).to_ascii_lowercase();\n                    let security_failure = [\n                        \"certificate\", \"signature\", \"signature mismatch\", \"failed to verify\",\n                        \"verification failed\", \"invalid signature\", \"invalid public key\",\n                        \"public key does not match\", \"wrong their public length\",\n                        \"invalid key exchange\", \"missing or invalid signed key exchange\",\n                        \"key exchange version or public key does not match\",\n                    ]\n                    .iter()\n                    .any(|marker| message.contains(marker));\n                    if security_failure {\n                        return Err(err);\n                    }\n                    let mut backup_secured = false;\n                    for candidate in servers.clone() {\n                        let candidate = check_port(candidate, RENDEZVOUS_PORT);\n                        if candidate.eq_ignore_ascii_case(&rendezvous_server) {\n                            continue;\n                        }\n                        let mut backup_socket = match connect_tcp(&*candidate, CONNECT_TIMEOUT).await {\n                            Ok(socket) => socket,\n                            Err(connect_err) => {\n                                let connect_message = format!(\"{:#}\", connect_err).to_ascii_lowercase();\n                                if [\"certificate\", \"signature\", \"invalid public key\", \"public key mismatch\", \"hostname mismatch\", \"unknown issuer\"]\n                                    .iter().any(|marker| connect_message.contains(marker))\n                                {\n                                    return Err(connect_err);\n                                }\n                                log::warn!(\"SanaDesk backup {} connection failed: {}\", candidate, connect_err);\n                                continue;\n                            }\n                        };\n                        match secure_tcp_required(&mut backup_socket, &key).await {\n                            Ok(()) => {\n                                rendezvous_server = candidate;\n                                socket = backup_socket;\n                                my_addr = socket.local_addr();\n                                exchanged = true;\n                                backup_secured = true;\n                                break;\n                            }\n                            Err(backup_err) => {\n                                let backup_message = format!(\"{:#}\", backup_err).to_ascii_lowercase();\n                                if [\n                                    \"certificate\", \"signature\", \"signature mismatch\", \"failed to verify\",\n                                    \"verification failed\", \"invalid signature\", \"invalid public key\",\n                                    \"public key does not match\", \"wrong their public length\",\n                                    \"invalid key exchange\", \"missing or invalid signed key exchange\",\n                                    \"key exchange version or public key does not match\",\n                                ]\n                                .iter()\n                                .any(|marker| backup_message.contains(marker))\n                                {\n                                    return Err(backup_err);\n                                }\n                                log::warn!(\"SanaDesk backup {} key exchange failed: {}\", candidate, backup_err);\n                            }\n                        }\n                    }\n                    if !backup_secured {\n                        webrtc_offerer = None;\n                        socket = connect_tcp(&*rendezvous_server, CONNECT_TIMEOUT).await?;\n                        my_addr = socket.local_addr();\n                    }\n                }\n            }\n        }\n        if !exchanged && legacy_secure {\n            if let Err(err) = secure_tcp(&mut socket, &key).await {\n                let message = format!(\"{:#}\", err).to_ascii_lowercase();\n                let security_failure = [\n                    \"certificate\", \"signature\", \"signature mismatch\", \"failed to verify\",\n                    \"verification failed\", \"invalid signature\", \"invalid public key\",\n                    \"public key does not match\", \"wrong their public length\",\n                    \"invalid key exchange\", \"missing or invalid signed key exchange\",\n                    \"key exchange version or public key does not match\",\n                ]\n                .iter()\n                .any(|marker| message.contains(marker));\n                if security_failure {\n                    return Err(err);\n                }\n                let mut recovered = false;\n                for candidate in servers.clone() {\n                    let candidate = check_port(candidate, RENDEZVOUS_PORT);\n                    if candidate.eq_ignore_ascii_case(&rendezvous_server) {\n                        continue;\n                    }\n                    let mut backup_socket = match connect_tcp(&*candidate, CONNECT_TIMEOUT).await {\n                        Ok(socket) => socket,\n                        Err(connect_err) => {\n                            log::warn!(\"SanaDesk backup {} connection failed: {}\", candidate, connect_err);\n                            continue;\n                        }\n                    };\n                    match secure_tcp(&mut backup_socket, &key).await {\n                        Ok(()) => {\n                            rendezvous_server = candidate;\n                            socket = backup_socket;\n                            my_addr = socket.local_addr();\n                            recovered = true;\n                            break;\n                        }\n                        Err(backup_err) => {\n                            let backup_message = format!(\"{:#}\", backup_err).to_ascii_lowercase();\n                            if [\n                                \"certificate\", \"signature\", \"signature mismatch\", \"failed to verify\",\n                                \"verification failed\", \"invalid signature\", \"invalid public key\",\n                                \"public key does not match\", \"wrong their public length\",\n                                \"invalid key exchange\", \"missing or invalid signed key exchange\",\n                                \"key exchange version or public key does not match\",\n                            ]\n                            .iter()\n                            .any(|marker| backup_message.contains(marker))\n                            {\n                                return Err(backup_err);\n                            }\n                            log::warn!(\"SanaDesk backup {} secure transport failed: {}\", candidate, backup_err);\n                        }\n                    }\n                }\n                if !recovered {\n                    return Err(anyhow!(\"Failed to secure rendezvous TCP on primary and backup: {}\", err));\n                }\n            }\n        }",
    "        if carries_offer {\n            match secure_tcp_required(&mut socket, &key).await {\n                Ok(()) => exchanged = true,\n                Err(err) => {\n                    let message = format!(\"{:#}\", err).to_ascii_lowercase();\n                    let security_failure = [\n                        \"certificate\", \"signature\", \"signature mismatch\", \"failed to verify\",\n                        \"verification failed\", \"invalid signature\", \"invalid public key\",\n                        \"public key does not match\", \"wrong their public length\",\n                        \"invalid key exchange\", \"missing or invalid signed key exchange\",\n                        \"key exchange version or public key does not match\",\n                    ]\n                    .iter()\n                    .any(|marker| message.contains(marker));\n                    if security_failure {\n                        return Err(err);\n                    }\n                    let mut backup_secured = false;\n                    for candidate in servers.clone() {\n                        let candidate = check_port(candidate, RENDEZVOUS_PORT);\n                        if candidate.eq_ignore_ascii_case(&rendezvous_server) {\n                            continue;\n                        }\n                        let mut backup_socket = match connect_tcp(&*candidate, CONNECT_TIMEOUT).await {\n                            Ok(socket) => socket,\n                            Err(connect_err) => {\n                                let connect_message = format!(\"{:#}\", connect_err).to_ascii_lowercase();\n                                if [\"certificate\", \"signature\", \"invalid public key\", \"public key mismatch\", \"hostname mismatch\", \"unknown issuer\"]\n                                    .iter().any(|marker| connect_message.contains(marker))\n                                {\n                                    return Err(connect_err);\n                                }\n                                log::warn!(\"SanaDesk backup {} connection failed: {}\", candidate, connect_err);\n                                continue;\n                            }\n                        };\n                        match secure_tcp_required(&mut backup_socket, &key).await {\n                            Ok(()) => {\n                                rendezvous_server = candidate;\n                                socket = backup_socket;\n                                my_addr = socket.local_addr();\n                                exchanged = true;\n                                backup_secured = true;\n                                break;\n                            }\n                            Err(backup_err) => {\n                                let backup_message = format!(\"{:#}\", backup_err).to_ascii_lowercase();\n                                if [\n                                    \"certificate\", \"signature\", \"signature mismatch\", \"failed to verify\",\n                                    \"verification failed\", \"invalid signature\", \"invalid public key\",\n                                    \"public key does not match\", \"wrong their public length\",\n                                    \"invalid key exchange\", \"missing or invalid signed key exchange\",\n                                    \"key exchange version or public key does not match\",\n                                ]\n                                .iter()\n                                .any(|marker| backup_message.contains(marker))\n                                {\n                                    return Err(backup_err);\n                                }\n                                log::warn!(\"SanaDesk backup {} key exchange failed: {}\", candidate, backup_err);\n                            }\n                        }\n                    }\n                    if !backup_secured {\n                        webrtc_offerer = None;\n                        socket = connect_tcp(&*rendezvous_server, CONNECT_TIMEOUT).await?;\n                        my_addr = socket.local_addr();\n                    }\n                }\n            }\n        }\n        if !exchanged && legacy_secure {\n            if let Err(err) = secure_tcp(&mut socket, &key).await {\n                let message = format!(\"{:#}\", err).to_ascii_lowercase();\n                let security_failure = [\n                    \"certificate\", \"signature\", \"signature mismatch\", \"failed to verify\",\n                    \"verification failed\", \"invalid signature\", \"invalid public key\",\n                    \"public key does not match\", \"wrong their public length\",\n                    \"invalid key exchange\", \"missing or invalid signed key exchange\",\n                    \"key exchange version or public key does not match\",\n                ]\n                .iter()\n                .any(|marker| message.contains(marker));\n                if security_failure {\n                    return Err(err);\n                }\n                let mut recovered = false;\n                for candidate in servers.clone() {\n                    let candidate = check_port(candidate, RENDEZVOUS_PORT);\n                    if candidate.eq_ignore_ascii_case(&rendezvous_server) {\n                        continue;\n                    }\n                    let mut backup_socket = match connect_tcp(&*candidate, CONNECT_TIMEOUT).await {\n                        Ok(socket) => socket,\n                        Err(connect_err) => {\n                            log::warn!(\"SanaDesk backup {} connection failed: {}\", candidate, connect_err);\n                            continue;\n                        }\n                    };\n                    match secure_tcp(&mut backup_socket, &key).await {\n                        Ok(()) => {\n                            rendezvous_server = candidate;\n                            socket = backup_socket;\n                            my_addr = socket.local_addr();\n                            recovered = true;\n                            break;\n                        }\n                        Err(backup_err) => {\n                            let backup_message = format!(\"{:#}\", backup_err).to_ascii_lowercase();\n                            if [\n                                \"certificate\", \"signature\", \"signature mismatch\", \"failed to verify\",\n                                \"verification failed\", \"invalid signature\", \"invalid public key\",\n                                \"public key does not match\", \"wrong their public length\",\n                                \"invalid key exchange\", \"missing or invalid signed key exchange\",\n                                \"key exchange version or public key does not match\",\n                            ]\n                            .iter()\n                            .any(|marker| backup_message.contains(marker))\n                            {\n                                return Err(backup_err);\n                            }\n                            log::warn!(\"SanaDesk backup {} secure transport failed: {}\", candidate, backup_err);\n                        }\n                    }\n                }\n                if !recovered {\n                    return Err(anyhow!(\"Failed to secure rendezvous TCP on primary and backup: {}\", err));\n                }\n            }\n        }\n        if udp_endpoint != rendezvous_server\n            && crate::get_udp_punch_enabled()\n            && !interface.is_force_relay()\n        {\n            if let Some(old_task) = stop_udp_tx.take() {\n                let _ = old_task.send(());\n            }\n            match new_direct_udp_for_unverified(&rendezvous_server).await {\n                Ok((udp_socket, addr)) => {\n                    let udp_port = Arc::new(Mutex::new(0));\n                    let udp_port_task = udp_port.clone();\n                    let socket_task = udp_socket.clone();\n                    let (new_stop_tx, new_stop_rx) = oneshot::channel::<()>();\n                    tokio::spawn(async move {\n                        allow_err!(test_udp_uat(socket_task, vec![addr], udp_port_task, new_stop_rx).await);\n                    });\n                    udp = (Some(udp_socket), Some(udp_port));\n                    stop_udp_tx = Some(new_stop_tx);\n                    udp_nat_wait_from = Instant::now();\n                    udp_endpoint = rendezvous_server.clone();\n                }\n                Err(err) => {\n                    log::warn!(\"UDP NAT probe could not follow selected endpoint {}: {}\", rendezvous_server, err);\n                    udp = (None, None);\n                    stop_udp_tx = None;\n                    udp_endpoint = rendezvous_server.clone();\n                }\n            }\n        }"
)

# UDP NAT is an independent service path. Probe the primary domain first and,
# after a short grace, the fixed IP backup from the same socket. The returned
# mapping always belongs to the socket later used for UDP punching.
patch_once(
    client_rel,
    '''            if let Ok((socket, addr)) = new_direct_udp_for_unverified(&rendezvous_server).await {
                let udp_port = Arc::new(Mutex::new(0));
                let up_cloned = udp_port.clone();
                let socket_cloned = socket.clone();
                let func = async move {
                    allow_err!(test_udp_uat(socket_cloned, addr, up_cloned, stop_udp_rx).await);
                };
                tokio::spawn(func);
                (Some(socket), Some(udp_port))''',
    '''            if let Ok((socket, addr)) = new_direct_udp_for_unverified(&rendezvous_server).await {
                let udp_port = Arc::new(Mutex::new(0));
                let up_cloned = udp_port.clone();
                let socket_cloned = socket.clone();
                let mut server_addrs = vec![addr];
                if rendezvous_server.eq_ignore_ascii_case("9950.sanacosoft.ir:9950")
                    && socket.local_addr().map(|local| local.is_ipv4()).unwrap_or(false)
                {
                    if let Ok(backup_ip) = "{BACKUP_HOST}".parse::<std::net::Ipv4Addr>() {
                        let udp_ip_backup = SocketAddr::from((backup_ip, 9950));
                        if !server_addrs.contains(&udp_ip_backup) {
                            server_addrs.push(udp_ip_backup);
                        }
                    }
                }
                let func = async move {
                    allow_err!(test_udp_uat(socket_cloned, server_addrs, up_cloned, stop_udp_rx).await);
                };
                tokio::spawn(func);
                (Some(socket), Some(udp_port))'''.replace("{BACKUP_HOST}", BACKUP_HOST),
)
patch_once(
    client_rel,
    '''                    tokio::spawn(async move {
                        allow_err!(test_udp_uat(socket_task, addr, udp_port_task, new_stop_rx).await);
                    });''',
    '''                    tokio::spawn(async move {
                        allow_err!(test_udp_uat(socket_task, vec![addr], udp_port_task, new_stop_rx).await);
                    });''',
)
patch_once(
    client_rel,
    '''async fn test_udp_uat(
    udp_socket: Arc<UdpSocket>,
    server_addr: SocketAddr,
    udp_port: Arc<Mutex<u16>>,
    mut stop_udp_rx: oneshot::Receiver<()>,
) -> ResultType<()> {''',
    '''async fn test_udp_uat(
    udp_socket: Arc<UdpSocket>,
    server_addrs: Vec<SocketAddr>,
    udp_port: Arc<Mutex<u16>>,
    mut stop_udp_rx: oneshot::Receiver<()>,
) -> ResultType<()> {''',
)
patch_once(
    client_rel,
    '''    // Send initial burst to improve reliability
    let data = msg_out.write_to_bytes()?;
    for _ in 0..2 {
        if let Err(e) = udp_socket.send_to(&data, server_addr).await {
            log::warn!("Failed to send initial UDP NAT test packet: {}", e);
        } else {
            packets_sent += 1;
        }
    }
    let mut last_send_time = Instant::now();
    let mut buf = [0u8; 1500];''',
    '''    // The primary domain gets the first burst. The backup is added only
    // after a short primary-only interval; both use this same bound socket.
    let Some(primary_addr) = server_addrs.first().copied() else {
        return Err(anyhow!("UDP NAT test has no rendezvous endpoint"));
    };
    let mut backup_started = server_addrs.len() <= 1;
    let data = msg_out.write_to_bytes()?;
    for _ in 0..2 {
        if let Err(e) = udp_socket.send_to(&data, primary_addr).await {
            log::warn!("Failed to send initial UDP NAT test packet to {}: {}", primary_addr, e);
        } else {
            packets_sent += 1;
        }
    }
    let mut last_send_time = Instant::now();
    let mut buf = [0u8; 1500];''',
)
patch_once(
    client_rel,
    '''                    if elapsed >= retry_interval {
                        // Send single packet (not double) to reduce network load
                        if let Err(e) = udp_socket.send_to(&data, server_addr).await {
                            log::warn!("Failed to send UDP NAT test retry packet: {}", e);
                        } else {
                            packets_sent += 1;
                        }

                        // Exponentially increase interval to reduce network pressure
                        retry_interval = std::cmp::min(
                            Duration::from_millis((retry_interval.as_millis() as f64 * 1.5) as u64),
                            MAX_INTERVAL
                        );
                        last_send_time = Instant::now();
                    }''',
    '''                    if elapsed >= retry_interval {
                        if !backup_started && server_addrs.len() > 1 && start.elapsed() >= Duration::from_millis(60) {
                            backup_started = true;
                            log::info!("SanaDesk primary UDP endpoint {} has not answered; probing configured UDP backup {}", primary_addr, server_addrs.get(1).map(|addr| addr.to_string()).unwrap_or_else(|| "not configured".to_owned()));
                        }
                        // Preserve primary-first ordering, then retry both destinations
                        // after the IP backup has been activated.
                        let targets = if backup_started {
                            server_addrs.as_slice()
                        } else {
                            &server_addrs[..1]
                        };
                        for server_addr in targets {
                            if let Err(e) = udp_socket.send_to(&data, *server_addr).await {
                                log::warn!("Failed to send UDP NAT test retry packet to {}: {}", server_addr, e);
                            } else {
                                packets_sent += 1;
                            }
                        }

                        retry_interval = std::cmp::min(
                            Duration::from_millis((retry_interval.as_millis() as f64 * 1.5) as u64),
                            MAX_INTERVAL
                        );
                        last_send_time = Instant::now();
                    }''',
)
patch_once(
    client_rel,
    '''            res = udp_socket.recv(&mut buf[..]) => {
                match res {
                    Ok(n) => {
                        match RendezvousMessage::parse_from_bytes(&buf[0..n]) {
                            Ok(msg_in) => {
                                if let Some(rendezvous_message::Union::TestNatResponse(response)) = msg_in.union {
                                    *udp_port.lock().unwrap() = response.port as u16;
                                    break;
                                }
                            }''',
    '''            res = udp_socket.recv_from(&mut buf[..]) => {
                match res {
                    Ok((n, source_addr)) => {
                        if !server_addrs.contains(&source_addr) {
                            log::debug!("Ignoring UDP NAT response from unexpected endpoint {}", source_addr);
                            continue;
                        }
                        match RendezvousMessage::parse_from_bytes(&buf[0..n]) {
                            Ok(msg_in) => {
                                if let Some(rendezvous_message::Union::TestNatResponse(response)) = msg_in.union {
                                    *udp_port.lock().unwrap() = response.port as u16;
                                    log::debug!("UDP NAT mapping confirmed by {}", source_addr);
                                    break;
                                }
                            }''',
)
patch_once(
    client_rel,
    '''        server_addr,
        start.elapsed(),''',
    '''        server_addrs,
        start.elapsed(),''',
)


# A certificate/identity error is not an endpoint outage. In particular, never
# fall back from a failed WSS certificate check to the plain-WS IP listener.
patch_once(
    client_rel,
    '''        if socket.is_err() && !servers.is_empty() {
            log::info!("try the other servers: {:?}", servers);
            for server in servers {
                let server = check_port(server, RENDEZVOUS_PORT);
                socket = connect_tcp(&*server, CONNECT_TIMEOUT).await;
                if socket.is_ok() {
                    rendezvous_server = server;
                    break;
                }
            }
            crate::refresh_rendezvous_server();
        } else if !contained {
            crate::refresh_rendezvous_server();
        }''',
    '''        let primary_error_is_security = socket
            .as_ref()
            .err()
            .map(|err| {
                let message = format!("{:#}", err).to_ascii_lowercase();
                [
                    "certificate", "signature verification", "signature mismatch", "failed to verify",
                    "invalid signature", "invalid public key", "public key does not match",
                    "wrong their public length", "invalid key exchange", "missing or invalid signed key exchange",
                    "public key mismatch", "key mismatch", "hostname mismatch", "unknown issuer",
                    "license mismatch", "licence mismatch",
                ]
                .iter()
                .any(|marker| message.contains(marker))
            })
            .unwrap_or(false);
        if socket.is_err() && !servers.is_empty() && !primary_error_is_security {
            log::info!("Primary rendezvous transport failed; trying configured backups: {:?}", servers);
            for server in servers.clone() {
                let server = check_port(server, RENDEZVOUS_PORT);
                socket = connect_tcp(&*server, CONNECT_TIMEOUT).await;
                if socket.is_ok() {
                    rendezvous_server = server;
                    break;
                }
            }
            crate::refresh_rendezvous_server();
        } else if primary_error_is_security {
            log::error!("Refusing to downgrade the rendezvous transport after a certificate/key verification failure");
        } else if !contained {
            crate::refresh_rendezvous_server();
        }''',
)
patch_once(
    client_rel,
    '''                Err(err) => {
                    last_transport_error = Some(format!("{}: {}", endpoint, err));
                    continue;
                }
            };''',
    '''                Err(err) => {
                    let message = format!("{:#}", err).to_ascii_lowercase();
                    if [
                        "certificate", "signature verification", "public key mismatch",
                        "key mismatch", "hostname mismatch", "unknown issuer",
                    ]
                    .iter()
                    .any(|marker| message.contains(marker))
                    {
                        bail!("Refusing rendezvous IP fallback after a TLS/key verification failure: {}", err);
                    }
                    last_transport_error = Some(format!("{}: {}", endpoint, err));
                    continue;
                }
            };''',
)
patch_once(
    client_rel,
    '''                Err(err) => {
                    log::warn!("Relay endpoint {} failed: {}", endpoint, err);
                    last_error = Some(err);
                    continue;
                }
            };''',
    '''                Err(err) => {
                    let message = format!("{:#}", err).to_ascii_lowercase();
                    if [
                        "certificate", "signature verification", "public key mismatch",
                        "key mismatch", "hostname mismatch", "unknown issuer",
                    ]
                    .iter()
                    .any(|marker| message.contains(marker))
                    {
                        return Err(anyhow!(
                            "Refusing to downgrade relay WebSocket TLS after certificate/key verification failure: {}",
                            err
                        ));
                    }
                    log::warn!("Relay endpoint {} failed: {}", endpoint, err);
                    last_error = Some(err);
                    continue;
                }
            };''',
)
# WebSocket services are on distinct SanaDesk subdomains. Map the TCP service
# hostname to its matching TLS WebSocket hostname, retaining IP:port fallback.
ws_rel = "libs/hbb_common/src/websocket.rs"
patch_once(
    ws_rel,
    '''    let (address, is_domain) = if crate::is_ip_str(endpoint) {
        (format!("{}:{}", endpoint_host, dst_port), false)
    } else {
        let domain_path = if relay { "/ws/relay" } else { "/ws/id" };
        let port = websocket_port(&endpoint_host, &relay_server)
            .map(|port| format!(":{}", port))
            .unwrap_or_default();
        (format!("{}{}{}", endpoint_host, port, domain_path), true)
    };
    let protocol = if is_domain {
        let api_server = Config::get_option("api-server");
        if api_server.starts_with("https") {
            "wss"
        } else {
            "ws"
        }
    } else {
        "ws"
    };''',
    '''    let (address, is_domain, sanadesk_tls_endpoint) = if crate::is_ip_str(endpoint) {
        (format!("{}:{}", endpoint_host, dst_port), false, false)
    } else {
        let (ws_host, domain_path, sanadesk_tls_endpoint) =
            if endpoint_host.eq_ignore_ascii_case("9950.sanacosoft.ir")
                || endpoint_host.eq_ignore_ascii_case("9949.sanacosoft.ir")
            {
                ("9952.sanacosoft.ir", "/ws/id", true)
            } else if endpoint_host.eq_ignore_ascii_case("9951.sanacosoft.ir") {
                ("9953.sanacosoft.ir", "/ws/relay", true)
            } else {
                (
                    endpoint_host.as_str(),
                    if relay { "/ws/relay" } else { "/ws/id" },
                    false,
                )
            };
        // SanaDesk's service-specific TLS hostnames terminate on the standard
        // HTTPS port. The IP backup uses the native WebSocket listener port.
        let port = if sanadesk_tls_endpoint {
            String::new()
        } else {
            websocket_port(&endpoint_host, &relay_server)
                .map(|port| format!(":{}", port))
                .unwrap_or_default()
        };
        (
            format!("{}{}{}", ws_host, port, domain_path),
            true,
            sanadesk_tls_endpoint,
        )
    };
    let protocol = if sanadesk_tls_endpoint {
        "wss"
    } else if is_domain {
        let api_server = Config::get_option("api-server");
        if api_server.starts_with("https") {
            "wss"
        } else {
            "ws"
        }
    } else {
        "ws"
    };''',
)

# On SanaDesk's dedicated WSS hostnames, force certificate verification even
# when the profile contains an old "accept invalid cert" cache entry. For other
# non-SanaDesk WebSocket endpoints, preserve upstream behavior.
patch_once(
    ws_rel,
    """        let danger_accept_invalid_cert = get_cached_tls_accept_invalid_cert(&url);
        Self::try_connect(""",
    """        let sanadesk_tls_endpoint = url.starts_with("wss://9952.sanacosoft.ir/")
            || url.starts_with("wss://9953.sanacosoft.ir/");
        let danger_accept_invalid_cert = if sanadesk_tls_endpoint {
            Some(false)
        } else {
            get_cached_tls_accept_invalid_cert(&url)
        };
        Self::try_connect(""",
)

# Static contracts: fail before Cargo if one route or failover hook is absent.
mediator = (root / mediator_rel).read_text(encoding="utf-8")
common = (root / common_rel).read_text(encoding="utf-8")
client = (root / client_rel).read_text(encoding="utf-8")
websocket = (root / ws_rel).read_text(encoding="utf-8")
checks = (
    (mediator, "Trying SanaDesk rendezvous endpoint in configured priority order", "sequential primary-first mediator loop missing"),
    (mediator, "MAX_ENDPOINT_FAILS: i64 = 8", "UDP no-response failover threshold missing"),
    (mediator, "did not answer {} consecutive UDP registrations", "UDP outage does not trigger endpoint failover"),
    (mediator, "non_transport_failure", "cryptographic/authentication failures are not separated from transport failover"),
    (common, "9949.sanacosoft.ir:9949", "NAT TCP service-specific hostname missing"),
    (common, "endpoint_pairs", "NAT TCP probes do not walk primary/backup endpoint pairs"),
    (common, "if socket_client::check_port(&a, config::RENDEZVOUS_PORT)", "latency cache can override the SanaDesk primary domain"),
    (common, "return (a, b, true);", "primary-first endpoint priority is not enforced"),
    (common, "NAT TCP probe to {} failed", "NAT TCP fallback error path missing"),
    (client, "Relay endpoint {} failed", "relay connection does not have fallback"),
    (client, "rendezvous_candidates", "relay request does not retry rendezvous endpoints"),
    (client, "secure handshake:", "rendezvous secure-handshake transport errors are not retried on backup"),
    (client, "backup_secured", "secure TCP handshake errors do not try a backup endpoint"),
    (client, "udp_endpoint != rendezvous_server", "UDP NAT is not rebound after final secure endpoint selection"),
    (client, "has_sanadesk_primary", "cached relay endpoint can bypass the SanaDesk primary domain"),
    (client, "Refusing to downgrade the rendezvous transport", "rendezvous TLS/key verification can silently downgrade to IP transport"),
    (client, "Refusing to downgrade relay WebSocket TLS", "relay TLS/key verification can silently downgrade to IP transport"),
    (client, "UDP NAT probe could not follow the selected rendezvous backup", "UDP probe is not rebound after ID endpoint failover"),
    (client, "probing configured UDP backup", "UDP NAT probe does not independently test the configured backup"),
    (client, "parse::<std::net::Ipv4Addr>()", "UDP NAT fallback must use the configured backup host when it is an IPv4 address"),
    (client, "parse::<std::net::Ipv4Addr>()", "UDP NAT IP fallback must derive from the configured backup host"),
    (client, "recv_from(&mut buf[..])", "UDP NAT responses are not associated with their actual remote endpoint"),
    (websocket, "9952.sanacosoft.ir", "WebSocket ID service hostname mapping missing"),
    (websocket, "9953.sanacosoft.ir", "WebSocket relay service hostname mapping missing"),
    (websocket, "sanadesk_tls_endpoint", "service-specific TLS WebSocket scheme is not enforced"),
    (websocket, "Some(false)", "SanaDesk WSS hostnames must never accept invalid TLS certificates"),
    (websocket, "wss://9952.sanacosoft.ir/", "ID WebSocket certificate verification override is missing"),
    (websocket, "wss://9953.sanacosoft.ir/", "Relay WebSocket certificate verification override is missing"),
)
missing = [message for source, needle, message in checks if needle not in source]
if missing:
    raise SystemExit("ERROR: SanaDesk endpoint failover validation failed: " + "; ".join(missing))

if "[37, 255, 254, 139]" in client:
    raise SystemExit("ERROR: fixed legacy IPv4 NAT fallback remains in failover client")

# Keep the patch version pinned to the reviewed client and submodule revisions.
print("SUCCESS: SanaDesk domain-first/IP-backup endpoint patch validated.")
print(" - Rendezvous TCP/UDP uses the primary domain and then the configured IP backup.")
print(" - UDP silence triggers sequential failover rather than a permanently-open dead socket.")
print(" - NAT TCP uses 9949.sanacosoft.ir:9949, with 9950 service kept separate.")
print(" - Relay requests and relay TCP connections try the IP backup after transport failures.")
print(" - WebSocket ID/Relay use their dedicated TLS hostnames; IP fallback uses ports 9952/9953.")
print(" - Peer/authentication refusals and custom peer relay destinations are not redirected.")
