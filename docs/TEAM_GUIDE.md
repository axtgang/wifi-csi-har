# Team guide: current setup, dataset and CNN pilot

This is the state of the project after the first multi-person collection (24 Sep 2026).
Read this first if you are joining the project from the repository.

## Where things are

| Folder | What is in it |
|---|---|
| `app.py`, `csi_studio/`, `web/` | Recording Studio and the cleaning pipeline |
| `firmware/`, `scripts/` | ESP32 transmitter code, Pi setup and helper scripts |
| `data/dataset/` | The final dataset, sorted by person and activity |
| `data/archive/` | Raw Pi recordings and older exports (not in Git) |
| `ml/train_cnn.py`, `ml/predict_cnn.py` | Train the CNN, and show its predictions |
| `ml/` (other files) | Dataset building and other experiments |
| `presentation/` | Review slides, study notes and figures |
| `reports/class-demo/` | Trained model and result used for the class demo |
| `reports/cnn-269/` | Accuracy tests on all 269 trials |
| `reports/cnn-pilot/`, `reports/gait-id/`, `reports/room-b-review/` | First CNN, walking-pattern test, new-room check |
| `reports/pilots/` | Early hardware and signal checks from 24 Sep 2026 |
| `docs/`, `tests/` | Guides and automated tests |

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

### Recording tips learnt the hard way

- Set **Subject** before each person's first trial. The Studio can relabel activity but not subject.
- Keep the empty-room RSSI around −55 to −64 dBm. Don't move the devices between people.
- Nobody should stand next to either device between trials. That caused an 11 dB drop and packet loss.
- Start the movement right on the cue. Falls must be **decisive** (use a mat): gentle falls look like sitting down.

## 2. The dataset (`data/dataset/`)

269 kept trials in two rooms, 9 s each (2 s still, 5 s activity, 2 s still):
172 in `room_a` (P01–P04) and 97 in `room_b` (P01 31, P02 29, P03 37).

| | Empty | Walking | Sitting down | Falling | Total |
|---|---|---|---|---|---|
| P01 | 14 | 23 | 17 | 21 | 75 |
| P02 | 10 | 18 | 19 | 23 | 70 |
| P03 | 16 | 24 | 19 | 26 | 85 |
| P04 | 9 | 10 | 10 | 10 | 39 |
| **All** | 49 | 75 | 65 | 80 | **269** |

The CNN pilot results in section 3 were measured on the earlier 172-trial `room_a` set; re-run `ml/cnn_pilot.py` to update them.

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

## 4. Next steps

1. Record more people, and 20+ decisive falls and sit-downs per person.
2. Re-record P02's empty room. Add a second room/layout if possible.
3. Model: add the PCA motion signals (`signals`) as a second input; crop to the activity window; more seeds.
