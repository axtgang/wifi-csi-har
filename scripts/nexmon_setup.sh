#!/usr/bin/env bash
# Configure already-installed Nexmon on the documented Pi 4 image.
# Does not download/install firmware, edit files, or grant persistent privileges.
set -euo pipefail
channel=6
mac=''
interface=wlan0
monitor=mon0
dry_run=0
frame_type=espnow
usage() {
  printf '%s\n' 'Usage: sudo bash scripts/nexmon_setup.sh --mac AA:BB:CC:DD:EE:FF [--channel 6] [--interface wlan0] [--frame-type espnow|qos|any] [--dry-run]'
}
while (( $# )); do
  case "$1" in
    --mac|--channel|--interface|--frame-type)
      (( $# >= 2 )) || { usage >&2; exit 2; }
      case "$1" in --mac) mac=$2;; --channel) channel=$2;; --interface) interface=$2;; --frame-type) frame_type=$2;; esac
      shift 2;;
    --dry-run) dry_run=1; shift;;
    -h|--help) usage; exit 0;;
    *) usage >&2; exit 2;;
  esac
done
[[ "$mac" =~ ^([[:xdigit:]]{2}:){5}[[:xdigit:]]{2}$ ]] || { printf 'Supply the selected transmitter MAC (ESP32 STA, laptop Wi-Fi MAC or hotspot BSSID).\n' >&2; exit 2; }
[[ "$channel" =~ ^([1-9]|1[01])$ ]] || { printf 'This profile supports channels 1-11; choose an allowed local channel.\n' >&2; exit 2; }
[[ "$interface" =~ ^[a-zA-Z0-9_-]+$ ]] || { printf 'Invalid interface name.\n' >&2; exit 2; }
byte_filter=()
case "$frame_type" in
  espnow) byte_filter=(-b 0xd0); frame_description='ESP-NOW action frames (0xd0)';;
  qos) byte_filter=(-b 0x88); frame_description='QoS data frames (0x88)';;
  any) frame_description='all frame types from the selected transmitter (diagnostic pilot)';;
  *) printf 'Frame type must be espnow, qos or any.\n' >&2; exit 2;;
esac
if (( dry_run )); then
  printf 'Dry run: channel=%s/20, MAC=%s, interface=%s, monitor=%s, core=1, stream=1, filter=%s\n' "$channel" "$mac" "$interface" "$monitor" "$frame_description"
  printf 'Commands will bring up the Wi-Fi interface, set CSI parameters, and create/enable mon0. No changes made.\n'
  exit 0
fi
(( EUID == 0 )) || { printf 'Run with sudo on the Pi after preflight succeeds.\n' >&2; exit 1; }
[[ $(uname -r) == '5.10.92-v7l+' ]] || { printf 'This script targets the pinned 5.10.92-v7l+ Pi 4 binary profile. See hardware guide.\n' >&2; exit 1; }
model=$(tr -d '\0' </proc/device-tree/model 2>/dev/null || true)
[[ "$model" == *'Raspberry Pi 4 Model B'* ]] || { printf 'Expected Raspberry Pi 4 Model B.\n' >&2; exit 1; }
for command in makecsiparams nexutil ip iw; do
  command -v "$command" >/dev/null || { printf 'Missing: %s\n' "$command" >&2; exit 1; }
done
driver_path=$(readlink -f "/sys/class/net/${interface}/device/driver" || true)
[[ ${driver_path##*/} == brcmfmac ]] || { printf 'Expected built-in brcmfmac receiver on %s.\n' "$interface" >&2; exit 1; }
[[ -r /lib/firmware/brcm/brcmfmac43455-sdio.bin ]] || { printf 'Expected BCM43455 firmware file is missing.\n' >&2; exit 1; }
ip link show eth0 | grep -q LOWER_UP || { printf 'Connect Ethernet first; built-in Wi-Fi is reserved for capture.\n' >&2; exit 1; }
if [[ -n ${SSH_CONNECTION:-} ]]; then
  ssh_client=${SSH_CONNECTION%% *}
  if ip route get "$ssh_client" | grep -q "dev $interface "; then
    printf 'This SSH connection uses %s. Reconnect using the Pi Ethernet IP first.\n' "$interface" >&2
    exit 1
  fi
fi
if command -v wpa_cli >/dev/null && wpa_cli -i "$interface" ping 2>/dev/null | grep -q PONG; then
  printf 'wpa_supplicant is managing %s. Complete the wlan0 preparation in docs/HARDWARE_SETUP.md first.\n' "$interface" >&2
  exit 1
fi
ip link set "$interface" up
iw dev "$interface" set power_save off || printf 'Note: power-saving ioctl unavailable; continue only after capture test succeeds.\n'
params=$(makecsiparams -c "${channel}/20" -C 1 -N 1 -m "$mac" "${byte_filter[@]}")
[[ "$params" =~ ^[A-Za-z0-9+/]+=*$ ]] || { printf 'makecsiparams did not return one base64 parameter string.\n' >&2; exit 1; }
nexutil "-I${interface}" -s500 -b -l34 "-v${params}"
phy_number=$(iw dev "$interface" info | awk '$1 == "wiphy" {print $2}')
[[ "$phy_number" =~ ^[0-9]+$ ]] || { printf 'Cannot determine Wi-Fi phy.\n' >&2; exit 1; }
if iw dev "$monitor" info >/dev/null 2>&1; then
  monitor_phy=$(iw dev "$monitor" info | awk '$1 == "wiphy" {print $2}')
  monitor_type=$(iw dev "$monitor" info | awk '$1 == "type" {print $2}')
  [[ "$monitor_phy" == "$phy_number" && "$monitor_type" == monitor ]] || { printf 'Existing mon0 has a different type/phy; inspect it before continuing.\n' >&2; exit 1; }
else
  iw phy "phy${phy_number}" interface add "$monitor" type monitor
fi
ip link set "$monitor" up
printf '\nConfigured %s: channel %s/20, sender %s, %s.\n' "$interface" "$channel" "$mac" "$frame_description"
if [[ "$frame_type" != espnow ]]; then
  printf 'Experimental traffic pilot: record raw CSI first. PHY mode, usable subcarriers, rate and gaps must be checked before using the processing pipeline.\n'
fi
printf 'Next, verify reception: sudo timeout 12 tcpdump -i %s -nn -c 100 "udp dst port 5500"\n' "$interface"
printf 'No UDP packets means reception is not yet validated. Repeat this setup after reboot.\n'
