# Understand the code and results

This project prepares CSI data. It contains no trained recognition model. Labels such as Walking describe what the operator selected, not a prediction.

## The main files

| File | Responsibility |
|---|---|
| `firmware/csi_tx/csi_tx.ino` | Runs on ESP32. Broadcasts small ESP-NOW probes at a target 100/s using 6 Mbps OFDM. Prints station MAC and transmitter counters. |
| `scripts/nexmon_setup.sh` | Runs on Pi after matching firmware is installed. Checks the hardware/kernel/network before setting channel/MAC/action-frame capture parameters. |
| `scripts/pi_preflight.sh` | Read-only check of Pi model, kernel, Ethernet and required tools. |
| `app.py` | Starts the local HTTP server. Serves the browser interface and recording/review/export endpoints. |
| `web/index.html`, `style.css`, `studio.js` | Form, live chart, countdown, review images and dataset controls. No external website or CDN is required. |
| `csi_studio/capture.py` | Receives live UDP/tcpdump data or a saved replay; keeps capture status and passes selected packets to a trial recorder. |
| `csi_studio/decoder.py` | Validates the Nexmon header, hardware ID, bandwidth, stream, channel and sender. Decodes signed real/imaginary values into complex CSI. |
| `csi_studio/service.py` | Coordinates countdown, still/activity/still, processing and review. Cancelled/failed captures retain received raw samples. |
| `csi_studio/processing.py` | Signal processing, PCA, spectrograms, quality checks and explanatory figures. |
| `csi_studio/storage.py` | Per-trial metadata, review history, raw arrays, class image folders, manifest and dataset export. |
| `csi_studio/synthetic.py` | Mathematical signals used only for software demonstration/tests. These are not a substitute for real CSI experiments. |
| `record.py` | Guided recording from a terminal rather than the web page. |
| `process.py` | Reprocess an existing raw NPZ or classic PCAP into a fresh output folder. |
| `inspect_dataset.py` | Counts kept trials, generates a self-contained HTML report and optionally exports the dataset. |
| `config.yaml` | Channel/MAC, capture interface, timings, filter and image settings. |

## How a real packet becomes an image

1. **Decode:** the documented Pi 4 format contains an 18-byte header followed by 64 pairs of signed 16-bit values. Each pair becomes real + j×imaginary. Unsupported chip/width/sender formats are rejected instead of silently reshaped.
2. **Select active tones:** FFT order is shifted, then indices −26 through −1 and +1 through +26 are selected. These are 52 occupied legacy OFDM tones, including four pilots. DC and guard tones are excluded.
3. **Amplitude and diagnostic phase:** amplitude is the magnitude of complex CSI; phase is its angle. The project saves phase for inspection but does not use CSI ratio or claim phase correction.
4. **Quality and time:** check finite values, duplicates, order and gaps. Resample each amplitude trace to 100 Hz with interpolation only across acceptable short gaps. A gap over 0.25 seconds rejects processing.
5. **Hampel:** a sliding median/MAD detector replaces isolated amplitude outliers. Default window is 11 samples, threshold 3 robust standard deviations.
6. **Relative amplitude:** divide each tone by its trial median, then subtract one. This makes changes relative to the baseline; it does not normalize each quiet trial to unit variance.
7. **Band-pass:** a fourth-order Butterworth design retains 0.3–30 Hz using stable second-order sections and forward/backward filtering. This is offline zero-phase processing of a complete trial, not a causal streaming filter.
8. **PCA:** center the filtered 52-column signal, use SVD, and retain three unwhitened components. Save loadings, mean and retained-variance ratios. The transform is computed separately for each trial. A future real-time window must repeat the same processing; any future global learned transform must be fitted only on training data.
9. **Spectrogram:** Gaussian STFT, 1.28-second window, 0.05-second hop, summed power of the three components divided by 52. Power uses a fixed −60 to 0 dB scale, then becomes a 224×224 grayscale image. Per-image contrast stretching is avoided so a quiet recording stays quiet.
10. **Review:** the operator checks timing/quality, then keeps, relabels or discards. Only kept quality-passing trials enter exported data.

The entire recorded trial is processed, including 2 seconds still + 5 seconds activity + 2 seconds still. Phase timestamps are recorded in metadata. This version does not crop the activity interval into a separate image. Nine seconds gives limited evidence near the 0.3 Hz cutoff; use pilot comparisons to choose final collection timings, then keep those timings consistent.

## What each result means

| Result | Interpretation | What it does not prove |
|---|---|---|
| Raw amplitude plot | The channel's measured magnitude varies across time and tones. | A particular person/activity caused every change. |
| Filtered signal | Relative changes retained after the configured processing. | All interference has been eliminated. |
| PCA components | Three directions retaining much of the filtered signal variation. | High retained variance means high recognition accuracy. |
| Spectrogram | The frequency content of amplitude changes over time. | Signed Doppler, human velocity or an activity prediction. |
| Packet shortfall estimate | Fewer observed packets than expected at the configured target rate/duration. | Exact RF packet loss; Nexmon does not expose our transmitter payload counter here. |
| Dataset counts | Number of reviewed, kept trials per activity in the selected mode. | Number of real volunteers unless those trials actually came from real participants. |

## Data shapes and provenance

For a nominal nine-second trial:

- `raw.npz`: `timestamps[N]`, `csi[N,64]` complex, plus available RSSI, MAC, raw sequence and origin/synthetic flags. N depends on actual received packets.
- `processed.npz`: amplitudes `[T,52]`, phase diagnostics `[N,52]`, PCA scores `[T,3]`, PCA loadings `[3,52]`, spectrogram values and a `[224,224]` image. T depends on the valid capture span after resampling.
- Export `dataset.npz`: `images[trials,224,224]`; `signals[trials,max_T,3]`; `lengths[trials]` identifies the real samples before padding. Also labels, subjects, environments, sessions, trial IDs, provenance and synthetic flags. Load with `numpy.load(..., allow_pickle=False)`.
- `metadata.json` is authoritative for current labels and review history. Relabeling also updates the annotation snapshot embedded in `processed.npz`; numerical measurements remain unchanged.
- Raw timing stays unchanged during replay. Guided playback wall-clock times do not recreate the original experiment's activity timing. Replays retain source hash/path and remain separate from real collection.

Session is currently derived from UTC date and environment. Use distinct environment/run identifiers if you collect multiple independent setups the same day. Keep an external collection log as described in `COLLECTION_PROTOCOL.md`.

## Future model evaluation

Keep complete trials together. Hold out people for leave-one-subject-out testing; do not scatter overlapping pieces of the same recording between training and testing. Any dataset-wide scaling/PCA/feature selection belongs inside each training fold. Per-trial PCA is an input transformation, not an evaluated classifier. Empty-room recordings have session/layout provenance, not a human subject identity; handle them explicitly when designing subject-independent evaluation.

The 100% stage will add models and live inference. It will need physical performance measurements and preprocessing/window compatibility checks; this code does not claim that those have already been established.
