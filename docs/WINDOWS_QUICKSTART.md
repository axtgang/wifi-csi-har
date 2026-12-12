# Run your new project on Windows

## 1. Find the folder

Press **Windows + E**. Paste this into File Explorer's address bar and press Enter:

```text
C:\Users\abhis\Documents\Codex\2026-09-20\i-want-to-build-my-engineering\outputs\WiFi-CSI-Recording-Studio
```

This is the new project. `SHARP-Stage1` is the old project.

## 2. Open it in VS Code

Open VS Code → File → Open Folder → choose the path above. Or double-click `WiFi-CSI-Recording-Studio.code-workspace`. If VS Code asks whether to trust this folder, review it and trust it to enable its Python run configuration. Install Microsoft's Python extension if you want the Run/Debug controls; the terminal commands work without it.

## 3. Start the laptop demonstration

This laptop's new `.venv` is already prepared. In VS Code choose Terminal → New Terminal. Paste:

```powershell
Set-Location -LiteralPath 'C:\Users\abhis\Documents\Codex\2026-09-20\i-want-to-build-my-engineering\outputs\WiFi-CSI-Recording-Studio'
.\.venv\Scripts\python.exe app.py --source demo
```

Alternatively double-click `START_DEMO.cmd`. Open **http://127.0.0.1:8765** in Chrome/Edge/your browser. Leave the Python terminal open. If the Studio is already open and running, you do not need to start a second server.

The top banner says **DEMO · SYNTHETIC**. This tests software without radio hardware. It does not access or recognize a real person.

## 4. Make your first trial

1. Wait for **Demo active** and approximately **100 packets/s** (the rate takes two seconds to settle).
2. Enter `DEMO02` as Subject ID and `software_test` as Environment. These are synthetic labels, not volunteers.
3. Choose **Walking** and enter an optional note.
4. Click **Record trial**.
5. Watch the sequence: **3 s get ready → 2 s still → 5 s activity → 2 s still**.
6. Wait for processing. A full recorded window becomes one sample, including the surrounding stillness. The time taken by processing on this laptop is not a Pi performance benchmark.
7. Inspect the spectrogram and open **Inspect raw and processed signal figures**.
8. Click **Keep trial**. Or change Review label and click **Save label**. Or **Discard** to exclude it from the dataset.
9. Enable **Start another trial after Keep** only when you want repeated guided captures.
10. Click **Export dataset.npz**. Your browser downloads it; the project also saves it in `data/demo/exports/dataset.npz`.

Discard is reversible through Review → Keep if processing/quality passed. It retains raw data. A failed-quality recording cannot be kept; record again. Trial labels are your annotations, not model predictions. After changing labels or review decisions, export again because the old export is invalidated.

## 5. Inspect the included results

Five kept examples—one per class—were generated to exercise the processing pipeline. They are explicitly synthetic. There may also be a discarded browser-test trial.

```powershell
.\.venv\Scripts\python.exe inspect_dataset.py --source demo --export
```

Open `reports/demo/index.html`. Each trial folder under `data/demo/trials/` contains:

- `raw.npz`: timestamps and original complex 64-bin CSI.
- `packets.csv`: packet timestamp/MAC/sequence/RSSI metadata; it is not the full CSI matrix.
- `metadata.json`: authoritative labels, source, guided phase times, configuration and review history.
- `processed.npz`: processing stages, 52-bin amplitude, phase diagnostics, PCA and spectrogram arrays.
- `spectrogram.png`: 224×224 input image, without axes or label text burned into it.
- `signals.png`, `spectrogram_plot.png`: explanatory plots.
- `quality.json`: numerical diagnostics. Estimated shortfall is not exact packet loss.

Real captures additionally preserve `nexmon_payloads.jsonl` when original UDP payloads are available.

## 6. Use the command-line alternatives

Stop the web app with **Ctrl+C** before running a separate live recorder against the same receiver.

```powershell
.\.venv\Scripts\python.exe record.py --source demo --subject DEMO03 --environment software_test --activity walking
```

To process a saved trial, replace `TRIAL_ID` with an actual folder name and choose a fresh output folder:

```powershell
.\.venv\Scripts\python.exe process.py 'data\demo\trials\TRIAL_ID\raw.npz' --output 'reports\reprocess-example' --subject DEMO01 --activity walking
```

For time-paced playback of a saved trial:

```powershell
.\.venv\Scripts\python.exe app.py --source replay --replay 'data\demo\trials\TRIAL_ID\raw.npz'
```

Replay loads the file and waits for Record; the countdown does not consume its data. Set the trial durations to match the saved recording. Replay data is kept separately and preserves synthetic-origin flags. A replay is not a new independent participant observation. For longer arbitrary files, use `process.py` to process the whole file rather than recording a partial playback.

## 7. Set up your actual hardware

Follow `HARDWARE_SETUP.md` in order. The ESP32 transmits Wi-Fi; the **Pi is the CSI receiver**. The ESP32's CP2102 USB connection to Windows is for flashing/logging/power. It does not deliver the Pi's CSI to this laptop.

Brief sequence: flash `firmware/csi_tx/csi_tx.ino` → note its station MAC → prepare matching Pi OS/Nexmon → connect Pi by Ethernet → copy this project excluding `.venv` → install Pi packages → set transmitter MAC in `config.yaml` → run capture setup → open the Studio hosted by the Pi.

The laptop and Pi must be on the same reachable network. Your phone can open the Pi page if its network can reach the Pi's Ethernet address. An isolated guest Wi-Fi network may block this.

## 8. If something fails

| Symptom | Action |
|---|---|
| `.venv` missing after moving/copying the folder | Run `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup.ps1` from the new folder. |
| Python not found | Install Python 3.11 from https://www.python.org/downloads/windows/; use `scripts/setup.ps1 -PythonPath 'C:\path\to\python.exe'` if needed. |
| Address already in use / WinError 10048 | A server is already running. Open its page or stop its terminal; alternatively add `--port 8766`. |
| Browser says connection interrupted | Check the terminal is still running and look at its error. Reload after a server restart. |
| Real mode gives MAC error | Replace the placeholder `hardware.tx_mac` with the ESP32 Serial Monitor station MAC. |
| Live capture requested on Windows | Run live mode on the Pi; use demo/replay on Windows. |
| Low-quality / gap error | Original raw data is retained. Fix capture, then re-record; the software refuses to fill long outages with invented samples. |

## 9. Stop

In the running terminal, press **Ctrl+C**. Stop a trial using Cancel first when possible. Do not unplug the Pi while it writes files; use its normal shutdown command. Back up raw real recordings before future processing changes.
