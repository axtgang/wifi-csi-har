"""Strict decoder for Pi 4 BCM43455c0 Nexmon CSI, 20 MHz, one RX stream.

This is an independently written parser. Format references:
https://github.com/seemoo-lab/nexmon_csi/blob/master/src/csi_extractor.c
https://github.com/seemoo-lab/nexmon/blob/master/patches/include/firmware_version.h
Both legacy (four-byte magic) and RSSI (two-byte magic) headers are 18 bytes.
"""
from dataclasses import dataclass, field
import math
import re
import struct
from typing import Optional

import numpy as np


class DecodeError(ValueError):
    """The datagram is not the explicitly supported capture format."""


@dataclass
class Packet:
    timestamp: float
    csi: np.ndarray
    source_mac: str
    sequence: int
    rssi: Optional[int] = None
    metadata: dict = field(default_factory=dict)


def normalize_mac(value: str) -> str:
    text = str(value).strip().lower().replace("-", ":")
    if not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", text):
        raise ValueError("MAC address must look like aa:bb:cc:dd:ee:ff")
    return text


def decode_nexmon(payload: bytes, timestamp: float,
                  expected_mac: Optional[str] = None,
                  expected_channel: Optional[int] = None) -> Packet:
    """Decode UDP *payload*, not an Ethernet/IP frame.

    CSI stays in firmware FFT order and retains real and imaginary components.
    ``sequence`` preserves the firmware's 16-bit field unchanged; do not use
    this field as an application-level ESP-NOW counter or exact loss measure.
    RSSI is unavailable in the old four-magic-byte header and returns None.
    """
    if len(payload) != 18 + 64 * 4:
        raise DecodeError("Expected 274-byte Nexmon payload (18-byte header + 64 complex tones)")
    if payload[:2] != b"\x11\x11":
        raise DecodeError("Nexmon magic bytes are missing")
    if not math.isfinite(float(timestamp)):
        raise DecodeError("Capture timestamp must be finite Unix seconds")
    old_header = payload[:4] == b"\x11\x11\x11\x11"
    rssi = None if old_header else struct.unpack_from("b", payload, 2)[0]
    frame_control = None if old_header else payload[3]
    mac = ":".join("{:02x}".format(b) for b in payload[4:10])
    sequence, core_stream, chanspec, chip = struct.unpack_from("<4H", payload, 10)
    if chip != 101:
        raise DecodeError("Unsupported Nexmon chip ID {}; expected BCM43455c0 ID 101".format(chip))
    if chanspec & 0x3800 != 0x1000:
        raise DecodeError("Only 20 MHz chanspec is supported; got 0x{:04x}".format(chanspec))
    channel = chanspec & 0xFF
    if not 1 <= channel <= 14 or chanspec & 0xC000:
        raise DecodeError("This project expects a 2.4 GHz channel, 1 through 14")
    if core_stream & 0x3F:
        raise DecodeError("Only receive core 0 / spatial stream 0 is supported")
    if expected_mac and mac != normalize_mac(expected_mac):
        raise DecodeError("Packet source {} does not match the configured ESP32".format(mac))
    if expected_channel is not None and channel != int(expected_channel):
        raise DecodeError("Packet channel {} does not match configured channel {}".format(channel, expected_channel))
    iq = np.frombuffer(payload, dtype="<i2", offset=18).reshape(64, 2)
    csi = (iq[:, 0].astype(np.float32) + 1j * iq[:, 1].astype(np.float32)).astype(np.complex64)
    return Packet(float(timestamp), csi, mac, int(sequence), rssi, {
        "header_variant": "legacy" if old_header else "rssi",
        "frame_control": frame_control, "chanspec": int(chanspec),
        "channel": int(channel), "bandwidth_mhz": 20, "chip_id": int(chip),
        "core": 0, "spatial_stream": 0, "csi_order": "unshifted_fft",
        "sequence_field_semantics": "firmware_raw_16bit_not_tx_application_counter",
    })


ACTIVE_SUBCARRIERS = np.r_[np.arange(-26, 0), np.arange(1, 27)].astype(np.int16)


def active_csi(csi: np.ndarray) -> np.ndarray:
    """Select 52 legacy OFDM active tones, INCLUDING the four pilot tones.

    The transmitter is explicitly set to legacy OFDM 6 Mbps at 20 MHz.
    These are NOT 52 non-pilot HT data tones. Guard/DC values are discarded.
    See Nexmon README FAQ's legacy a/g vs HT n/ac carrier ranges.
    """
    values = np.asarray(csi)
    if values.ndim not in (1, 2) or values.shape[-1] != 64:
        raise ValueError("CSI must have exactly 64 complex bins per packet")
    return np.fft.fftshift(values, axes=-1)[..., ACTIVE_SUBCARRIERS + 32]
