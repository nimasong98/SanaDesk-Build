@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0.."
if not exist "id_ed25519" (
  echo ERROR: Existing SanaDesk root private key id_ed25519 is missing.
  echo Restore the current server key pair before installing services.
  pause
  exit /b 11
)
if not exist "id_ed25519.pub" (
  echo ERROR: Existing SanaDesk root public key id_ed25519.pub is missing.
  pause
  exit /b 12
)
set "EXPECTED_ROOT_KEY=szSFCIbNPOTva22j1162DKbvJjk1kRiWMq4U3jBhKNU="
set "ACTUAL_ROOT_KEY="
for /f "usebackq delims=" %%K in ("id_ed25519.pub") do if not defined ACTUAL_ROOT_KEY set "ACTUAL_ROOT_KEY=%%K"
if not "!ACTUAL_ROOT_KEY!"=="!EXPECTED_ROOT_KEY!" (
  echo ERROR: Server root public key does not match the key embedded in SanaDesk clients.
  echo Services were not installed.
  pause
  exit /b 13
)
rem Verify the private key derives the pinned public key before touching services.
"bin\SanaDesk-ID.exe" --sanadesk-key-check=verify
if errorlevel 1 (
  echo ERROR: SanaDesk root-key pair validation failed.
  echo Existing service registrations have not been changed.
  pause
  exit /b 14
)
if not exist "logs" mkdir "logs"
if not exist "service\nssm.exe" exit /b 10

for %%S in (SanaDesk-ID SanaDesk-Relay) do (
  "service\nssm.exe" stop %%S >nul 2>nul
  "service\nssm.exe" remove %%S confirm >nul 2>nul
)

call "service\run.cmd" SanaDesk-Relay
if errorlevel 1 (
  >>"logs\install-services.err" echo Failed to install or start SanaDesk-Relay.
  exit /b 21
)

call "service\run.cmd" SanaDesk-ID
if errorlevel 1 (
  >>"logs\install-services.err" echo Failed to install or start SanaDesk-ID.
  "service\nssm.exe" stop SanaDesk-Relay >nul 2>nul
  "service\nssm.exe" remove SanaDesk-Relay confirm >nul 2>nul
  exit /b 22
)
exit /b 0
