"""Cross-module checks with manufactured network bytes and temporary stores.

These prove software behavior only; none is a real Pi/ESP32 capture test.
"""
import copy
import csv
import http.client
import io
import json
from pathlib import Path
import shutil
import socket
import struct
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import numpy as np
from PIL import Image

from app import make_handler
from csi_studio.capture import Capture, read_pcap, udp_payload
from csi_studio.decoder import Packet, decode_nexmon
from csi_studio.processing import process_trial
from csi_studio.service import Studio, select_window
from csi_studio.settings import load_config
from csi_studio.storage import Store
from csi_studio.synthetic import generate_trial


def nexmon_payload():
    header = b"\x11\x11" + struct.pack("bB", -49, 0xD0)
    header += bytes.fromhex("aabbccddeeff") + struct.pack("<4H", 16, 0, 0x1006, 101)
    return header + b"".join(struct.pack("<hh", 100 + i, -200 + i) for i in range(64))


def network_frame(linktype=1, vlan=False, destination=5500, fragment=0):
    payload = nexmon_payload()
    udp = struct.pack("!4H", 5500, destination, 8 + len(payload), 0) + payload
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, fragment, 64, 17, 0,
                     socket.inet_aton("10.10.10.10"), socket.inet_aton("255.255.255.255")) + udp
    if linktype == 101:
        return ip
    if linktype == 113:
        return b"\x00" * 14 + b"\x08\x00" + ip
    if linktype == 276:
        return b"\x08\x00" + b"\x00" * 18 + ip
    if vlan:
        return b"\x00" * 12 + b"\x81\x00" + b"\x00\x06\x08\x00" + ip
    return b"\x00" * 12 + b"\x08\x00" + ip


def pcap_bytes(frame, endian="<", nanosecond=False, linktype=1):
    magic = 0xA1B23C4D if nanosecond else 0xA1B2C3D4
    header = struct.pack(endian + "IHHIIII", magic, 2, 4, 0, 0, 65535, linktype)
    fraction = 123456789 if nanosecond else 123456
    record = struct.pack(endian + "4I", 1700000000, fraction, len(frame), len(frame))
    return header + record + frame


class PcapTests(unittest.TestCase):
    def test_endianness_and_microsecond_nanosecond_timestamps(self):
        for endian in ("<", ">"):
            for nano in (False, True):
                with self.subTest(endian=endian, nanosecond=nano):
                    entries = list(read_pcap(io.BytesIO(pcap_bytes(network_frame(), endian, nano))))
                    self.assertEqual(len(entries), 1)
                    self.assertAlmostEqual(entries[0][0], 1700000000 + (0.123456789 if nano else .123456), places=6)
                    self.assertEqual(entries[0][1], nexmon_payload())
                    packet = decode_nexmon(entries[0][1], entries[0][0])
                    self.assertEqual(packet.csi[0], 100 - 200j)

    def test_ethernet_vlan_raw_ipv4_and_linux_cooked(self):
        for linktype, vlan in ((1, False), (1, True), (101, False), (113, False), (276, False)):
            with self.subTest(linktype=linktype, vlan=vlan):
                frame = network_frame(linktype, vlan)
                self.assertEqual(udp_payload(frame, linktype), nexmon_payload())
                entries = list(read_pcap(io.BytesIO(pcap_bytes(frame, linktype=linktype))))
                self.assertEqual(entries[0][1], nexmon_payload())

    def test_truncated_files_and_pcapng_are_rejected(self):
        full = pcap_bytes(network_frame())
        for cut in (0, 12, 25, 33, len(full) - 1):
            with self.subTest(cut=cut):
                with self.assertRaises(ValueError):
                    list(read_pcap(io.BytesIO(full[:cut])))
        with self.assertRaisesRegex(ValueError, "PCAPNG"):
            list(read_pcap(io.BytesIO(b"\x0a\x0d\x0d\x0a" + b"\x00" * 20)))

    def test_wrong_port_fragments_and_truncated_ip_are_not_decoded(self):
        self.assertIsNone(udp_payload(network_frame(destination=5501)))
        self.assertIsNone(udp_payload(network_frame(fragment=0x2000)))
        self.assertIsNone(udp_payload(network_frame(fragment=1)))
        self.assertIsNone(udp_payload(network_frame()[:-1]))
        # Don't-fragment does not mean an actual fragment.
        self.assertEqual(udp_payload(network_frame(fragment=0x4000)), nexmon_payload())

    def test_live_placeholder_mac_is_rejected_before_starting_capture(self):
        cfg = load_config()
        cfg["hardware"]["tx_mac"] = "SET_FROM_ESP32_SERIAL_MONITOR"
        with self.assertRaisesRegex(ValueError, "MAC"):
            Capture(cfg, "live")
        # Demo does not need the board's address.
        self.assertIsInstance(Capture(cfg, "demo"), Capture)


class StorageIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.times, cls.csi = generate_trial("walking", duration_s=4)
        cls.prepared = process_trial(cls.times, cls.csi, metadata={"synthetic": True})

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.cfg = load_config()
        self.cfg["storage"]["data_dir"] = self.temporary.name
        self.store = Store(self.temporary.name, "demo")

    def tearDown(self):
        self.temporary.cleanup()

    def make_trial(self, subject="P01", activity="walking", length=None):
        data = self.store.new({"subject": subject, "environment": "room_A", "activity": activity,
                               "note": "Temporary synthetic integration test"}, self.cfg)
        folder = self.store.path(data["id"])
        samples = [(Packet(1700000000 + float(t), values, "02:00:00:00:00:01", i,
                           metadata={"synthetic": True}), None)
                   for i, (t, values) in enumerate(zip(self.times, self.csi))]
        self.store.save_raw(data["id"], samples)
        scores = self.prepared.arrays["pca_scores"]
        if length is not None:
            scores = scores[:length]
        np.savez_compressed(folder / "processed.npz", pca_scores=scores, image=self.prepared.image,
                            image_rgb=self.prepared.arrays["image_rgb"])
        Image.fromarray(self.prepared.arrays["image_rgb"]).save(folder / "spectrogram.png")
        data["status"] = "review"
        data["quality"] = copy.deepcopy(self.prepared.quality)
        self.store.save(data)
        return data

    def test_keep_relabel_discard_manifest_and_stale_export_invalidation(self):
        data = self.make_trial()
        trial_id = data["id"]
        kept = self.store.review(trial_id, "keep")
        old_image = self.store.root / "images" / "walking" / (trial_id + ".png")
        self.assertTrue(old_image.exists())
        self.assertEqual(kept["status"], "kept")
        exported = self.store.export()
        self.assertTrue(Path(exported["path"]).exists())
        renamed = self.store.review(trial_id, "relabel", "sitting_down", "Corrected operator label")
        new_image = self.store.root / "images" / "sitting_down" / (trial_id + ".png")
        self.assertFalse(old_image.exists())
        self.assertTrue(new_image.exists())
        self.assertFalse(Path(exported["path"]).exists())
        self.assertEqual(renamed["status"], "kept")
        self.store.review(trial_id, "discard")
        self.assertFalse(new_image.exists())
        self.assertTrue((self.store.path(trial_id) / "raw.npz").exists())
        with (self.store.root / "manifest.csv").open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[0]["activity"], "sitting_down")
        self.assertEqual(rows[0]["status"], "discarded")
        self.assertEqual(rows[0]["mode"], "demo")
        with self.assertRaisesRegex(ValueError, "Keep at least"):
            self.store.export()

    def test_export_shapes_lengths_labels_subjects_and_provenance(self):
        first = self.make_trial("P01", "walking")
        second = self.make_trial("P02", "empty", length=300)
        for trial in (first, second):
            self.store.review(trial["id"], "keep")
        result = self.store.export()
        with np.load(result["path"], allow_pickle=False) as data:
            self.assertEqual(data["signals"].shape, (2, 400, 3))
            self.assertEqual(data["images"].shape, (2, 224, 224))
            self.assertEqual(data["images_rgb"].shape, (2, 224, 224, 3))
            self.assertEqual(data["images_rgb"].dtype, np.uint8)
            self.assertEqual(set(data["lengths"].tolist()), {300, 400})
            self.assertEqual(set(data["labels"].tolist()), {"walking", "empty"})
            self.assertEqual(set(data["subjects"].tolist()), {"P01", "P02"})
            self.assertEqual(str(data["provenance"]), "demo")
            for index, length in enumerate(data["lengths"]):
                self.assertTrue((data["signals"][index, length:] == 0).all())
            self.assertTrue(all(data[name].dtype.kind != "O" for name in data.files))
        with np.load(self.store.path(first["id"]) / "raw.npz", allow_pickle=False) as raw:
            self.assertTrue(np.iscomplexobj(raw["csi"]))
            self.assertEqual(str(raw["provenance"]), "demo")
            np.testing.assert_array_equal(raw["csi"], self.csi)
        self.assertEqual(Store(self.temporary.name, "real").all(), [])
        self.assertEqual(Store(self.temporary.name, "replay").all(), [])

    def test_failed_quality_cannot_be_kept(self):
        data = self.make_trial()
        data["quality"]["ok"] = False
        data["quality"]["estimated_shortfall_fraction"] = .5
        self.store.save(data)
        # The refusal names the failing gate in numbers, not just "failed quality checks".
        with self.assertRaisesRegex(ValueError, r"only 50% of the expected packets arrived"):
            self.store.review(data["id"], "keep")

    def test_capture_window_keeps_only_packets_stamped_between_cues(self):
        samples = [(Packet(t, self.csi[0], "02:00:00:00:00:01", i), None)
                   for i, t in enumerate([99.2, 99.9, 100.0, 104.5, 109.0, 109.4, 110.1])]
        kept, before, after = select_window(samples, 100.0, 109.0)
        self.assertEqual([p.timestamp for p, _ in kept], [100.0, 104.5, 109.0])
        self.assertEqual((before, after), (2, 2))

    def test_missing_processed_and_unsafe_trial_paths_are_rejected(self):
        data = self.make_trial()
        (self.store.path(data["id"]) / "processed.npz").unlink()
        with self.assertRaises(ValueError):
            self.store.review(data["id"], "keep")
        for identifier in ("../config.yaml", "foo", "C:\\", "../../etc/passwd"):
            with self.assertRaises(ValueError):
                self.store.path(identifier)


class HttpIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        cfg = load_config()
        cfg["storage"]["data_dir"] = self.temporary.name
        self.studio = Studio(cfg, "demo")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.studio))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.studio.close()
        self.temporary.cleanup()

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        result = response.status, response.read(), dict(response.getheaders())
        connection.close()
        return result

    def test_status_assets_and_missing_export_paths(self):
        status, content, headers = self.request("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(content)["source"], "demo")
        self.assertEqual(headers["Content-Type"], "application/json")
        for path in ("/", "/style.css", "/studio.js"):
            status, content, _ = self.request("GET", path)
            self.assertEqual(status, 200)
            self.assertGreater(len(content), 20)
        self.assertEqual(self.request("GET", "/download/dataset.npz")[0], 404)
        self.assertEqual(self.request("GET", "/trial/../metadata.json")[0], 400)
        self.assertEqual(self.request("GET", "/config.yaml")[0], 404)

    def test_http_validated_errors_and_cross_origin_rejection(self):
        headers = {"Content-Type": "application/json"}
        self.assertEqual(self.request("POST", "/api/record", "{}", headers)[0], 400)
        self.assertEqual(self.request("POST", "/api/export", "{}", headers)[0], 400)
        headers["Origin"] = "https://unrelated.example"
        self.assertEqual(self.request("POST", "/api/cancel", "{}", headers)[0], 403)
        self.assertEqual(self.request("POST", "/api/cancel", "{}", {"Content-Type": "text/plain"})[0], 415)


class ServiceIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        cfg = load_config()
        cfg["storage"]["data_dir"] = self.temporary.name
        self.studio = Studio(cfg, "demo")
        self.times, self.csi = generate_trial("walking", duration_s=9)
        self.studio.capture._accept(Packet(time.time(), self.csi[0], "02:00:00:00:00:01", 0, -49))

    def tearDown(self):
        self.studio.close()
        self.temporary.cleanup()

    def prepare_record(self):
        with patch("csi_studio.service.threading.Thread"):
            trial_id = self.studio.record({"subject": "P01", "environment": "lab", "activity": "walking"})
        self.assertEqual(self.studio.current["expected_duration_s"], 9)
        self.assertTrue(self.studio.current["synthetic"])
        return trial_id

    def test_guided_trial_numeric_processing_review_and_export(self):
        trial_id = self.prepare_record()
        offset = [0]
        def provide_packets(title, duration):
            if title == "Get ready":
                return
            count = int(round(duration * 100))
            for index in range(offset[0], offset[0] + count):
                self.studio.capture._accept(Packet(1700000000 + float(self.times[index]), self.csi[index],
                                                   "02:00:00:00:00:01", index, -49,
                                                   {"synthetic": True}))
            offset[0] += count
        self.studio._wait_phase = provide_packets
        self.studio._trial()
        self.assertEqual(self.studio.state, "review", self.studio.error)
        self.assertTrue(self.studio.current["quality"]["ok"])
        self.assertEqual(self.studio.current["packets"], 900)
        self.assertIsNone(self.studio.capture.sink)
        folder = self.studio.store.path(trial_id)
        with np.load(folder / "processed.npz", allow_pickle=False) as data:
            self.assertEqual(data["pca_scores"].shape, (900, 3))
            self.assertEqual(data["filtered_amplitude"].shape, (900, 52))
            self.assertTrue(json.loads(str(data["metadata_json"]))["synthetic"])
        self.studio.review("keep")
        self.assertEqual(self.studio.status()["counts"], {"walking": 1})
        self.assertEqual(self.studio.store.export()["trials"], 1)

    def test_cancelled_trial_preserves_partial_complex_raw_data(self):
        trial_id = self.prepare_record()
        def stop_during_activity(title, duration):
            if title.startswith("Perform"):
                raise ValueError("Recording cancelled by test")
            if title.startswith("Stand"):
                for index in range(200):
                    self.studio.capture._accept(Packet(1700000000 + float(self.times[index]), self.csi[index],
                                                       "02:00:00:00:00:01", index))
        self.studio._wait_phase = stop_during_activity
        self.studio._trial()
        self.assertEqual(self.studio.state, "failed")
        self.assertIsNone(self.studio.capture.sink)
        with np.load(self.studio.store.path(trial_id) / "raw.npz", allow_pickle=False) as raw:
            self.assertEqual(raw["csi"].shape, (200, 64))
            self.assertTrue(np.iscomplexobj(raw["csi"]))
        self.assertFalse((self.studio.store.path(trial_id) / "processed.npz").exists())

    def test_synthetic_replay_retains_origin_and_rssi_status(self):
        replay_file = Path(self.temporary.name) / "synthetic.npz"
        original_timestamps = np.array([1700000000, 1700000000.05])
        np.savez_compressed(replay_file, timestamps=original_timestamps, csi=self.csi[:2],
                            provenance=np.array("demo"), source_mac=["aa:bb:cc:dd:ee:ff"] * 2,
                            sequence=[123, 125], rssi=[-45, -46])
        replay = Capture(self.studio.cfg, "replay", str(replay_file))
        replay.start()
        try:
            deadline = time.monotonic() + 3
            while not replay.replay_ready and time.monotonic() < deadline:
                time.sleep(.005)
            self.assertTrue(replay.replay_ready, replay.last_error)
            self.assertTrue(replay.synthetic_input)
            self.assertEqual(replay.status()["total"], 0)
            samples = []
            replay.sink = samples
            replay.trigger_replay()
            with self.assertRaises(ValueError):
                replay.trigger_replay()
            while not replay.replay_ready and time.monotonic() < deadline:
                time.sleep(.005)
            self.assertTrue(replay.replay_ready)
            self.assertEqual(replay.status()["total"], 2)
            np.testing.assert_array_equal([p.timestamp for p, _ in samples], original_timestamps)
            self.assertEqual([p.sequence for p, _ in samples], [123, 125])
            self.assertEqual([p.rssi for p, _ in samples], [-45, -46])
            self.assertEqual(samples[0][0].source_mac, "aa:bb:cc:dd:ee:ff")
            self.assertIsNone(replay.status()["rssi_dbm"])
            self.assertEqual(replay.replay_origin["original_provenance"], "demo")
            self.assertEqual(len(replay.replay_origin["source_sha256"]), 64)
            # A saved replay must remain synthetic when loaded for a second replay.
            store = Store(self.temporary.name, "replay")
            trial = store.new({"subject": "P01", "environment": "lab", "activity": "walking"}, self.studio.cfg)
            trial["synthetic"] = True
            trial["replay_origin"] = replay.replay_origin
            store.save(trial)
            store.save_raw(trial["id"], samples)
            again = Capture(self.studio.cfg, "replay", str(store.path(trial["id"]) / "raw.npz"))
            again._load_replay()
            self.assertTrue(again.synthetic_input)
            self.assertEqual(again.replay_origin["original_provenance"], "demo")
        finally:
            replay.close()

    def test_replay_bounds_and_nonmonotonic_timestamps_rejected(self):
        for timestamps in ([1, 0], [0, 0], [0, 601], [0, np.nan]):
            with self.subTest(timestamps=timestamps):
                replay_file = Path(self.temporary.name) / "bad.npz"
                np.savez_compressed(replay_file, timestamps=timestamps, csi=self.csi[:2])
                capture = Capture(self.studio.cfg, "replay", str(replay_file))
                with self.assertRaises(ValueError):
                    capture._load_replay()
        replay_file = Path(self.temporary.name) / "large.npz"
        np.savez_compressed(replay_file, timestamps=np.arange(30001), csi=self.csi[:2])
        with self.assertRaisesRegex(ValueError, "30,000"):
            Capture(self.studio.cfg, "replay", str(replay_file))._load_replay()

    def test_preview_excludes_guard_bins_and_live_rssi_is_visible(self):
        capture = Capture(self.studio.cfg, "replay")
        values = self.csi[0].copy()
        # Raw FFT bin 32 is an unused legacy guard bin, not an active tone.
        values[32] = 1e9 + 1e9j
        capture._accept(Packet(1, values, "aa:bb:cc:dd:ee:ff", 1, -49))
        self.assertLess(capture.status()["signal"][0], 2000)
        self.assertEqual(capture.status()["rssi_dbm"], -49)


if __name__ == "__main__":
    unittest.main()
