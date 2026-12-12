# Project scope: the first 30%

**Project:** Device-Free Human Activity Recognition using Wi-Fi CSI with ESP32 and Raspberry Pi.

This is a new implementation in `WiFi-CSI-Recording-Studio`. The previous SHARP project remains separate. The present deliverable is the recording, review, preprocessing and dataset-preparation stage. It does not contain a trained activity classifier or a working fall alert.

## What the system measures

CSI is a **complex-valued channel measurement**; it contains amplitude and phase. It is not simply signal strength or amplitude. This implementation retains complex CSI in recordings and uses its amplitude for the processing baseline. Amplitude changes may contain motion-related information, but environmental changes, interference and device gain changes can also affect them. A plot alone does not establish that an activity is recognisable.

## Hardware and data path

```text
ESP32-WROOM-32 / ESP32-S3 transmitter
    fixed 2.4 GHz channel, 20 MHz, target 100 packets/s
    explicitly configured OFDM-compatible transmission
                          |
                          v
Raspberry Pi 4 built-in Wi-Fi + compatible Nexmon CSI firmware
    capture selected transmitter's CSI; manage the Pi over Ethernet
                          |
                          v
Recording Studio: status -> trial labels -> guided recording
                          |
                          v
Raw CSI + trial metadata + quality checks
                          |
                          v
Amplitude -> uniform 100 Hz -> Hampel filter -> 0.3–30 Hz band-pass
                          |
                          v
Per-trial PCA, top 3 components -> Gaussian-window spectrogram
                          |
                          v
Review -> keep / relabel / discard -> images and numeric dataset
===================== END OF CURRENT SCOPE =====================
                          |
                    Next semester
                          v
More participants/layouts -> train/evaluate models -> live inference
```

The packet target is a requested transmission rate, not a guarantee of 100 valid received packets each second. The dashboard must report the measured received rate. The Pi observes radio frames; an ESP-NOW pairing or association with the Pi is not required merely to extract CSI.

For the selected legacy OFDM, 20 MHz profile, the design expects 64 FFT bins and selects the 52 active subcarriers. Changing the PHY mode changes the valid-bin mask; “52 usable” must not be applied indiscriminately to every 20 MHz recording. Nexmon's supported chip/firmware, CSI payload, OFDM requirements and mode-dependent carriers are documented in its [official repository](https://github.com/seemoo-lab/nexmon_csi). ESP-NOW's default transmission rate must not be assumed suitable: see the [Espressif protocol documentation](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-reference/network/esp_now.html).

## Included outputs and acceptance checks

| Deliverable | What makes it reviewable |
|---|---|
| Literature and design | Explain the scientific basis, limitations and hardware decisions. |
| Transmitter firmware | Source and programming instructions; actual board compilation/flashing must be verified with the installed board package. |
| Pi capture setup | Repeatable configuration and compatibility checks; real packets must be demonstrated on the chosen Pi image. |
| Recording Studio | Capture source clearly identified, metadata recorded, guided trial, review decisions and counts. |
| Signal processing | Documented parameters, intermediate signals, PCA variance and final spectrogram. |
| Dataset preparation | Retained trials exported with labels and subject/session/trial provenance. |
| Initial collection | Actual consenting volunteers, all five activities, quality-reviewed recordings; requires the user's hardware and participants. |

The software can be exercised with simulated input or saved recordings before hardware is available. **Simulated data validates software operation only.** It is not a volunteer dataset, evidence of human activity separability, or evidence that the ESP32-to-Pi radio link works. A saved real recording is useful evidence of decoding and processing, but replay does not prove current live reception.

## Configuration and scope decisions

- Activities are `walking`, `falling`, `sitting_down`, `picking_up`, and `empty`.
- Default prompts are countdown 3 s, stillness 2 s, activity 5 s, stillness 2 s. They are configurable. The recorded and processed clip contains the full **9 s stillness/activity/stillness sequence**; countdown is excluded. Actual phase timestamps are saved in metadata. The spectrogram is **not cropped to the 5 s activity interval**. A trial label describes the action in its central phase, not a prediction at every instant.
- The operator enters subject ID, environment/layout, activity and note. Trial IDs are automatic. The current session ID is derived from UTC date plus environment/layout, so separate visits in the same layout on the same UTC day share that session ID. Record separate run IDs in notes and account for this limitation when planning future splits; there is no separate session/group input field in this version.
- Raw capture artifacts are `raw.npz` (complex CSI and timestamps), `packets.csv` (packet metadata) and, where real firmware bytes are available, `nexmon_payloads.jsonl` (original UDP payload bytes encoded as base64). Discard retains raw trial files but excludes the trial from accepted image folders and dataset exports.
- Do not remove the empty-room label: it is part of this project's requested five-class design.
- The 224 × 224 spectrogram is a model input representation. Keep the numerical frequency/time information and processing settings too; image dimensions are not a physical sampling rate.
- No dual-receiver CSI ratio or claimed phase calibration is part of this amplitude baseline. Retained phase may be plotted for inspection, but unwrapping it does not make it calibrated.
- Per-trial PCA is an independent signal transform for each trial. Its axes can vary between trials; PCA components are not fixed body-motion channels. Store its settings and explained variance.
- Full-trial interpolation/filtering/PCA is offline preparation. Future live recognition must reproduce the chosen windowed transformations, account for processing delay and be evaluated separately.

## Not yet demonstrated by software delivery

Real CSI reception, received packet stability, human data collection, reproducible differences between activities, unseen-person accuracy, classroom generalisation and fall detection all require experiments. Do not replace these with generated examples. “30% complete” is a review milestone to agree with the professor, not an accuracy score.

The future 100% phase includes approximately 8–10 volunteers, multiple sessions and at least two layouts, CNN and classical baselines, leave-one-subject-out evaluation, and a measured Raspberry Pi live demonstration. A fall alert would be a research demonstration, not a validated medical monitoring system.
