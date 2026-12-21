# First real hotspot CSI pilot

All 2,296 packets decoded into 64 complex bins each from transmitter 66:77:2b:d4:56:a1 on channel 12, 20 MHz. This is real hardware pilot data, not a labelled activity trial.

Duration: 19.653 seconds; mean rate: 116.78 packets/s; largest gap: 0.592 seconds. Two gaps exceed the existing 0.25-second limit, so the full capture is rejected for continuous preprocessing. Mixed frame types and unverified per-packet PHY also require attention. No quality limits were relaxed, and this file has not been added to the reviewed activity dataset.

See inspection.json for diagnostics and raw_pilot.npz for the extracted raw complex values. Original PCAP remains in the setup-kit folder.
