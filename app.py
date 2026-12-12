"""Local recording studio. Run with --source demo first; no classifier included."""
import argparse
import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from csi_studio.settings import ROOT, load_config
from csi_studio.storage import json_default
from csi_studio.service import Studio

def make_handler(studio):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            if args and str(args[0]).startswith("POST"):
                super().log_message(fmt, *args)

        def send_bytes(self, data, content_type, code=200, download=None):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
            if download:
                self.send_header("Content-Disposition", 'attachment; filename="' + download + '"')
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def json(self, value, code=200):
            self.send_bytes(json.dumps(value, default=json_default, allow_nan=False).encode(), "application/json", code)

        def do_GET(self):
            path = urlparse(self.path).path
            try:
                if path == "/api/status":
                    return self.json(studio.status())
                assets = {"/": "index.html", "/style.css": "style.css", "/studio.js": "studio.js"}
                if path in assets:
                    file = ROOT / "web" / assets[path]
                    return self.send_bytes(file.read_bytes(), mimetypes.guess_type(str(file))[0] or "text/plain")
                if path == "/download/dataset.npz":
                    file = studio.store.root / "exports" / "dataset.npz"
                    return self.send_bytes(file.read_bytes(), "application/octet-stream", download="dataset_" + studio.store.mode + ".npz")
                parts = path.split("/")
                if len(parts) == 4 and parts[1] == "trial":
                    allowed = {"spectrogram.png", "signals.png", "spectrogram_plot.png", "quality.json", "metadata.json", "raw.npz", "processed.npz", "packets.csv"}
                    if parts[3] not in allowed:
                        raise ValueError("Unknown trial artifact.")
                    file = studio.store.path(parts[2]) / parts[3]
                    return self.send_bytes(file.read_bytes(), mimetypes.guess_type(str(file))[0] or "application/octet-stream")
                return self.json({"error": "Not found"}, 404)
            except FileNotFoundError:
                return self.json({"error": "Artifact not available yet."}, 404)
            except ValueError as exc:
                return self.json({"error": str(exc)}, 400)

        def do_POST(self):
            try:
                # Same-origin JSON only: prevents unrelated websites from starting recordings.
                origin = self.headers.get("Origin")
                if origin and urlparse(origin).netloc != self.headers.get("Host"):
                    return self.json({"error": "Origin mismatch"}, 403)
                if self.headers.get_content_type() != "application/json":
                    return self.json({"error": "Send application/json"}, 415)
                length = int(self.headers.get("Content-Length", "0"))
                if length < 0 or length > 16384:
                    return self.json({"error": "Request too large"}, 413)
                body = json.loads(self.rfile.read(length) or b"{}")
                path = urlparse(self.path).path
                if path == "/api/record":
                    return self.json({"id": studio.record(body)})
                if path == "/api/cancel":
                    studio.cancel_event.set()
                    return self.json({"ok": True})
                if path == "/api/review":
                    return self.json(studio.review(body.get("decision"), body.get("activity"), body.get("note"), body.get("id")))
                if path == "/api/export":
                    with studio.lock:
                        if studio.state in ("countdown", "recording", "processing"):
                            raise ValueError("Wait until the active trial finishes before exporting.")
                        return self.json(studio.store.export())
                return self.json({"error": "Not found"}, 404)
            except (ValueError, TypeError, KeyError, FileNotFoundError) as exc:
                return self.json({"error": str(exc)}, 400)
            except Exception as exc:
                return self.json({"error": "Operation failed: " + str(exc)}, 500)
    return Handler

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=["demo", "live", "replay"], default="demo")
    parser.add_argument("--config", default=str(ROOT / "config.yaml"))
    parser.add_argument("--replay", help="Saved raw.npz or classic capture.pcap (playback once)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    cfg = load_config(args.config)
    studio = Studio(cfg, args.source, args.replay)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(studio))
    studio.start()
    print("CSI Recording Studio: http://%s:%s" % (args.host, args.port), flush=True)
    print("Source: %s | Storage: %s" % (args.source.upper(), studio.store.root), flush=True)
    if args.source == "demo":
        print("DEMO: generated signals, not ESP32 measurements or model predictions.", flush=True)
    if args.host == "0.0.0.0":
        print("LAN access enabled. Use only on your trusted project network; no authentication/TLS.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        studio.close()
        server.server_close()

if __name__ == "__main__":
    main()
