# Phone/laptop traffic pilot: no ESP32

Status (2026-09-24): real phone-to-Pi CSI capture and offline preprocessing confirmed. The laptop is forced to 802.11g; the phone hotspot is currently on channel 11. Its BSSID changed from 66:77:2b:d4:56:a1 (used for the analysed pilots) to 0e:e4:ff:11:3e:8a (latest Windows screenshot). The gateway remains 10.201.240.154. The launcher now accepts --phone-mac so the current transmitter can be selected without editing source files. Three complete still/walking/still pilots were analysed. Reliable motion recognition has not been established. These pilots have not been added to the reviewed activity dataset.

## Current evidence and recording dashboard

The three complete pilots contained 8,522, 9,329 and 8,511 QoS data frames. Their maximum whole-session gaps were 0.146, 0.072 and 0.229 seconds respectively. The first and third pilots passed all three phase-level processing gates. The second pilot's final still phase was flagged for exceeding the existing upper rate limit. A separate attempted repeat stopped during preflight after a 0.342-second gap; it has no activity phases.

Using the unchanged amplitude pipeline and excluding two seconds at phase edges, walking RMS exceeded the initial still RMS by approximately 7%, 37% and 31%. Relative to the final still period the increases were approximately 12%, 22% (flagged phase) and 2%. This is preliminary, inconsistent contrast, not detection accuracy or proof of class separability. Raw data, analysis and plots are under reports/pilots/motion-check-* on the laptop.

`config_phone.yaml` preserves the original processing limits and saves to `data_phone/real` for live collection. It includes the phone transmitter and traffic method in each trial's configuration metadata. `config.yaml` remains the original ESP32 profile. The 802.11g link supports the legacy 52 occupied tones used by this pipeline; unlike the intended ESP32 transmitter, individual PHY rates are not fixed or recorded. A 100 Hz resampled output does not prove uniform physical sampling or effective 30 Hz signal bandwidth.

The new Pi launcher is `sudo .venv/bin/python scripts/start_phone_studio.py --channel 11`. It establishes the restricted csi-capture group/capabilities described in HARDWARE_SETUP.md, selects phone QoS frames, verifies Ethernet routing and actual capture as the pi user, and launches the web app as that user. Traffic and the dashboard stop on Ctrl+C or the 15-minute session limit. No boot service is installed. Its default gateway is 10.201.240.154; `--gateway` and `--channel` must match the current network. It cannot discover a changed hotspot channel from Windows automatically. Confirm `netsh wlan show interfaces` before each session.

Windows syntax, dry-run and configuration checks passed. The new launcher still requires its first end-to-end run on the Pi. Initial dashboard collection should verify one walking recording, review its quality, then keep or discard it. An occupied still period must not be labelled as an empty room. Do not replace the main dataset configuration or claim that a passed capture gate validates human activity recognition.

The existing phone hotspot and laptop exchange Wi-Fi frames. The Pi observes those frames using Nexmon; it remains connected to the laptop over Ethernet for SSH. This does not require installing Nexmon on the phone or obtaining CSI from Windows.

## First collect connection details

In Windows PowerShell run `netsh wlan show interfaces`. Record channel, band, radio type, connected BSSID and laptop Wi-Fi physical address. Use only your own devices. This capture script currently supports 2.4 GHz channels 1-11 and 20 MHz. A 5 GHz or 40 MHz link needs adjustment before this profile can be used. Windows connection radio type alone does not prove every packet's modulation or bandwidth.

If Windows requests location access or elevation, use its own settings/prompt; no privacy setting has been changed by the assistant. Keep Windows Internet Connection Sharing and the Pi Ethernet link in place.

## Pilot sequence after the channel and sender are known

1. Transfer the updated `scripts/nexmon_setup.sh` from the laptop to the same scripts folder on the Pi. The Pi's earlier project copy does not automatically receive laptop edits.
2. Confirm Ethernet SSH, the pinned kernel and receiver tools still pass preflight. If `wpa_cli -i wlan0 ping` returns PONG, stop that interface's supplicant using `sudo wpa_cli -i wlan0 terminate`. Do not disable Ethernet or change its addresses.
3. Configure the receiver with the actual observed channel and transmitter MAC, adding `--frame-type any` for the diagnostic pilot. This keeps the MAC filter while omitting the ESP-NOW action-frame filter. `--frame-type qos` narrows to 0x88 frames if those are confirmed in the traffic. The default remains `espnow` for the original hardware plan.
4. Generate bounded traffic through the laptop Wi-Fi to its own hotspot (or another endpoint on that hotspot). Confirm the route uses Wi-Fi; sending to the Pi's Ethernet IP does not generate the required Wi-Fi traffic. Start with a short connectivity/packet-presence trial, then use paced traffic once a responding local endpoint is identified. Avoid large internet downloads over mobile data.
5. Check actual UDP CSI on **wlan0**, not mon0, and save a uniquely named raw PCAP using full packet capture. Keep ordinary monitor-mode traffic separately if required to inspect radio metadata. Merely bringing up mon0 does not prove CSI extraction.
6. Inspect MAC, channel width, packet size, frame types, timestamps, received rate and outages. Only then adapt the recording configuration, provenance and processing for this transmitter. Do not describe an ordinary ping every second as 100 Hz sampling or relax quality checks to force a passing result.

## Processing limitations

The original profile selects 52 occupied legacy OFDM tones at a controlled 6 Mbps. Normal Wi-Fi can change PHY rate, aggregation, channel width and spatial streams. HT20 has a different occupied tone set; the legacy 52-bin region can be an explicitly documented common subset only after the captured mode/data are checked. It must not be mislabelled as the full HT tone set. Preserve raw 64-bin complex CSI before making that decision. Changing the plotted/resampled rate cannot create missing physical observations.

Store these pilots separately from ESP32 trials. Document transmitter, link settings, capture method and measured rate. There is no trained recognizer in the current 30% stage, and synthetic/replayed samples are not live evidence.

Reference: https://github.com/seemoo-lab/nexmon_csi#frequently-asked-questions explicitly describes generating traffic between connected Wi-Fi devices (e.g. iperf), MAC and frame-byte filters, and mode-dependent subcarriers.
