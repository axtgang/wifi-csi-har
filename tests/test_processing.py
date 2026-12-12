"""Numerical/format regression tests, not physical HAR validation."""
import json
from pathlib import Path
import struct
import tempfile
import unittest

import numpy as np
from PIL import Image

from csi_studio.decoder import ACTIVE_SUBCARRIERS, DecodeError, active_csi, decode_nexmon
from csi_studio.processing import (ProcessingError, hampel_filter, jet_colormap,
                                   principal_components, process_trial)
from csi_studio.synthetic import generate_trial, synthetic_packet


def datagram(old=False, chip=101, chanspec=0x1006, core_stream=0):
    # Independent known byte fixture: little-endian signed int16 real, imag.
    prefix = b"\x11\x11\x11\x11" if old else b"\x11\x11" + struct.pack("bB", -53, 0xD0)
    header = prefix + bytes.fromhex("aabbccddeeff") + struct.pack("<4H", 0x1230, core_stream, chanspec, chip)
    samples = b"".join(struct.pack("<hh", n - 32, 500 - n * 3) for n in range(64))
    return header + samples


class DecoderTests(unittest.TestCase):
    def test_modern_header_signed_complex_rssi_and_mac(self):
        packet = decode_nexmon(datagram(), 1700000000.125, "AA:BB:CC:DD:EE:FF", 6)
        self.assertEqual(packet.source_mac, "aa:bb:cc:dd:ee:ff")
        self.assertEqual(packet.rssi, -53)
        self.assertEqual(packet.sequence, 0x1230)
        self.assertEqual(packet.csi[0], -32 + 500j)
        self.assertEqual(packet.csi[-1], 31 + 311j)
        self.assertEqual(packet.metadata["frame_control"], 0xD0)

    def test_legacy_preserves_samples_and_marks_rssi_absent(self):
        old = decode_nexmon(datagram(old=True), 1)
        new = decode_nexmon(datagram(), 1)
        self.assertIsNone(old.rssi)
        self.assertEqual(old.metadata["header_variant"], "legacy")
        np.testing.assert_array_equal(old.csi, new.csi)

    def test_rejects_wrong_chip_bandwidth_mac_channel_stream_and_length(self):
        for data, options in [
            (datagram(chip=106), {}), (datagram(chanspec=0x1806), {}),
            (datagram(chanspec=0xD024), {}), (datagram(core_stream=1), {}),
            (datagram(), {"expected_mac": "11:22:33:44:55:66"}),
            (datagram(), {"expected_channel": 11}), (datagram()[:-1], {}),
            (b"\x00\x00" + datagram()[2:], {}),
        ]:
            with self.subTest(options=options, header=data[:18]):
                with self.assertRaises(DecodeError):
                    decode_nexmon(data, 1, **options)

    def test_legacy_active_tones_fft_order_and_pilots(self):
        # Set each raw FFT bin to its signed carrier ID.
        raw_bins = np.r_[np.arange(32), np.arange(-32, 0)] + 0j
        selected = active_csi(raw_bins)
        np.testing.assert_array_equal(selected.real, ACTIVE_SUBCARRIERS)
        self.assertEqual(selected.shape, (52,))
        for pilot in (-21, -7, 7, 21):
            self.assertIn(pilot, selected.real)
        self.assertNotIn(0, selected.real)
        self.assertNotIn(-28, selected.real)


class NumericalTests(unittest.TestCase):
    def test_hampel_removes_isolated_spike_without_changing_baseline(self):
        values = np.ones((100, 3)) * 17
        values[50, 1] = 10000
        cleaned, flags = hampel_filter(values)
        self.assertEqual(int(flags.sum()), 1)
        np.testing.assert_allclose(cleaned, 17)

    def test_pca_recovers_known_rank_two_subspace_and_variance(self):
        times = np.arange(500) / 100
        components = np.c_[np.sin(2 * np.pi * 2 * times), .25 * np.cos(2 * np.pi * 7 * times)]
        loadings = np.array([[1, 2, -1, 0], [0, 1, 1, 3]])
        values = components @ loadings + np.array([8, 2, 6, 3])
        scores, basis, mean, explained = principal_components(values, 3)
        np.testing.assert_allclose(scores @ basis + mean, values, atol=1e-10)
        self.assertAlmostEqual(float(explained[:2].sum()), 1.0, places=12)
        np.testing.assert_allclose(basis @ basis.T, np.eye(3), atol=1e-12)

    def test_resampling_shapes_and_finite_output(self):
        t, csi = generate_trial(duration_s=12)
        keep = np.arange(len(t)) % 10 != 5
        # Small timestamp jitter plus occasional missing packets.
        jittered = t[keep] + .0003 * np.sin(t[keep] * 3)
        result = process_trial(jittered, csi[keep])
        self.assertEqual(result.arrays["filtered_amplitude"].shape[1], 52)
        self.assertEqual(result.arrays["pca_scores"].shape[1], 3)
        self.assertEqual(result.image.shape, (224, 224))
        self.assertEqual(result.image.dtype, np.uint8)
        self.assertAlmostEqual(result.quality["estimated_shortfall_fraction"], .1, delta=.002)
        self.assertTrue(result.quality["ok"])
        for values in result.arrays.values():
            self.assertTrue(np.isfinite(values).all())
        np.testing.assert_allclose(np.diff(result.arrays["time_s"]), .01, atol=1e-12)

    def test_long_capture_outage_is_rejected_not_interpolated(self):
        times, csi = generate_trial()
        keep = (times < 4) | (times > 5)
        with self.assertRaisesRegex(ProcessingError, "Capture gap"):
            process_trial(times[keep], csi[keep])

    def test_severe_shortfall_fails_quality_and_edge_shortfall_is_counted(self):
        times, csi = generate_trial()
        result = process_trial(times[::2], csi[::2])
        self.assertFalse(result.quality["ok"])
        self.assertGreater(result.quality["estimated_shortfall_fraction"], .49)
        clipped = process_trial(times[:800], csi[:800], metadata={"expected_duration_s": 12})
        self.assertFalse(clipped.quality["ok"])
        self.assertAlmostEqual(clipped.quality["estimated_shortfall_fraction"], 1 / 3)

    def test_invalid_duplicates_and_zero_csi_handling(self):
        times, csi = generate_trial()
        extended_t = np.r_[times, times[-1], np.nan]
        extended_csi = np.vstack([csi, csi[-1], csi[-1]])
        result = process_trial(extended_t, extended_csi)
        self.assertEqual(result.quality["invalid_rows"], 1)
        self.assertEqual(result.quality["duplicate_timestamps"], 1)
        with self.assertRaisesRegex(ProcessingError, "zero/invalid"):
            process_trial(times, csi * 0)

    def test_amplitude_gain_does_not_change_fractional_features(self):
        times, csi = generate_trial()
        baseline = process_trial(times, csi)
        scaled = process_trial(times, csi * 5)
        np.testing.assert_allclose(baseline.arrays["filtered_amplitude"], scaled.arrays["filtered_amplitude"], atol=2e-6)
        self.assertLess(np.abs(baseline.image.astype(int) - scaled.image.astype(int)).mean(), .1)

    def test_fixed_db_scale_does_not_amplify_empty_demo_noise(self):
        times, walking = generate_trial("walking")
        _, empty = generate_trial("empty_room")
        a, b = process_trial(times, walking), process_trial(times, empty)
        self.assertGreater(float(a.arrays["spectrogram_power"].sum()), float(b.arrays["spectrogram_power"].sum()) * 100)
        self.assertGreater(float(a.image.mean()), float(b.image.mean()) + 5)

    def test_filter_attenuates_out_of_band_signal(self):
        times = np.arange(4000) / 100
        modulation = .1 * np.sin(2 * np.pi * 5 * times) + .1 * np.sin(2 * np.pi * 40 * times)
        shifted = np.zeros((len(times), 64), dtype=np.complex64)
        shifted[:, ACTIVE_SUBCARRIERS + 32] = (1000 * (1 + modulation))[:, None]
        result = process_trial(times, np.fft.ifftshift(shifted, axes=1))
        filtered = result.arrays["filtered_amplitude"][500:-500, 0]
        frequencies = np.fft.rfftfreq(len(filtered), .01)
        spectrum = np.abs(np.fft.rfft(filtered))
        low = spectrum[np.argmin(abs(frequencies - 5))]
        high = spectrum[np.argmin(abs(frequencies - 40))]
        self.assertGreater(low, high * 20)

    def test_per_packet_gain_normalization_removes_shared_gain_steps(self):
        times, csi = generate_trial("empty_room")
        stepped = csi.copy()
        stepped[len(times) // 2:] *= 1.3  # receiver gain step on every tone at once
        plain = process_trial(times, stepped)
        corrected = process_trial(times, stepped, config={"gain_normalization": "per_packet"})
        self.assertEqual(corrected.quality["gain_normalization"], "per_packet")
        self.assertLess(float(np.abs(corrected.arrays["filtered_amplitude"]).max()),
                        float(np.abs(plain.arrays["filtered_amplitude"]).max()) / 20)
        # Raw amplitude is preserved unchanged for provenance.
        np.testing.assert_allclose(corrected.arrays["raw_amplitude"], plain.arrays["raw_amplitude"])
        with self.assertRaisesRegex(ProcessingError, "gain_normalization"):
            process_trial(times, csi, config={"gain_normalization": "agc"})

    def test_colour_image_uses_jet_and_keeps_empty_room_dark_blue(self):
        times, walking = generate_trial("walking")
        _, empty = generate_trial("empty_room")
        a, b = process_trial(times, walking), process_trial(times, empty)
        for result in (a, b):
            self.assertEqual(result.arrays["image_rgb"].shape, (224, 224, 3))
            self.assertEqual(result.arrays["image_rgb"].dtype, np.uint8)
        np.testing.assert_array_equal(jet_colormap(np.array([0, 255], dtype=np.uint8)),
                                      [[0, 0, 128], [128, 0, 0]])
        # An empty room stays mostly at the dark-blue floor; walking adds warm colours.
        red_a = a.arrays["image_rgb"][..., 0].astype(float).mean()
        red_b = b.arrays["image_rgb"][..., 0].astype(float).mean()
        self.assertGreater(red_a, red_b + 5)
        gray = process_trial(times, walking, config={"image_colormap": "gray"}).arrays["image_rgb"]
        np.testing.assert_array_equal(gray[..., 0], gray[..., 1])

    def test_constant_signal_stays_finite_and_dark(self):
        times, csi = generate_trial()
        csi[:] = csi[0]
        result = process_trial(times, csi)
        self.assertEqual(int(result.image.max()), 0)
        self.assertEqual(float(result.arrays["pca_explained_variance_ratio"].sum()), 0)

    def test_short_trial_and_invalid_filter_config_are_rejected(self):
        times, csi = generate_trial(duration_s=1)
        with self.assertRaisesRegex(ProcessingError, "at least"):
            process_trial(times, csi)
        times, csi = generate_trial()
        with self.assertRaisesRegex(ProcessingError, "cutoffs"):
            process_trial(times, csi, config={"bandpass_hz": [.3, 60]})

    def test_exports_reopen_without_pickle_and_have_correct_size(self):
        times, csi = generate_trial()
        with tempfile.TemporaryDirectory() as temporary:
            result = process_trial(times, csi, Path(temporary), metadata={"synthetic": True, "activity": "walking"})
            with np.load(result.paths["processed"], allow_pickle=False) as saved:
                self.assertEqual(saved["image"].shape, (224, 224))
                self.assertEqual(saved["image_rgb"].shape, (224, 224, 3))
                self.assertTrue(json.loads(str(saved["metadata_json"]))["synthetic"])
            with Image.open(result.paths["spectrogram"]) as image:
                self.assertEqual(image.size, (224, 224))
                self.assertEqual(image.mode, "RGB")
            for path in result.paths.values():
                self.assertGreater(Path(path).stat().st_size, 10)

    def test_streaming_demo_and_batch_agree_and_are_marked_synthetic(self):
        times, csi = generate_trial("falling", seed=4)
        sample = synthetic_packet(1700000004, "falling", times[400], seed=4)
        np.testing.assert_allclose(sample.csi, csi[400])
        self.assertTrue(sample.metadata["synthetic"])


if __name__ == "__main__":
    unittest.main()
