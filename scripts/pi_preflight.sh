#!/usr/bin/env bash
# Read-only checks for this project's pinned Pi 4 capture profile.
set -euo pipefail
failures=0
warn() { printf 'CHECK: %s\n' "$*"; }
fail() { printf 'FAIL: %s\n' "$*"; failures=$((failures + 1)); }
ok() { printf 'OK: %s\n' "$*"; }

if [[ $(uname -s) != Linux ]]; then
  printf 'Run this script on the Raspberry Pi, not on Windows.\n' >&2
  exit 1
fi
model=$(tr -d '\0' </proc/device-tree/model 2>/dev/null || true)
[[ "$model" == *"Raspberry Pi 4 Model B"* ]] && ok "$model" || fail "Expected Raspberry Pi 4 Model B; found: ${model:-unknown}"
kernel=$(uname -r)
[[ "$kernel" == "5.10.92-v7l+" ]] && ok "Kernel $kernel" || fail "Pinned binary profile requires 5.10.92-v7l+; found $kernel. Do not install mismatched modules."
architecture=$(getconf LONG_BIT)
[[ "$architecture" == 32 ]] && ok '32-bit userland' || fail "Expected 32-bit armhf userland; found $architecture-bit"
if [[ -r /etc/os-release ]]; then
  # Read display fields without executing the file.
  grep -E '^(PRETTY_NAME|VERSION_CODENAME)=' /etc/os-release || true
fi
for command in ip iw tcpdump nexutil makecsiparams python3; do
  if command -v "$command" >/dev/null 2>&1; then ok "$command found"; else fail "$command is missing"; fi
done
if command -v python3 >/dev/null 2>&1; then
  if python3 -c 'import sys; print("Python",sys.version.split()[0]); sys.exit(sys.version_info < (3,9))'; then
    ok 'Python is at least 3.9'
  else
    fail 'Use the documented Bullseye image with Python 3.9 for the app; Buster Python 3.7 is not this profile.'
  fi
fi
if command -v ip >/dev/null 2>&1; then
  ip -brief address
  ip route show default
  if ip link show eth0 2>/dev/null | grep -q LOWER_UP; then ok 'Ethernet carrier detected'; else fail 'Connect Pi Ethernet before configuring wlan0 for CSI.'; fi
  if ip link show wlan0 >/dev/null 2>&1; then ok 'wlan0 exists'; else fail 'Built-in wlan0 interface missing'; fi
fi
if command -v modinfo >/dev/null 2>&1; then
  modinfo -F filename brcmfmac || true
  modinfo -F vermagic brcmfmac || true
fi
if command -v nexutil >/dev/null 2>&1; then
  warn 'A nexutil binary alone does not prove patched firmware is active. Run the capture acceptance test in docs/HARDWARE_SETUP.md.'
fi
if pgrep -af wpa_supplicant >/dev/null 2>&1; then
  warn 'wpa_supplicant is running. Ensure it does not manage wlan0 before capture.'
fi
printf '\nPreflight failures: %d\n' "$failures"
printf 'This check does not transmit, install firmware, or change network settings.\n'
(( failures == 0 ))
