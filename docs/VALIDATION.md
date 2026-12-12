# Verification record — 24 September 2026

## Checked on this Windows laptop

- **33 automated tests passed**, using the new project's own Python environment. See `reports/test-results.txt`.
- Strict Nexmon packet decoding: modern/legacy headers, signed complex values, sender/channel/chip/width checks and active-tone order.
- Classic PCAP parsing: byte orders, micro/nanosecond timestamps, Ethernet/VLAN/raw IPv4/Linux cooked headers, truncation and wrong-port rejection.
- Numerical processing: known-rank PCA, band-pass attenuation, isolated outliers, fixed image scale, constant signals, invalid/duplicate timestamps, outage rejection and shortfall checks.
- Review/export: labels, subjects, source separation, padded array lengths, invalidation after label changes, quality rejection, cancellation preserving raw data and HTTP error handling.
- Gated replay and synthetic provenance preservation, including replay of previously replayed synthetic data.
- Real local UDP socket ingestion tested with a generated Nexmon-format fixture: one supported packet accepted, one malformed packet rejected, RSSI decoded. This is **not radio capture**.
- A time-paced nine-second replay passed through the recording service, processing, Keep and export with all **900 packets** and original timestamps preserved.
- Browser workflow exercised: form labels, guided Record, generated review image, Keep, relabel and Discard. The UI test trial is retained as discarded and excluded from the example export.
- JavaScript syntax checked with Node; Python source parsed using Python 3.9 grammar. Runtime tests used Python 3.12 on Windows, not a Pi ARM processor.
- Five included synthetic examples exported as images `[5,224,224]`, PCA signals `[5,900,3]`, labels and subjects `[5]`. Each has an explicit synthetic flag. See `reports/software_verification.json` and `reports/demo/index.html`.

## Not established by these checks

- Arduino firmware compilation/upload or actual transmitter rate on the user's board.
- Pi OS installation, matched Nexmon driver operation, live ESP32→Pi CSI reception or sustained packet rate.
- Bash setup script execution on the Pi (scripts reviewed, not run on target).
- Real volunteer data, class separability, model accuracy, Pi processing latency, real-time recognition or fall alerts.

The portable Arduino CLI and ESP32 core 3.2.0 were downloaded into a project-local work directory for compilation. CLI discovery stopped at a Windows access/path error before C++ compilation. A direct compiler attempt also failed at toolchain/header path lookup. These are **not passing compile results**; verify in Arduino IDE on the normal Windows installation before Upload. No device was flashed and no microSD card was changed.

## Physical acceptance steps

Follow `HARDWARE_SETUP.md`. First verify/compile and upload the firmware, confirm the station MAC/channel/OFDM settings and serial send counters, validate the Pi model/kernel/driver, then save an independent packet capture. Record an empty-room pilot and a walking pilot and compare raw/processed results before enrolling volunteers.

The 30% **software implementation** is supplied. The physical-installation and initial-collection portions of the user's 30% plan remain pending hands-on validation. Use this distinction in presentations rather than claiming the entire experimental phase has already been completed.


## Hardware-arrival preparation (24 September 2026)

Added a read-only laptop readiness task and an ordered afternoon checklist. Readiness passed on this laptop. Downloaded the exact Pi image (official SHA-256 matched; ZIP integrity passed), Raspberry Pi Imager, matching Nexmon archive and CP210x driver (ZIP integrity passed) into the sibling setup kit. Reattempted ESP32 compilation: Arduino package loading still fails with Access is denied before compilation. No SD card was written, firmware uploaded or Pi hardware tested. The project transfer archive excludes the Windows virtual environment; Pi dependencies still require installation.


## Firmware header error follow-up

The user-run compiler reached ESP32 core 3.2.0 but reported `bits/c++config.h: No such file or directory`. The header exists. Copying the deeply nested toolchain also reproduced Windows long-path errors; the copy then completed using extended-length paths. A shorter toolchain copy now lives at `C:/Users/abhis/Documents/Codex/esp32-tools`, and firmware.ps1 prefers it and a short build directory on this laptop. The original toolchain and project are retained. Automated Arduino execution still fails at package loading with Access is denied, so a user-run Verify task is required to confirm whether the shorter paths resolve the original compiler error. This change is not a claim of a successful firmware build.
