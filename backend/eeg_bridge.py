"""Local bridge between the BrainBit 2 headband (neurosdk) and the browser UI.

Run from the project root:

    python3 backend/eeg_bridge.py

The UI in frontend/ looks for this bridge on http://127.0.0.1:8765. When it is
running, the dashboard shows real headband status, electrode quality and EEG
samples. When it is not running, the UI keeps using simulated data.

Endpoints:
    GET  /status      current device state as JSON
    GET  /events      Server-Sent Events: status, quality, samples, log, problem
    POST /connect     scan for the headband and start live streaming
    POST /disconnect  stop streaming and disconnect
    POST /start       start saving a recording CSV in backend/recordings/
    POST /stop        stop saving and close the CSV

Scanning, connecting and CSV format follow Continuous-Testing.py on the
data-collection branch.
"""
import csv
import json
import os
import queue
import re
import threading
import time
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = 8765
RECORDINGS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recordings")

TO_MICROVOLTS = 1e6          # the SDK reports volts; the UI works in microvolts
DEFAULT_SAMPLE_RATE = 250    # Hz, used until the sensor reports its own rate
SCAN_ATTEMPTS = 3
SCAN_SECONDS = 10
DATA_TIMEOUT_SEC = 10        # how long to wait for the first samples after connecting
QUALITY_WINDOW_SEC = 1.0     # recent signal used to score electrode contact
QUALITY_INTERVAL_SEC = 1.0
FLUSH_INTERVAL_SEC = 0.05    # how often sample batches are pushed to the UI
HEARTBEAT_SEC = 15
FLAT_UV = 0.5                # below this RMS a channel has no contact
NOISY_UV = 50                # above this RMS, or a peak-to-peak above ARTIFACT_UV, is noisy
ARTIFACT_UV = 150
QUALITY_SCORE = {"good": 90, "noisy": 45, "flat": 0}


class BridgeError(Exception):
    """A request the current device state cannot satisfy."""


def freq_to_hz(freq):
    # sampling_frequency comes back as an enum such as FrequencyHz250
    match = re.search(r"(\d+)", str(freq))
    return int(match.group(1)) if match else DEFAULT_SAMPLE_RATE


class Bridge:
    def __init__(self):
        self.lock = threading.Lock()
        self.status = "disconnected"          # disconnected | connecting | connected
        self.error = None
        self.sensor = None
        self.sensor_command = None
        self.sample_rate = DEFAULT_SAMPLE_RATE
        self.channels = []
        self.quality = []
        self.sample_count = 0
        self.pending = []                     # µV rows not yet pushed to the UI
        self.window = deque()                 # recent µV rows for quality scoring
        self.csv_file = None
        self.csv_writer = None
        self.recording_path = None
        self.rows_recorded = 0
        self.record_start_count = 0           # sample index when the current recording began
        self.clients = set()

    # ---- State and event fan-out -------------------------------------------

    def snapshot(self):
        with self.lock:
            return {
                "status": self.status,
                "error": self.error,
                "channels": list(self.channels),
                "sampleRate": self.sample_rate,
                "quality": list(self.quality),
                "recording": self.recording_path,
            }

    def broadcast(self, event, data):
        with self.lock:
            for client in self.clients:
                client.put((event, data))

    def broadcast_status(self):
        self.broadcast("status", self.snapshot())

    def log(self, message):
        print(message, flush=True)
        self.broadcast("log", {"message": message})

    def problem(self, message):
        print(f"ERROR: {message}", flush=True)
        self.broadcast("problem", {"message": message})

    def subscribe(self):
        client = queue.Queue()
        with self.lock:
            self.clients.add(client)
        client.put(("status", self.snapshot()))
        return client

    def unsubscribe(self, client):
        with self.lock:
            self.clients.discard(client)

    # ---- Headband control ---------------------------------------------------

    def connect(self):
        with self.lock:
            if self.status != "disconnected":
                raise BridgeError("The headband is already connecting or connected.")
            self.status = "connecting"
            self.error = None
            self.sample_count = 0
            self.pending = []
            self.window.clear()
        self.broadcast_status()
        threading.Thread(target=self._connect_worker, daemon=True).start()
        return {"ok": True}

    def _connect_worker(self):
        try:
            from neurosdk.scanner import Scanner
            from neurosdk.cmn_types import SensorFamily, SensorCommand

            scanner = Scanner([SensorFamily.LEBrainBit2])
            found = []
            for attempt in range(SCAN_ATTEMPTS):
                self.log(f"Scanning for headband (attempt {attempt + 1}/{SCAN_ATTEMPTS})...")
                scanner.start()
                time.sleep(SCAN_SECONDS)
                scanner.stop()
                found = scanner.sensors()
                if found:
                    break
            if not found:
                raise RuntimeError(f"Headband not found after {SCAN_ATTEMPTS} scans")

            sensor = scanner.create_sensor(found[0])
            self.log(f"Connected: {sensor.name} {sensor.state}")
            self.log(f"Sampling frequency: {sensor.sampling_frequency}")
            with self.lock:
                self.sensor = sensor
                self.sensor_command = SensorCommand
                self.sample_rate = freq_to_hz(sensor.sampling_frequency)
            sensor.signalDataReceived = self._on_signal
            # Streaming runs for the whole connection so electrode quality is live.
            # Recording to CSV is a separate step (POST /start).
            sensor.exec_command(SensorCommand.StartSignal)

            deadline = time.time() + DATA_TIMEOUT_SEC
            while time.time() < deadline:
                with self.lock:
                    if self.status == "connected" or self.sensor is not sensor:
                        return
                time.sleep(0.1)
            raise RuntimeError("No data from the headband. Check that it is on, charged and worn.")
        except Exception as err:  # the scan can fail for many SDK-specific reasons
            self._fail_connection(f"Connection failed: {err}")

    def _fail_connection(self, message):
        with self.lock:
            sensor = self.sensor
            self.sensor = None
            self.status = "disconnected"
            self.error = message
            self.quality = []
        if sensor is not None:
            self._close_sensor(sensor)
        self.stop_recording()
        self.problem(message)
        self.broadcast_status()

    def _close_sensor(self, sensor):
        try:
            sensor.exec_command(self.sensor_command.StopSignal)
        except Exception:
            pass
        try:
            sensor.disconnect()
        except Exception:
            pass

    def _on_signal(self, sensor, data):
        with self.lock:
            if sensor is not self.sensor:
                return
            became_connected = False
            for s in data:
                uv = [float(v) * TO_MICROVOLTS for v in s.Samples]
                if not self.channels:
                    self.channels = self._channel_names(sensor, len(uv))
                if self.status == "connecting":
                    self.status = "connected"
                    self.quality = [0] * len(uv)
                    became_connected = True
                t = round((self.sample_count - self.record_start_count) / self.sample_rate, 4)
                self.sample_count += 1
                self.pending.append(uv)
                self.window.append(uv)
                max_rows = int(self.sample_rate * QUALITY_WINDOW_SEC)
                while len(self.window) > max_rows:
                    self.window.popleft()
                if self.csv_writer is not None:
                    self.csv_writer.writerow([t, s.PackNum, s.Marker] + uv)
                    self.rows_recorded += 1
            if self.csv_file is not None:
                self.csv_file.flush()
        if became_connected:
            self.log("Headband streaming. Electrode contact is being monitored.")
            self.broadcast_status()

    @staticmethod
    def _channel_names(sensor, count):
        try:
            names = [c.Name for c in sensor.supported_channels]
            if len(names) == count:
                return names
        except Exception:
            pass
        return [f"ch{i + 1}" for i in range(count)]

    def disconnect(self):
        with self.lock:
            if self.status != "connected":
                raise BridgeError("The headband is not connected.")
            sensor = self.sensor
            self.sensor = None
            self.status = "disconnected"
            self.quality = []
            self.window.clear()
        self.stop_recording()
        if sensor is not None:
            self._close_sensor(sensor)
        self.log("Headband disconnected.")
        self.broadcast_status()
        return {"ok": True}

    # ---- Recording ----------------------------------------------------------

    def start_recording(self):
        with self.lock:
            if self.status != "connected":
                raise BridgeError("Connect the headband before starting a recording.")
            if self.csv_writer is not None:
                return {"ok": True, "path": self.recording_path}
            os.makedirs(RECORDINGS_DIR, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            path = os.path.join(RECORDINGS_DIR, f"eeg_{stamp}.csv")
            self.csv_file = open(path, "w", newline="")
            self.csv_writer = csv.writer(self.csv_file)
            self.csv_writer.writerow(["time_s", "pack", "marker"] + self.channels)
            self.recording_path = path
            self.rows_recorded = 0
            self.record_start_count = self.sample_count
        self.log(f"Recording to {path}")
        self.broadcast_status()
        return {"ok": True, "path": path}

    def stop_recording(self):
        with self.lock:
            if self.csv_file is None:
                return {"ok": True, "path": None, "rows": 0}
            self.csv_file.close()
            path, rows = self.recording_path, self.rows_recorded
            self.csv_file = None
            self.csv_writer = None
            self.recording_path = None
        self.log(f"Saved {rows:,} samples to {path}")
        self.broadcast_status()
        return {"ok": True, "path": path, "rows": rows}

    # ---- Background work ----------------------------------------------------

    def flush_loop(self):
        last_quality = 0.0
        while True:
            time.sleep(FLUSH_INTERVAL_SEC)
            quality = None
            with self.lock:
                batch = self.pending
                self.pending = []
                now = time.time()
                if (
                    self.status == "connected"
                    and now - last_quality >= QUALITY_INTERVAL_SEC
                    and len(self.window) >= self.sample_rate // 2
                ):
                    last_quality = now
                    quality = self._score_quality()
                    self.quality = quality
            if batch:
                self.broadcast("samples", batch)
            if quality is not None:
                self.broadcast("quality", {"quality": quality})

    def _score_quality(self):
        """Per-channel contact score (0-100) from the recent window.

        Each channel is demeaned, then judged by RMS and peak-to-peak size.
        The score is coarse on purpose: good, noisy or flat.
        """
        rows = list(self.window)
        scores = []
        for c in range(len(rows[0])):
            values = [r[c] for r in rows]
            mean = sum(values) / len(values)
            centred = [v - mean for v in values]
            rms = (sum(v * v for v in centred) / len(centred)) ** 0.5
            ptp = max(centred) - min(centred)
            if rms < FLAT_UV:
                label = "flat"
            elif ptp > ARTIFACT_UV or rms > NOISY_UV:
                label = "noisy"
            else:
                label = "good"
            scores.append(QUALITY_SCORE[label])
        return scores

    def shutdown(self):
        with self.lock:
            connected = self.status == "connected"
        if connected:
            self.disconnect()
        else:
            self.stop_recording()


BRIDGE = Bridge()


class Handler(BaseHTTPRequestHandler):
    server_version = "EEGBridge/1.0"

    def log_message(self, format, *args):
        pass  # the terminal shows bridge status messages instead of every request

    def _cors(self):
        # Bound to 127.0.0.1 only. The UI may be opened from disk (origin "null").
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _json(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        if self.path == "/status":
            self._json(200, BRIDGE.snapshot())
        elif self.path == "/events":
            self._events()
        else:
            self._json(404, {"ok": False, "error": "Not found"})

    def do_POST(self):
        actions = {
            "/connect": BRIDGE.connect,
            "/disconnect": BRIDGE.disconnect,
            "/start": BRIDGE.start_recording,
            "/stop": BRIDGE.stop_recording,
        }
        action = actions.get(self.path)
        if action is None:
            self._json(404, {"ok": False, "error": "Not found"})
            return
        try:
            self._json(200, action())
        except BridgeError as err:
            self._json(409, {"ok": False, "error": str(err)})

    def _events(self):
        client = BRIDGE.subscribe()
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            while True:
                try:
                    event, data = client.get(timeout=HEARTBEAT_SEC)
                except queue.Empty:
                    event, data = "ping", {}
                message = f"event: {event}\ndata: {json.dumps(data)}\n\n"
                self.wfile.write(message.encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            BRIDGE.unsubscribe(client)


def main():
    try:
        import neurosdk  # noqa: F401  checked here so the error appears before the server starts
    except ImportError:
        raise SystemExit("neurosdk is not installed. Install the BrainBit SDK (pip install neurosdk) and try again.")

    threading.Thread(target=BRIDGE.flush_loop, daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"EEG bridge listening on http://{HOST}:{PORT}. Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping...", flush=True)
    finally:
        server.server_close()
        BRIDGE.shutdown()


if __name__ == "__main__":
    main()
