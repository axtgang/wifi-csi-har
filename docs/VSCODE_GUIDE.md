# Work on the entire project in VS Code

All application code, web UI, firmware, processing, configuration, tests, data and documentation are in this one workspace. VS Code is your editor and command center. The web interface is viewed in a browser; real Nexmon reception runs on the Pi.

## Open the project

Open `WiFi-CSI-Recording-Studio.code-workspace`, or use File → Open Folder:

```text
C:\Users\abhis\Documents\Codex\2026-09-20\i-want-to-build-my-engineering\outputs\WiFi-CSI-Recording-Studio
```

Open `README.md`, then press Ctrl+Shift+V to preview it. All source folders appear in the left Explorer. If VS Code asks about workspace trust, review the local project and enable trust to use tasks/debugging. This is a VS Code security decision for you to make.

## Run using the menu

Use **Terminal → Run Task** and choose:

| Task | Result |
|---|---|
| Studio: Start demo | Starts the app; open http://127.0.0.1:8765. |
| Studio: Run software tests | Runs all automated checks. |
| Studio: Export demo dataset and report | Exports kept synthetic samples and refreshes their HTML report. |
| Studio: Export real dataset and report | Exports actual kept recordings when running against their data folder. |
| ESP32: Verify firmware (Windows) | Compiles without flashing. Requires a functioning Arduino CLI/core installation. |
| ESP32: Upload firmware (Windows; select correct COM port) | Compiles first, then uploads only to the port you enter. |
| ESP32: Serial monitor (Windows) | Shows station MAC and transmitter counters at 115200 baud. |

Keep the running task's terminal open. Stop a server/monitor using Ctrl+C in its terminal. Do not start two app servers on the same port. Close the serial monitor before uploading.

These are ordinary [VS Code tasks](https://code.visualstudio.com/docs/debugtest/tasks), configured in `.vscode/tasks.json`; Python tasks do not require an Arduino extension.

## Python debugging

Install Microsoft's Python and Python Debugger extensions if VS Code requests them. The workspace selects `.venv\Scripts\python.exe` on Windows. Press F5 and choose **Recording Studio — demo** to debug; stop any existing server first. For normal operation, Terminal → Run Task is sufficient without these extensions.

## ESP32 programming in VS Code

Open `firmware/csi_tx/csi_tx.ino` in the editor. Keep channel 6 unless you also change Pi configuration. Verify before Upload. Your NodeMCU 30-pin CP2102 board uses the **ESP32 Dev Module** profile (`esp32:esp32:esp32`), subject to verifying the module is the classic ESP32/WROOM.

An isolated Arduino CLI and ESP32 core 3.2.0 were prepared under the task's `work/csi-studio/tools` directory. Following a missing-header error, a shorter copy was prepared at `C:/Users/abhis/Documents/Codex/esp32-tools`; the task now prefers that copy on this laptop, with build output in its `csi-tx-build` folder. `scripts/firmware.ps1` can find that copy on this laptop. It is deliberately not bundled into the project ZIP. The automated build was blocked by Windows toolchain path/access errors before compilation; do not assume Verify has passed. See `VALIDATION.md`.

If using a fresh computer, install the official [Arduino CLI](https://arduino.github.io/arduino-cli/latest/installation/) and make `arduino-cli` available on PATH. In VS Code's PowerShell terminal:

```powershell
arduino-cli core update-index --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
arduino-cli core install esp32:esp32@3.2.0 --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
```

Use Terminal → Run Task → **ESP32: Verify firmware (Windows)**. If it succeeds, connect the ESP32 with a USB data cable, identify the CP2102 COM port in Device Manager, then choose Upload and enter that exact port. Do not select another attached device's port. When upload is complete, use Serial monitor and copy `TRANSMITTER_STA_MAC` into `config.yaml`. CP2102/BOOT troubleshooting and radio setup are in `HARDWARE_SETUP.md`.

Arduino IDE is an alternative build/upload route if the CLI installation fails; it is not needed to edit the project or run the Python application.

## Control the Raspberry Pi from VS Code

You can use VS Code's integrated PowerShell terminal with ordinary SSH:

```powershell
ssh pi@csi-pi.local
```

Use your actual Pi username/IP if different. After the first connection, follow `HARDWARE_SETUP.md` in that SSH terminal. On the Pi, activate its Linux environment and start the live server:

```bash
cd ~/projects/WiFi-CSI-Recording-Studio
source .venv/bin/activate
python app.py --source live --host 0.0.0.0 --port 8765
```

Open `http://csi-pi.local:8765` on the laptop. Normal SSH does not install a VS Code server on the old Pi image. The Remote-SSH extension is optional and its current OS/architecture requirements must be checked before using it with this pinned 32-bit legacy image; do not upgrade the Pi kernel just to satisfy an editor extension because the Nexmon binary must match it.

## Recommended order

1. Run the demo task and inspect included synthetic results.
2. Read the hardware guide and verify ESP32 firmware.
3. Prepare the Pi, establish valid CSI reception, and capture pilots.
4. Review/export real trials from the Pi Studio.
5. Keep model training and live classification for the future 100% stage.
