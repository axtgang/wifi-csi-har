**Preparing for hardware arrival? Start with [the afternoon checklist](docs/AFTERNOON_CHECKLIST.md).**

# CSI Recording Studio

> **Team members: start with [docs/TEAM_GUIDE.md](docs/TEAM_GUIDE.md).** It covers the working hardware setup (channel 3), the 4-person dataset in `data/dataset/`, and the CNN pilot (`ml/`, 71% on unseen people).

**Device-Free Human Activity Recognition using Wi-Fi CSI with ESP32 and Raspberry Pi — 30% implementation.**

A new, separate project for a classic ESP32 NodeMCU/WROOM transmitter and Raspberry Pi 4 Model B (4 GB) Nexmon receiver. The old SHARP project has not been changed.

## Start on this Windows laptop

**VS Code:** double-click `OPEN_IN_VSCODE.cmd`, then use **Terminal → Run Task → Studio: Start demo**. Read `docs/VSCODE_GUIDE.md` for all Python and ESP32 tasks. Python and Python Debugger extensions are already installed on this laptop.

1. Open this folder in VS Code, or double-click `WiFi-CSI-Recording-Studio.code-workspace`.
2. Double-click `START_DEMO.cmd`. Alternatively, open the VS Code terminal and run:

```powershell
.\.venv\Scripts\python.exe app.py --source demo
```

3. Open **http://127.0.0.1:8765**. Keep the terminal open. Ctrl+C stops the server.
4. Enter subject/environment labels, choose an activity, record, inspect, and keep/discard.
5. Click **Export dataset.npz**. The file is also saved under `data/demo/exports/`.

The local Python environment is prepared on this laptop. A transferred project needs a new environment: see `docs/WINDOWS_QUICKSTART.md` or `docs/HARDWARE_SETUP.md` for Pi setup. Never copy Windows `.venv` to the Pi.

## What is implemented

- Guided capture: 3-second countdown, 2 seconds still, 5 seconds activity, 2 seconds still.
- Live Nexmon UDP/tcpdump reader and strict Pi 4 20 MHz complex CSI decoder.
- Raw complex recording, available original UDP payloads, labels, phase timestamps and packet-quality diagnostics.
- 100 Hz resampling, Hampel filtering, relative amplitude, Butterworth 0.3–30 Hz band-pass, per-trial top-three PCA, Gaussian STFT and 224×224 images.
- Trial review, relabel, discard (retaining raw data), repeat after Keep, counts and numerical exports.
- Terminal capture, standalone file processing, dataset report and automated software checks.
- ESP32 firmware and guarded Raspberry Pi capture setup scripts.

**The Studio itself runs no classifier, live fall detection or mobile notification.** An offline CNN pilot on the collected dataset is in `ml/` (see docs/TEAM_GUIDE.md).

## Modes and evidence

| Mode | Purpose | Storage |
|---|---|---|
| `demo` | Generated mathematical signals for software verification | `data/demo` |
| `live` | Actual Pi/Nexmon reception, after hardware setup | `data/real` |
| `replay` | Saved recording played back, with provenance | `data/replay` |

Included examples are synthetic and visibly marked. They are not volunteer measurements. Physical installation, radio reception, sustained capture rate and initial volunteer trials must still be verified on your hardware. A firmware compile is not a hardware test. `docs/VALIDATION.md` records what was actually checked.

## Read in this order

1. `docs/WINDOWS_QUICKSTART.md` — exact laptop steps and app demonstration.
2. `docs/HARDWARE_SETUP.md` — ESP32 flashing, CP2102, Pi image/kernel, Nexmon and first reception.
3. `docs/COLLECTION_PROTOCOL.md` — positions, labels, sessions and real trials.
4. `docs/CODE_WALKTHROUGH.md` — what each script does and the saved array shapes.
5. `docs/PROJECT_SCOPE.md`, `docs/LITERATURE_REVIEW.md`, `docs/PRESENTATION_NOTES.md` — academic scope and explanation.

## Hardware-specific corrections

- CSI is **complex channel information**, with amplitude and phase. This single-receiver project uses amplitude for features; saved phase is diagnostic, not claimed to be corrected.
- ESP-NOW defaults to a DSSS rate. Firmware explicitly selects **legacy OFDM 6 Mbps**, a fixed channel (now **3**; see docs/TEAM_GUIDE.md), 20 MHz and a target 100 packets/s.
- 52 selected occupied subcarriers include four pilot tones; do not silently replace the transmit PHY with HT/MCS.
- The cited January 2022 Pi archive is **Bullseye**, despite the Nexmonster page's Buster wording. The documented legacy reproduction profile requires **32-bit kernel 5.10.92-v7l+**. See the hardware guide before flashing a card.
- Spectrogram frequency represents amplitude modulation; it is not a calibrated velocity or signed Doppler estimate.

## Software checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe inspect_dataset.py --source demo --export
```

Open `reports/demo/index.html` for the example preparation report. It labels its inputs as synthetic.
