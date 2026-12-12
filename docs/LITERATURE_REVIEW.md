# Literature review and relationship to the base paper

## Base paper

Muaaz, M., Chelli, A., Gerdes, M. W. and Pätzold, M. **Wi-Sense: a passive human activity recognition system using Wi-Fi and convolutional neural network and its integration in health information systems.** *Annals of Telecommunications* 77, 163–175 (2022); published online 13 July 2021. [Publisher's open-access article, DOI 10.1007/s12243-021-00865-9](https://link.springer.com/article/10.1007/s12243-021-00865-9).

The authors used Intel 5300-equipped laptops at 5.745 GHz/20 MHz, with one transmit antenna and two receive antennas. They obtained 30 reported subcarriers per link at a target 1,000 packets/s. Nine volunteers performed walking, falling onto a mattress, sitting on a chair and picking an object up. The processing used a ratio of simultaneously received complex CSI links, complex-domain PCA, low-pass filtering and spectrograms for a CNN. The reported 97.78% accuracy belongs to their experiment. Their discussion leaves further cross-environment and real-time evaluation for future work.

Our project is an **adaptation inspired by that paper**, using single-link amplitude processing, a different radio platform/rate and an additional empty-room class. Its result cannot be assumed to match theirs. The paper's CSI-ratio method needs two simultaneous receive channels; our Pi receiver path provides no such pair. These differences prevent claiming an exact reproduction.

## Comparing sensing approaches

The following table is a design comparison for this project, not a measured performance ranking.

| Approach | Information collected | Practical consideration |
|---|---|---|
| Camera-based HAR | Images/video of the person and surroundings | Can expose identifiable visual information; viewpoint and occlusion matter. |
| Wearable HAR | Motion measurements from a device carried on the body | Participant must carry, charge and position the sensor. |
| Our Wi-Fi CSI approach | Radio-channel measurements between fixed devices | No camera or wearable required; recordings still reveal activity-related information and need controlled access. |

“Device-free” means the participant does not carry a sensing device. It does not mean no hardware is needed. “Camera-free” also does not make the resulting activity records automatically anonymous or privacy risk-free.

## Why the hardware details change the method

Nexmon extracts CSI from OFDM Wi-Fi frames. Its documented Pi chipset format uses interleaved signed real/imaginary values and produces 64 FFT bins for a 20 MHz channel. It distinguishes legacy OFDM and HT/VHT active subcarrier masks. Therefore, firmware rate, bandwidth, parser and mask must agree. [Nexmon CSI documentation](https://github.com/seemoo-lab/nexmon_csi).

ESP-NOW carries its payload in vendor-specific action frames and defaults to 1 Mbps. Our intended Nexmon capture path therefore explicitly requests an OFDM-compatible rate and requires a real reception check. The Pi is a passive CSI observer in this design, not an ESP-NOW application receiver. [Espressif ESP-NOW documentation](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-reference/network/esp_now.html).

Do not assume that every Pi OS image works with a prebuilt Nexmon driver. The selected kernel, architecture, Wi-Fi firmware and module must form a matched installation. See the hardware guide supplied with this project for the chosen installation path and checks.

## What our processing steps demonstrate

1. **Complex decoding:** convert the receiver's stored real/imaginary samples into channel values without inventing extra antennas.
2. **Amplitude extraction:** select the signal representation used for this baseline.
3. **Uniform resampling:** prepare an evenly spaced time axis for subsequent filters; interpolation cannot restore the information lost in long packet gaps.
4. **Hampel filtering:** flag/replace local amplitude outliers; inspect that genuine short motions are not removed.
5. **Band-pass filtering:** retain the configured temporal frequency band. The selected 0.3–30 Hz setting is a starting configuration, not an experimentally established optimum.
6. **PCA:** compact correlated subcarrier variation. High explained variance does not prove better activity classification.
7. **Gaussian-window spectrogram:** visualise the time-varying spectrum of processed amplitude components. It is not a calibrated signed Doppler/velocity measurement; amplitude processing loses phase information.
8. **Dataset export:** preserve labels and provenance so later evaluation can separate people, sessions and layouts correctly.

Our proposed method must be evaluated on this hardware and our own recordings. We will not claim environmental independence from PCA, successful falling recognition from a single plot, or clinical performance from a classroom demonstration.

## Evidence to gather next semester

Compare raw/filtered signals, record the discarded-trial rate, and test whether useful information survives preprocessing. Compare model performance with/without PCA and with justified filter alternatives using only training/validation data for decisions. Report class-wise precision, recall and F1, confusion matrices, results per held-out participant, and separate live latency/false-alert measurements. Recordings from a second room layout should support a distinct generalisation experiment rather than be mixed indiscriminately into all splits.
