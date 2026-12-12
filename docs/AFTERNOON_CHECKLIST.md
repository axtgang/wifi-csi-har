# Start here: prepare now, collect after the hardware arrives

Your Pi microSD has an existing OS that you want to replace. Writing the supplied OS image replaces it; no separate uninstall or preliminary format is needed. Back up any wanted files first. The Windows software is prepared; the first Pi boot, Nexmon installation and live radio acceptance test are still required. No real recordings have been collected. Do not book participants until empty/walking pilots pass.

## A. Do now on the Windows laptop

1. Open this project in VS Code using `OPEN_IN_VSCODE.cmd`.
2. Use **Terminal > Run Task > Studio: Check laptop readiness**. It should finish with `Laptop software check: PASS`. A pending transmitter MAC is expected until the ESP32 arrives. This check does not compile firmware or test a radio.
3. Run **Studio: Start demo**. Open http://127.0.0.1:8765. If a demo is already running there, use it rather than starting another copy. Practise entering a subject/environment/activity, recording, reviewing and keeping/discarding a trial. These are synthetic examples only.
4. Run **ESP32: Verify firmware (Windows)** now; no board is needed for Verify. This must finish successfully before upload. The assistant's automated run encountered `Access is denied` in Arduino's package loading; compilation is NOT yet verified. Try the task in your own VS Code terminal. If the same error remains, follow `VSCODE_GUIDE.md` to install Arduino CLI/core normally, or use Arduino IDE as explained in `HARDWARE_SETUP.md` section 3. Keep ESP32 core **3.2.0**, board **ESP32 Dev Module** after confirming a classic ESP32/WROOM module. Do not wait until participants arrive to resolve this check.
5. Prepare the microSD card using section B below. Gather the equipment in section C.

## B. Replace the old OS on the Pi microSD card now

Setup files are in the sibling folder `../WiFi-CSI-Setup-Kit`:

- `imager-v2.0.11.1.exe`: official Raspberry Pi Imager installer.
- `2022-01-28-raspios-bullseye-armhf-lite.zip`: the exact 32-bit OS image. Its official SHA-256 was checked after downloading.
- `5.10.92-v7l+.tar.xz`: matching Nexmon package, not an OS image.
- `CP210x-driver`: extracted official USB driver, if Windows cannot identify the ESP32.
- `download-manifest.json`: download URLs and hashes.
- `csi-studio-transfer.tar.gz`: project transfer archive, excluding the Windows virtual environment.

1. Insert the microSD in the card reader. Back up anything on it; the next steps erase the selected card.
2. Install/open Raspberry Pi Imager. Choose **Raspberry Pi 4**, OS **Use custom**, then the downloaded `2022-01-28-raspios-bullseye-armhf-lite.zip`.
3. Select the actual microSD card by its capacity/device name. Do not select a laptop drive. Write the image and allow verification to finish. Do not choose the ordinary latest/Legacy OS menu entry: its kernel may not match our Nexmon package.
4. If customization is offered for this archived image, set hostname **csi-pi**, user **pi**, your own password and SSH enabled. Leave Wi-Fi unconfigured; use Ethernet. Customization support for this old image is not guaranteed.
5. If customization is unavailable, after flashing reinsert the card and create a zero-byte file named `ssh` (no `.txt`) in its Windows-visible boot partition. In a PowerShell terminal, replace **E:** below with the actual boot partition drive letter:

   ```powershell
   New-Item -ItemType File -Path 'E:\ssh' -Force
   ```

   This enables SSH on this particular archived image. Its uncustomized first login is `pi` / `raspberry`; immediately change the password using `passwd` on first boot. Hostname is then initially `raspberrypi.local`, not `csi-pi.local`. You can use the Pi Ethernet IP directly. Use a monitor/keyboard if headless login fails.
6. Safely eject the card. Do not let Windows format any Linux partition it cannot read.

This image targets Pi 4 kernel **5.10.92-v7l+**, 32-bit Bullseye. Confirm this on the actual Pi before installing the driver. Do not run a general OS/kernel upgrade.

## C. Have these items ready

- Raspberry Pi 4, suitable USB-C power supply, 16 GB or larger microSD and card reader.
- ESP32 NodeMCU, USB **data** cable (usually micro-USB on this board); verify the connector, and a charger/power bank for placement after flashing.
- Router with an Ethernet port, Ethernet cable, laptop on the same router network. Internet during first installation.
- Optional monitor with micro-HDMI cable and USB keyboard for first-boot troubleshooting.
- Stable stands, tape/room layout notes, chair and lightweight object. Use a mat and supervision for any later staged-fall trials.

No GPIO wires join the boards. ESP32 sends Wi-Fi frames through the room; Pi receives CSI wirelessly. Ethernet keeps the Pi accessible while its Wi-Fi is used for capture.

## D. When the ESP32 arrives

1. Check its metal module is classic ESP32/WROOM. Connect its USB data cable to the laptop.
2. Open Windows Device Manager > Ports and note the CP2102 COM port. If missing, first try another data cable/USB port. If needed use Update driver > Browse my computer and select the setup kit's `CP210x-driver` folder with subfolders enabled.
3. Close any serial monitor. In VS Code run **ESP32: Upload firmware (Windows; select correct COM port)** and enter the actual COM port. Compilation must pass first. For connecting trouble, hold BOOT until writing begins.
4. Run **ESP32: Serial monitor (Windows)** at 115200 baud. Press EN/RESET. Save `TRANSMITTER_STA_MAC=...` and check `PHY=11g RATE=6Mbps TARGET=100 packets/s` with approximately 100 completed transmissions each reporting second. A successful send is not proof the Pi received CSI.
5. Keep the ESP32 powered. Keep channel 6 in firmware and receiver configuration.

## E. First Pi boot and installation

1. Insert the prepared card, connect Ethernet to the router, then power the Pi. Allow first boot to complete.
2. From VS Code's PowerShell terminal, use `ssh pi@csi-pi.local` if you set that hostname. Otherwise try `ssh pi@raspberrypi.local`, or use its actual Ethernet IP from the router's device list. Use your chosen username if different.
3. Change the default password if applicable. Set timezone/country using `sudo raspi-config`. Run:

   ```bash
   uname -r
   getconf LONG_BIT
   python3 --version
   ip -brief address
   ```

   Required: **5.10.92-v7l+**, **32**, Python **3.9 or later**, Ethernet IP. Stop on kernel mismatch; do not force-load the module.
4. In a separate Windows terminal, copy both prepared files. Substitute the correct username/hostname/IP consistently:

   ```powershell
   Set-Location 'C:\Users\abhis\Documents\Codex\2026-09-20\i-want-to-build-my-engineering\outputs\WiFi-CSI-Setup-Kit'
   scp '.\csi-studio-transfer.tar.gz' '.\5.10.92-v7l+.tar.xz' pi@csi-pi.local:~/
   ```

5. On the Pi follow **HARDWARE_SETUP.md section 5** to install dependencies, check the module, back up the stock driver/firmware, install Nexmon, reserve wlan0 and reboot. To use the already-downloaded package, replace that section's `curl` command with:

   ```bash
   cp ~/5.10.92-v7l+.tar.xz ~/nexmon-install/
   ```

   All other checks/install commands in section 5 still apply. These steps need the running Pi; downloading the archive does not install it. Internet is still needed for Pi packages/Python dependencies; the kit is not a fully offline installer.
6. Then on the Pi unpack and install the app:

   ```bash
   mkdir -p ~/projects
   tar -xzf ~/csi-studio-transfer.tar.gz -C ~/projects
   cd ~/projects/WiFi-CSI-Recording-Studio
   python3 -m venv --system-site-packages .venv
   source .venv/bin/activate
   python -m pip install -r requirements.txt
   bash scripts/pi_preflight.sh
   ```

7. Edit `config.yaml` on the Pi with `nano config.yaml`: replace `SET_FROM_ESP32_SERIAL_MONITOR` with the real transmitter station MAC. Keep channel 6, tcpdump backend and wlan0 interface. Save Ctrl+O, Enter; exit Ctrl+X.
8. Follow **HARDWARE_SETUP.md sections 7-9**, using that same actual MAC: configure Nexmon, verify UDP 5500 packets, save a pilot pcap and enable restricted tcpdump capture permissions. Log out/in after the group change. Verify tcpdump receives packets without sudo before running Studio.

## F. Get your first real results

On the Pi, from the project directory:

```bash
source .venv/bin/activate
python app.py --source live --config config.yaml --host 0.0.0.0 --port 8765
```

On the laptop open **http://csi-pi.local:8765** (or `http://ACTUAL_PI_IP:8765`). This is different from the laptop demo at 127.0.0.1.

1. Confirm the page says **live** and decoded packet counts increase. If not, stop and troubleshoot reception before recording volunteers.
2. Record 3 `empty` trials with everybody out of the sensing area. Use subject `PILOT01`, environment `ROOM01`, and note device placement.
3. Record 3 `walking` trials. Each trial has a 3-second countdown, then 2 seconds still, 5 seconds activity, 2 seconds still. The recording itself is 9 seconds. For empty trials the sensing area stays empty throughout.
4. Review quality, raw/amplitude plots, PCA traces and spectrogram. Keep only correctly performed, quality-passing trials. A processing pass does not demonstrate recognition accuracy or guarantee that classes are separable.
5. Export from a second Pi terminal:

   ```bash
   cd ~/projects/WiFi-CSI-Recording-Studio
   source .venv/bin/activate
   python inspect_dataset.py --source real --export
   ```

6. Real recordings are saved **on the Pi** in `data/real`, and the generated report in `reports/real`. In Windows PowerShell, from the setup-kit folder, make a backup:

   ```powershell
   New-Item -ItemType Directory -Path '.\collected-results' -Force
   scp -r pi@csi-pi.local:~/projects/WiFi-CSI-Recording-Studio/data/real '.\collected-results\'
   scp -r pi@csi-pi.local:~/projects/WiFi-CSI-Recording-Studio/reports/real '.\collected-results\reports-real'
   ```

   Use your actual Pi address. Repeat backups after each collection session. Keep the raw data, metadata and reports together.
7. Only after these pilots succeed, begin your planned participant/activity collection using `COLLECTION_PROTOCOL.md`.

## G. Restart on another day

Power both boards and connect Pi Ethernet. SSH into the Pi. Run `sudo bash scripts/nexmon_setup.sh --channel 6 --mac YOUR_ACTUAL_MAC --interface wlan0` again (runtime settings are lost on reboot). Activate the environment, launch live Studio, verify reception, then collect. OS flashing and driver installation are one-time steps unless the card/setup changes.

## What you can claim today

The recording/preprocessing software, demo and setup materials are prepared. Included demo data are synthetic. ESP32 firmware compilation remains unverified due to the automated Windows access error. Pi installation, physical radio compatibility/rate and real pilots remain pending. Your 30% results will be saved complex CSI, processed signals, PCA/spectrograms and labelled dataset exports; activity prediction and accuracy belong to the later model stage.
