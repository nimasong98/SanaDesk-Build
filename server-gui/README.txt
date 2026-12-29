SanaDesk Server - Upstream Tauri Desktop UI (Windows x64)
===========================================================

INSTALLABLE SERVER
-------------------
Run SanaDesk-Server-Setup-x64.exe as Administrator. Setup installs the
original SanaDesk Tauri desktop application and then registers and starts
SanaDesk-Relay followed by SanaDesk-ID as Automatic Windows services.
The Services page can repair, start, stop, restart or remove those services.

The installer never ships a private key and never creates a replacement
root identity. Before installing the SanaDesk-ID service, the permanent server
directory must already contain the existing id_ed25519 and id_ed25519.pub pair.
The public key must match the key pinned into the SanaDesk clients. If either
file is missing, or the pair does not match, service installation is stopped.
Restore the original key pair from a secure backup; do not generate a new root
key for an existing client population.

SanaDesk uses exactly these two files as its permanent server identity:
  id_ed25519      private Ed25519 root key
  id_ed25519.pub  matching public key pinned in the clients

The ID service reads the existing private key directly, derives its public
key and checks it against id_ed25519.pub and the public key embedded in the
clients. It refuses to start if a file is missing, malformed or mismatched.
It never generates a replacement key. The root key is the sole signing
identity for ordinary ID-server protocol messages.

To move the server to another Windows machine, copy the same two files into
the new permanent server folder before installing the services. The physical
machine, installation path, IP address and peer database do not determine
the SanaDesk server identity. Keep a secure offline backup of both files.
Never upload id_ed25519 to GitHub or include it in any client/server package.

Device IDs are computed by the ID server from each client's persistent public
key, so a new server with an empty database can issue the same ID again.
Clients migrating from the previous random/database-backed ID allocator will
receive a new 16-character ID on first registration; old numeric IDs cannot
be reconstructed from the two server key files. Saved peer/address-book
entries referring to those old IDs may need a one-time update. After that
migration, IDs remain stable as long as each client keeps its own key pair.

Uninstall stops/removes the Windows services and leaves the two root-key
files, peer database and .env settings in place. The peer database may hold
other metadata, but it is not required to reproduce deterministic device IDs.
A lost or compromised root private key cannot be recovered automatically;
restore the original backup or coordinate a new pinned key with updated
clients before returning the server to service.

This package builds the original desktop application from the upstream
RustDesk Server Tauri source, at the exact pinned revision used by SanaDesk.
The app remains a Tauri desktop application with the upstream system-tray
behavior and is extended with the requested SanaDesk management pages.
It is NOT the separately-created WinForms manager.

The installer also includes Microsoft's small, Authenticode-verified x64
WebView2 bootstrapper. If the Evergreen WebView2 Runtime is missing, Setup
installs it silently before launching the desktop application. Internet access
to Microsoft's WebView2 download endpoints is required only for this step.

User interface
--------------
Overview
  - Live SanaDesk-ID and SanaDesk-Relay Windows service state.
  - Automatic/manual startup configuration.
  - Listening-port count and Relay endpoint summary.
  - Start, stop and restart controls for either or both services.

Services
  - Install or repair both Windows service registrations.
  - Uninstall service registrations without deleting executables, logs or keys.
  - Start, stop and restart ID and Relay separately or together.
  - Services are Automatic; ID is configured to start after Relay.
  - NSSM restarts a service process after an unexpected exit.

Network
  - Live TCP and UDP listener checks from Windows netstat output.
  - TCP/UDP 9950, TCP 9951, TCP 9952, TCP 9953 and TCP 9949.
  - Shows status and bound local address for every configured port.
  - Local listening is not a test of firewall/router reachability.

Logs
  - Normal output and error streams for SanaDesk-ID and SanaDesk-Relay.
  - Reads the latest 600 log lines.
  - Automatic scroll can be switched on/off.
  - Opens the logs directory in Explorer.

Settings
  - View/change the Relay host; port 9951 is applied automatically.
  - Saving changes the SanaDesk-ID NSSM parameters and restarts ID when running.
  - Display the permanent root public key from id_ed25519.pub (the only server identity key pinned in clients). The private key is never displayed.
  - Edit the root .env configuration and restart running server services after save.
  - The private key is never displayed or regenerated.

System tray
-----------
Closing the application window hides it in the system tray; it does not stop
the background Windows services. Tray menus continue to offer Start, Stop,
Restart, log selection and .env configuration access.

Package contents
----------------
SanaDesk-Server.exe       SanaDesk-branded upstream Tauri desktop application
bin\SanaDesk-ID.exe       SanaDesk ID / rendezvous server
bin\SanaDesk-Relay.exe    SanaDesk relay server
service\nssm.exe          Pinned x64 NSSM Windows service wrapper
service\run.cmd           SanaDesk service registration script
service\install-services.cmd   Installs/starts both Windows services
service\uninstall-services.cmd Stops/removes both Windows services
logs\                     Service output/error logs
SanaDesk-Icon.png         SanaDesk brand artwork
prerequisites\MicrosoftEdgeWebView2Setup.exe
                          Microsoft-signed x64 WebView2 bootstrapper
LICENSE                   Upstream server license
SHA256.txt                SHA256 checksums for package files

The package does not contain id_ed25519, id_ed25519.pub or .env.
Place the original two-file key pair in the permanent server folder yourself.
The installer preserves existing key files, database and environment
configuration. The ID service restricts access to the private key for
Windows SYSTEM and local Administrators.

Manual ZIP installation / upgrade in an existing SanaDesk server folder
--------------------------------------------------------
1. Stop the old SanaDesk-ID service and securely back up id_ed25519 and
   id_ed25519.pub. Back up .env and db_v2.sqlite3 separately if you need to
   preserve server settings or existing peer metadata. Confirm that
   id_ed25519.pub equals the public key pinned in clients. Never replace the
   root key pair when upgrading an existing deployment.
   When upgrading clients from the old database-backed allocator, expect a
   one-time change to each device's ID; update saved peer/address-book entries
   where required. The new IDs are stable after first registration.
   If WebView2 is not installed, run
   prerequisites\MicrosoftEdgeWebView2Setup.exe /silent /install first.
2. Extract this ZIP into the existing permanent server directory (for example
   D:\Rust). Replace the SanaDesk server executable, bin and service files.
   Do NOT delete or overwrite the key files or .env.
3. Run SanaDesk-Server.exe as Administrator and approve UAC.
4. On the Services page choose Install / Repair. The old SanaDesk service
   registrations are replaced with new registrations pointing to bin\.
   Relay is installed/started first; ID is installed/started second.
5. Check Overview and Network. Confirm both service cards show RUNNING and
   the required ports show LISTENING.
6. Close the window; the manager stays in the system tray and the services
   continue independently. To reopen it, click the SanaDesk icon in the
   notification area (including the hidden-icons overflow).

Requirements
------------
- Windows x64.
- Microsoft Edge WebView2 Runtime. The graphical installer checks for it and
  installs it when absent using the bundled Microsoft x64 bootstrapper.
  An internet connection to Microsoft download endpoints is needed if missing.
- Run elevated (the upstream Tauri app manifest requests Administrator).
- Windows Server 2019 is a supported WebView2 host OS.
- Keep this directory in a permanent location after services are installed.

Test defaults
-------------
Test server endpoint: 37.255.254.139
ID / rendezvous: TCP+UDP 9950
Relay:             TCP 9951
WebSocket ID:      TCP 9952
WebSocket Relay:   TCP 9953
NAT test:          TCP 9949

Change the Relay host in Settings when the endpoint changes. The key pair is
not tied to the IP address and is not modified when the host changes.

Security and distribution
-------------------------
The GUI shows only id_ed25519.pub. Never upload or distribute id_ed25519.
The portable package does not configure Windows Firewall automatically.
Confirm inbound rules and external NAT/port forwarding separately.
Server source is AGPL-3.0; retain LICENSE and provide corresponding modified
source when distributing the binaries.
