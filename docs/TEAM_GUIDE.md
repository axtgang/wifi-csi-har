# Team guide: current setup, dataset and CNN pilot

This is the state of the project after the first multi-person collection (24 Sep 2026).
Read this first if you are joining the project from the repository.

## 1. Hardware setup that works

| Part | Setting |
|---|---|
| Transmitter | ESP32 Dev Module (CP2102), `firmware/csi_tx/csi_tx.ino`, Arduino-ESP32 core **3.2.0** (4.x does not compile) |
| Transmitter MAC | `30:76:F5:E1:36:B0` (already in `config.yaml`) |
| Receiver | Raspberry Pi 4, 2022-01-28 Bullseye image, kernel 5.10.92-v7l+, Nexmon CSI |
| Wi-Fi channel | **3** (20 MHz). Channels 6 and 11 were congested by phone hotspots and campus APs |
| Packet rate | 100 packets/s target; expect 93–99/s on channel 3 |

The channel must match in three places: `CHANNEL` in the firmware, `hardware.channel` in
`config.yaml`, and `--channel` for `nexmon_setup.sh`.

**Phone hotspots:** set them to **5 GHz**. A 2.4 GHz hotspot on the same channel caused 25–40% packet loss.

### Start the Pi (after every reboot)

```bash
cd ~/projects/WiFi-CSI-Recording-Studio && sudo bash scripts/nexmon_setup.sh --mac 30:76:F5:E1:36:B0 --channel 3 && sudo timeout 12 tcpdump --immediate-mode -i wlan0 -nn -c 100 'udp dst port 5500' | tail -3 && .venv/bin/python app.py --source live --config config.yaml --host 0.0.0.0 --port 8765
```

`100 packets captured` means reception works. Then open `http://<pi-address>:8765`.
With a direct Ethernet cable the Pi was at `169.254.220.142`. The laptop also had
`169.254.1.1/16` added on the Ethernet adapter, so SSH uses `-o BindAddress=169.254.1.1`.

### Recording from a different laptop

The Pi does all the capturing and stores the trials on its SD card; the laptop is only an SSH
terminal and a browser. Any Windows laptop works and nothing needs reflashing:

1. Connect the Ethernet cable to the Pi and power the ESP32 (any USB power source).
2. In **PowerShell as Administrator**, give the wired adapter the address the Pi expects
   (`Get-NetAdapter` shows the adapter name; "already exists" is fine):
   ```powershell
   New-NetIPAddress -InterfaceAlias "Ethernet" -IPAddress 169.254.1.1 -PrefixLength 16
   ping 169.254.220.142
   ```
3. `ssh -o BindAddress=169.254.1.1 pi@169.254.220.142` (type the password straight away; the
   prompt times out after about 2 minutes), then paste the start command above.
4. Open `http://169.254.220.142:8765`, check about 90–100 packets/s, and continue with the
   next subject ID.

If that laptop shares a phone hotspot, keep it on 5 GHz. Windows sometimes drops the extra
address after a reboot or replug; repeat step 2 if the ping stops answering.

### Recording tips learnt the hard way

- Set **Subject** before each person's first trial. The Studio can relabel activity but not subject.
- Keep the empty-room RSSI around −55 to −64 dBm. Don't move the devices between people.
- Nobody should stand next to either device between trials. That caused an 11 dB drop and packet loss.
- Start the movement right on the cue. Falls must be **decisive** (use a mat): gentle falls look like sitting down.

## 2. The dataset (`data/dataset/`)

172 kept trials, one room (`room_a`), 9 s each (2 s still, 5 s activity, 2 s still).

| | Empty | Walking | Sitting down | Falling | Total |
|---|---|---|---|---|---|
| P01 | 10 | 13 | 10 | 11 | 44 |
| P02 | 10 | 9 | 11 | 11 | 41 |
| P03 | 10 | 16 | 11 | 11 | 48 |
| P04 | 9 | 10 | 10 | 10 | 39 |

```
data/dataset/
  dataset_all.npz            all trials (Studio export format: images, images_rgb, signals, labels, subjects, ...)
  index.csv                  one row per trial: subject, activity, trial id, folder
  corrections.json           relabels and dropped trials that were applied
  P0x/dataset_P0x.npz        the same, one person
  P0x/<activity>/<trial>/    spectrogram.png (colour), spectrogram_gray.png, signals.csv (3 PCA components @100 Hz), info.json
  P0x/<activity>/_overview.png
  *.png, cross_subject_summary.json   similarity checks
```

Curation decisions live in `ml/dataset_rules.json`. To rebuild from a fresh Studio export:

```powershell
.\.venv\Scripts\python.exe ml\build_dataset.py <path to exported dataset.npz> data\dataset
```

Known data issues:
- Falls are weak and often resemble sitting down.
- P02's empty-room trials contain a low-frequency band, probably someone moving nearby. Consider re-recording them.
- P03's walking contains a thin fixed-frequency interference line.

## 3. CNN pilot (`ml/cnn_pilot.py`, results in `reports/cnn-pilot/`)

ImageNet-pretrained ResNet-18 fine-tuned on the 224×224 colour spectrograms, with time-shift,
gain, mask and noise augmentation. It is evaluated **leave-one-person-out**: train on 3 people,
test on the 4th.

| | Result |
|---|---|
| Accuracy on unseen people | **71%** (macro-F1 0.69; chance 25%) |
| Per held-out person | P01 68%, P02 68%, P03 66%, P04 80% |
| Empty / walking recall | 97% / 100% |
| Sitting down / falling recall | 48% / 37%, mostly predicted as walking |
| Random split (optimistic reference) | 77% |

The bottleneck is the data (sitting down vs falling), not the model; a simple nearest-match
baseline also reaches about 70%.

Setup and run (CPU is fine, about 40 min; a CUDA build of PyTorch is much faster):

```powershell
py -3.13 -m venv .venv-ml
.\.venv-ml\Scripts\python.exe -m pip install -r ml\requirements-ml.txt
.\.venv-ml\Scripts\python.exe ml\cnn_pilot.py --epochs 20 --seeds 2
```

The trained model (`reports/cnn-pilot/cnn_pilot_resnet18.pt`, 43 MB) is not in Git. Re-create
it with the command above, or share it as a release file.

## 3b. CNN v2 (`ml/cnn_v2.py`, results in `reports/cnn-v2/`): current best

The same ResNet-18 on the same images, trained from random weights at lr 1e-3 for 40 epochs.
**85% on unseen people** (macro-F1 0.85): P01 73%, P02 88%, P03 86%, P04 87%; empty 100%,
walking 96%, sitting down 76%, falling 67%. Walking is no longer mistaken for sitting down or
falling; what remains is sitting down ↔ falling, which needs more and more decisive trials.

The planned extras were tested and did not help on this data, so they are off by default
(`--signals` adds the PCA signal branch, `--crop 5` crops to the activity, `--pretrained` uses
ImageNet weights). See `reports/cnn-v2/ABLATION.md` for all six variants.

```powershell
.\.venv-ml\Scripts\python.exe ml\cnn_v2.py                  # about 25 min on a 4-core CPU
.\.venv-ml\Scripts\python.exe ml\cnn_v2.py --save-model     # also trains a final model on everyone
```

## 4. Next steps

1. Record more people, and 20+ decisive falls and sit-downs per person.
2. Re-record P02's empty room. Add a second room/layout if possible.
3. Model: re-run `ml/cnn_v2.py` (and the ablation flags) after each recording round; try `--pretrained`
   at lr 1e-3 if the ImageNet weights help; more seeds for steadier numbers.
