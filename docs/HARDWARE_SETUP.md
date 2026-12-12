# Hardware setup: ESP32 transmitter and Raspberry Pi 4 receiver

This guide is for your Raspberry Pi 4 Model B (4 GB) and 30-pin ESP32 NodeMCU board with a CP2102 USB chip. Confirm that the metal module is marked ESP32-WROOM-32 or a classic ESP32 equivalent. The CP2102 identifies the USB interface, not the Wi-Fi processor. Do not select an ESP8266 NodeMCU board in Arduino.

The supplied firmware also has an ESP32-S3 build profile, but your reported board should use **ESP32 Dev Module**. Firmware and Pi commands have been prepared from the documented interfaces. Automated Arduino build verification was blocked by Windows toolchain path/access errors; complete Arduino IDE Verify and Upload below. Physical transmission, capture and Raspberry Pi performance still require the acceptance test below.

## 1. Understand the connections

```text
USB charger / power bank -> ESP32 transmitter
                              |
                2.4 GHz channel 6, 20 MHz
                6 Mbps OFDM, target 100 frames/s
                              |
                    moving person in room
                              |
                         Pi 4 wlan0
                    Nexmon CSI extraction
                              |
                      Recording Studio

Pi Ethernet -> home/lab router <- laptop/phone using that network
Pi USB-C    -> suitable Raspberry Pi power supply
```

There are **no GPIO wires between the ESP32 and Pi**. ESP-NOW broadcasts do not need the Pi to pair or join an ESP32 network. The Pi observes the Wi-Fi frames and derives CSI from their radio training fields. USB is used to flash/power the ESP32, not to transfer CSI to the Pi.

The laptop/phone accesses the Pi over the router. Internet is needed for installation, but the local recording session can run without internet after setup. Ethernet must remain connected because Pi Wi-Fi is occupied by CSI capture.

Place TX and RX about 3–4 m apart and 0.8–1 m above the floor as proposed. Mark their positions and orientation; keep the antennas clear of metal. Record placement, room layout and activity location. Start with a clear direct path and a simple walking/empty-room pilot.

## 2. Important corrections to the original software list

**OFDM rate:** ordinary ESP-NOW defaults to 1 Mbps. This is not the OFDM mode required by the Nexmon extractor. Our firmware explicitly sets **802.11g, 6 Mbps**, while retaining a **100 packets/s target**. Mbps is the radio bit rate; packets/s is the sampling target. They are different quantities. The firmware stops if setting the rate fails. [Espressif rate configuration](https://docs.espressif.com/projects/esp-faq/en/latest/application-solution/esp-now.html)

**Subcarriers:** at this 20 MHz legacy OFDM setting, Nexmon supplies 64 FFT bins. The profile uses the 52 occupied bins, including pilots, and excludes DC/guard bins. Do not switch to an 802.11n MCS rate or 40 MHz while keeping the same subcarrier selection. The Pi's BCM43455 data is interleaved signed 16-bit real and imaginary values. [Nexmon format and subcarrier guidance](https://github.com/seemoo-lab/nexmon_csi#analyzing-the-csi)

**OS naming:** use the dated **2022-01-28 Raspberry Pi OS Lite 32-bit Bullseye archive**, kernel **5.10.92-v7l+** on Pi 4. The Nexmonster fork calls its linked image “Buster,” but its `raspios_lite_armhf` archive path is the Bullseye release. Buster's Python 3.7 is not the app environment in this project. “Legacy” in today's Imager menu does not identify this exact release. Select the downloaded archive using **Use custom**. This is a pinned reproduction route; it is not a claim that newer kernels cannot run Nexmon. [Nexmonster binary compatibility](https://github.com/nexmonster/nexmon_csi_bin), [current upstream alternatives](https://github.com/seemoo-lab/nexmon_csi#bcm43455c0)

## 3. Flash the ESP32 on your Windows laptop

1. Install [Arduino IDE](https://www.arduino.cc/en/software).
2. Connect the ESP32 using a **USB data cable**. If no COM port appears in Device Manager, install the [official Silicon Labs CP210x Windows VCP driver](https://www.silabs.com/software-and-tools/usb-to-uart-bridge-vcp-drivers), unplug and reconnect. A power-only cable cannot flash the board.
3. In Arduino IDE settings, add this **Additional Boards Manager URL**:

   ```text
   https://espressif.github.io/arduino-esp32/package_esp32_index.json
   ```

4. In Boards Manager install **esp32 by Espressif Systems**, selecting **3.2.0** as the reproducible starting version. Other 3.x versions have compatibility branches in the sketch, but changing versions should be followed by another compile/capture test.
5. Select **Tools > Board > esp32 > ESP32 Dev Module** for your classic ESP32 board. Select its COM port. Use **115200 upload speed** initially. Leave other defaults unless the board manufacturer specifies otherwise. For an actual S3 use **ESP32S3 Dev Module** instead.
6. Open this project's `firmware/csi_tx/csi_tx.ino`. Keep `CHANNEL = 6` and `PACKETS_PER_SECOND = 100` initially.
7. Click Verify, then Upload. If upload stays at “Connecting…”, hold **BOOT**, start upload, then release once writing begins. Press EN/RESET afterwards if needed. Close other software using that COM port.
8. Open Serial Monitor at **115200 baud** and press EN/RESET once. Record the line `TRANSMITTER_STA_MAC=...`. This is the address we filter on; do not use the broadcast destination `FF:FF:FF:FF:FF:FF`.
9. Confirm the log says `PHY=11g RATE=6Mbps TARGET=100 packets/s`, with about 100 completed transmissions each one-second reporting interval. Transmission counters are not proof of Pi reception.
10. After flashing, the board can be powered by a charger/power bank. It starts transmission without a laptop. Reconnect it to the laptop when debugging.

The sketch uses Espressif's ESP-NOW API and accounts for the callback change in ESP-IDF 5.5. [Arduino board installation](https://docs.espressif.com/projects/arduino-esp32/en/latest/installing.html), [ESP-IDF send callback and rate API](https://github.com/espressif/esp-idf/blob/v5.5/components/esp_wifi/include/esp_now.h)

## 4. Prepare the Pi microSD and Ethernet access

Use a spare 16 GB or larger microSD; writing an OS image erases the selected card. Download from the [dated official image directory](https://downloads.raspberrypi.org/raspios_lite_armhf/images/raspios_lite_armhf-2022-01-28/):

```text
2022-01-28-raspios-bullseye-armhf-lite.zip
```

If an archive listing cannot be reached, do not replace it with an arbitrary latest image: the kernel and prebuilt module must match. The [Nexmonster README](https://github.com/nexmonster/nexmon_csi_bin) links the archive and lists supported kernel packages.

1. Download the adjacent `.sha256` file and compare the zip's hash using Windows PowerShell `Get-FileHash -Algorithm SHA256` before flashing.
2. Open Raspberry Pi Imager, choose Raspberry Pi 4, then OS **Use custom** and the downloaded archive. Carefully choose the microSD storage.
3. Set hostname `csi-pi`, a username/password and SSH password authentication in customization if supported for this legacy image. This guide uses username `pi`; substitute your username consistently if different. Do not configure Wi-Fi for the recording interface.
4. If Imager customization does not apply to the older image, use a monitor/keyboard for initial login and `sudo raspi-config` to enable SSH and set your password/hostname. The uncustomized January 2022 image predates removal of the default `pi` account: its legacy initial login is `pi` with password `raspberry`; immediately run `passwd` to replace that password. This does not apply when you already set your own account/password. An empty file named `ssh` on the boot partition enables SSH on the archived image. [Raspberry Pi account change in April 2022](https://www.raspberrypi.com/news/raspberry-pi-bullseye-update-april-2022/)
5. Insert the card. Connect Pi Ethernet to your router and power the Pi. Connect your laptop to the same router.
6. In Windows PowerShell connect with `ssh pi@csi-pi.local`. If name resolution fails, find the Pi's **Ethernet IP** in your router's client list and use `ssh pi@192.168.x.x` with the actual address.
7. On the Pi run:

   ```bash
   uname -r
   getconf LONG_BIT
   cat /etc/os-release
   python3 --version
   ip -brief address
   ```

Expected profile: `5.10.92-v7l+`, `32`, Bullseye, Python 3.9, and an Ethernet IP. Stop if the kernel differs; a driver built for another kernel is not interchangeable. Set local timezone and actual Wi-Fi country in `sudo raspi-config`. Do not copy the upstream installer's hardcoded US country setting without checking your location.

Official initial setup reference: [Raspberry Pi getting started](https://www.raspberrypi.com/documentation/computers/getting-started.html).

## 5. Install the matching Nexmon binaries

These commands are run **on the Pi over Ethernet**, not in Windows PowerShell. They replace the Pi's Wi-Fi firmware/driver; backups are kept. They do not reflash the ESP32. Keep this dated setup on a dedicated local demonstration network.

Install the specific utilities without a general OS/kernel upgrade:

```bash
sudo apt update
sudo apt install -y curl xz-utils tcpdump iw rfkill libcap2-bin python3-venv python3-pip python3-numpy python3-scipy python3-matplotlib python3-pil python3-yaml
```

Do not run `apt full-upgrade`, `rpi-update`, or install a different kernel during this setup. If old package repositories fail, preserve the kernel and resolve that repository issue rather than upgrading the entire OS.

Download the package matching `uname -r`. This manual procedure follows the package layout used by the [Nexmonster installer](https://github.com/nexmonster/nexmon_csi_bin/blob/main/install.sh), while avoiding its unrelated removal of Wi-Fi packages and hardcoded user/country assumptions:

```bash
mkdir -p ~/nexmon-install
cd ~/nexmon-install
kernel_version=$(uname -r)
test "$kernel_version" = "5.10.92-v7l+" || exit 1
curl -fL "https://github.com/nexmonster/nexmon_csi_bin/raw/main/base/${kernel_version}.tar.xz" -o "${kernel_version}.tar.xz"
sha256sum "${kernel_version}.tar.xz" | tee downloaded-binary.sha256
tar -tJf "${kernel_version}.tar.xz"
tar -xJf "${kernel_version}.tar.xz"
cd "$kernel_version"
test -f patched/brcmfmac43455-sdio.bin
test -f patched/brcmfmac.ko
modinfo -F vermagic patched/brcmfmac.ko
```

Confirm the module's `vermagic` starts with `5.10.92-v7l+` before installing. The locally recorded hash tracks which download you used; it does not independently authenticate the upstream binary.

```bash
firmware_path=/lib/firmware/brcm/brcmfmac43455-sdio.bin
driver_path=$(modinfo -n brcmfmac)
sudo cp -n "$firmware_path" "${firmware_path}.studio-original"
sudo cp -n "$driver_path" "${driver_path}.studio-original"
sudo install -m 0755 nexutil/nexutil /usr/local/bin/nexutil
sudo install -m 0755 makecsiparams/makecsiparams /usr/local/bin/makecsiparams
sudo install -m 0644 patched/brcmfmac43455-sdio.bin "$firmware_path"
sudo install -m 0644 patched/brcmfmac.ko "$driver_path"
sudo depmod -a
sudo rfkill unblock wifi
```

Edit `/etc/dhcpcd.conf` with `sudo nano /etc/dhcpcd.conf`. Add these lines once at the end to leave wlan0 for capture:

```text
denyinterfaces wlan0
interface wlan0
    nohook wpa_supplicant
```

Save using Ctrl+O, Enter, then Ctrl+X. If an interface-specific `wpa_supplicant@wlan0` service was enabled, disable it with `sudo systemctl disable --now wpa_supplicant@wlan0`. Reboot with `sudo reboot`, reconnect over Ethernet, and verify `uname -r` is unchanged.

If `wpa_cli -i wlan0 ping` still says `PONG`, stop that interface's supplicant with `sudo wpa_cli -i wlan0 terminate` before capture. Do not rejoin Wi-Fi on wlan0 during recording. `nexmon_setup.sh` detects an active supplicant and stops instead of fighting it.

## 6. Copy this project onto the Pi

In **Windows PowerShell**, make a transfer archive that excludes the Windows virtual environment. Replace the SSH destination if you chose a different username/IP:

```powershell
Set-Location 'C:\Users\abhis\Documents\Codex\2026-09-20\i-want-to-build-my-engineering\outputs'
tar.exe --exclude='.venv' --exclude='__pycache__' -czf "$env:TEMP\csi-studio-transfer.tar.gz" WiFi-CSI-Recording-Studio
scp "$env:TEMP\csi-studio-transfer.tar.gz" pi@csi-pi.local:~/
```

In the **Pi SSH terminal**:

```bash
mkdir -p ~/projects
tar -xzf ~/csi-studio-transfer.tar.gz -C ~/projects
cd ~/projects/WiFi-CSI-Recording-Studio
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
bash scripts/pi_preflight.sh
```

The system-site-packages environment can reuse the Pi's numerical libraries. If pip needs newer versions, it may download compatible wheels or take longer to build them. Never copy a Windows `.venv` onto the Pi. The application and its dependencies are separate from the Nexmon firmware setup.

## 7. Set the transmitter MAC and configure CSI extraction

In `config.yaml`, replace the placeholder `hardware.tx_mac` with the **TRANSMITTER_STA_MAC** from the ESP32 log. Keep `hardware.channel: 6`, `capture.interface: wlan0` and `capture.backend: tcpdump` for this guide.

Run with your actual MAC, for example:

```bash
sudo bash scripts/nexmon_setup.sh --channel 6 --mac AA:BB:CC:DD:EE:FF --interface wlan0
```

`AA:BB:CC:DD:EE:FF` is only a placeholder. Use the same real MAC in both YAML and this command. If you choose another locally permitted channel, change it in the ESP32 sketch, reflash, update YAML and rerun the command.

The script uses a single core/stream, 20 MHz, the sender MAC, and action-frame byte `0xd0`. The common Nexmon example `0x88` is a QoS-data filter and would filter out ESP-NOW action frames. It creates monitor interface `mon0`, but CSI UDP packets are captured from **wlan0**. [Nexmon parameter/filter semantics](https://github.com/seemoo-lab/nexmon_csi#usage)

These are runtime settings: rerun the setup command after each Pi reboot. A dry preview is available with `bash scripts/nexmon_setup.sh --mac YOUR_MAC --dry-run`.

## 8. Verify actual CSI before starting the app

With the transmitter powered and on the same channel, run:

```bash
sudo timeout 12 tcpdump -i wlan0 -nn -c 100 'udp dst port 5500'
```

A functioning extractor should produce CSI UDP packets. If there are none after 12 seconds, do not start participant collection. Check the troubleshooting table below.

Save a small independent capture:

```bash
mkdir -p data/pilot
sudo timeout 20 tcpdump -i wlan0 -s 0 -U -w - -c 1000 'udp dst port 5500' > data/pilot/hardware-check.pcap
```

`-s 0` preserves full packets; otherwise CSI can be truncated. The `-w -` output is redirected by your normal user's shell, so the saved file belongs to you. A 1000-frame capture should take roughly ten seconds when reception is near the 100/s target. Exact timing varies with contention and loss. Save the serial TX counters and received capture rate as evidence; broadcast TX success does not guarantee RX success. Nexmon CSI exposes the Wi-Fi sequence field, not necessarily the custom sequence value inside our ESP-NOW payload, so timing-derived loss estimates should be described as estimates.

## 9. Allow capture without running the web app as root

Give only a capture group access to the tcpdump executable and its Linux capture capabilities:

```bash
sudo groupadd -f csi-capture
sudo usermod -aG csi-capture "$USER"
tcpdump_path=$(command -v tcpdump)
sudo chgrp csi-capture "$tcpdump_path"
sudo chmod 0750 "$tcpdump_path"
sudo setcap cap_net_raw,cap_net_admin=eip "$tcpdump_path"
getcap "$tcpdump_path"
```

Log out of SSH and reconnect so the group membership takes effect. The app should run as your ordinary user. Verify without `sudo`:

```bash
timeout 5 tcpdump -i wlan0 -nn -c 5 'udp dst port 5500'
```

If the tcpdump package is replaced later, recheck its group, permissions and capabilities. To remove this capture permission later, use `sudo setcap -r "$(command -v tcpdump)"`.

## 10. Open Recording Studio and collect a pilot

On the Pi:

```bash
cd ~/projects/WiFi-CSI-Recording-Studio
source .venv/bin/activate
python app.py --source live --config config.yaml --host 0.0.0.0 --port 8765
```

On the laptop/phone connected to the same router, open:

```text
http://csi-pi.local:8765
```

If necessary use `http://PI_ETHERNET_IP:8765`. Keep the Pi terminal running. Ctrl+C stops the app. The application is intended for your trusted local network; do not forward its port to the internet.

1. Check that the source says **live** and the received-packet rate is near the target. “Receiving CSI” means recent packets were decoded, not a Wi-Fi association with the ESP32.
2. Enter a subject code, environment, activity and notes. Begin with `empty` and `walking`.
3. Start a trial and follow its countdown/rest/activity/rest prompts. For `empty`, everybody leaves the sensing area for the entire recorded interval; “stand still” is not an instruction to stand in an empty-room trial.
4. Review the processing report and spectrogram. Keep or relabel the trial if the label/timing is correct; discard bad trials rather than assuming every image is useful.
5. Repeat a few trials. Verify raw recordings and accepted outputs were saved, then run `python inspect_dataset.py --source real` for real-recording counts.

A pipeline demo source is useful before hardware is ready, but its synthetic samples do not constitute volunteer data or prove class separation. No activity recognition model or fall alert is part of this 30% build. Any fall trials must be staged with a suitable mat and supervision; do not ask a participant to perform an uncontrolled fall.

## 11. Acceptance checklist and troubleshooting

Before reporting the hardware part as completed, save these results: ESP32 board/core version and MAC, Pi OS/kernel and firmware archive hash, successful CSI capture, observed RX rate/gaps, an empty-room trial and a walking trial, their raw data and generated reports. Repeat after moving or replacing hardware. The laptop-only tests cannot substitute for this.

| Symptom | What to check |
|---|---|
| ESP32 has no COM port | Data cable, CP2102 driver, USB port; check Device Manager. |
| Upload cannot connect | Correct ESP32 Dev Module board and port; hold BOOT during connection, release when writing. |
| ESP32 logs STOP while setting OFDM rate | Use specified board/core, retain the rate API call; do not remove it and silently transmit at 1 Mbps. |
| No UDP 5500 packets | Correct Pi kernel/driver, transmitter powered, matching channel, real STA MAC, OFDM rate, action-frame filter, monitor interface, no wlan0 supplicant. |
| tcpdump works only with sudo | Log in again after group change; inspect tcpdump capabilities/group; keep the web app unprivileged. |
| GUI has no live CSI although tcpdump sees packets | YAML MAC and interface, full packet capture, expected BCM43455 format/20 MHz, app error messages. Preserve a short pcap for diagnosis. |
| Low received rate | Compare transmitter counters, fixed placement, power supply, other channel traffic; choose a permitted quieter channel and change both ends. |
| Page does not open from laptop | Pi Ethernet IP, same network, app still running, host set to `0.0.0.0`, port 8765. |
| Firmware module fails to load | Compare `uname -r` with patched module vermagic; restore the `.studio-original` files or reimage the dedicated card. Do not force an incompatible module. |
| Strong motion in empty-room data | Remove moving people, fan/curtain movement where practical; check placement/power/interference and record conditions. |

## References to retain in the project report

- [Nexmon CSI source, packet format and usage](https://github.com/seemoo-lab/nexmon_csi).
- [Nexmonster Pi 5.10.92 branch](https://github.com/nexmonster/nexmon_csi/tree/pi-5.10.92) and [precompiled package repository](https://github.com/nexmonster/nexmon_csi_bin).
- [Espressif ESP-NOW rate configuration](https://docs.espressif.com/projects/esp-faq/en/latest/application-solution/esp-now.html).
- [Free Your CSI paper, Gringoli et al., WiNTECH 2019](https://doi.org/10.1145/3349623.3355477) and [Nexmon framework](https://nexmon.org), as requested by the upstream project's citation terms.

Research/software sources checked on 24 September 2026. Downloaded OS packages, compiler versions and hardware results should be recorded locally during physical setup.
