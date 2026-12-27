SanaDesk Server - Upstream Tauri Desktop UI (Windows x64)
===========================================================

INSTALLABLE SERVER
-------------------
Run SanaDesk-Server-Setup-x64.exe as Administrator. Setup installs the
original SanaDesk Tauri desktop application and then registers and starts
SanaDesk-Relay followed by SanaDesk-ID as Automatic Windows services.
The Services page can repair, start, stop, restart or remove those services.

The installer does not ship a private key. On first service startup, the
server creates its own key pair in the permanent server directory. Uninstall
stops/removes the Windows services and leaves generated keys and .env settings
in place to preserve the server identity and configuration.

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
  - Display the current public key from id_ed25519.pub.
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

The package does not contain id_ed25519, id_ed25519.pub or .env. Existing
server keys and environment configuration are preserved on extraction.

Manual ZIP installation / upgrade in an existing SanaDesk server folder
--------------------------------------------------------
1. Keep a backup of id_ed25519, id_ed25519.pub and .env.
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
Test server endpoint: sanadesk.sanacosoft.com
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
