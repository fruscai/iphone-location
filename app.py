import argparse
import collections
import json
import math
import os
from pathlib import Path
import secrets
import shlex
import shutil
import signal
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


ROOT = Path(__file__).resolve().parent
DATA = ROOT / ".state"
TOKEN = secrets.token_urlsafe(32)
PRESETS = [
    {"name": "Abu Ghraib Prison", "detail": "Baghdad, Iraq", "latitude": 33.2925, "longitude": 44.0650},
    {"name": "San Quentin", "detail": "California, USA", "latitude": 37.9383, "longitude": -122.4894},
    {"name": "Eiffel Tower", "detail": "Paris, France", "latitude": 48.85837, "longitude": 2.29448},
    {"name": "The White House", "detail": "Washington, DC, USA", "latitude": 38.89768, "longitude": -77.03653},
]


def validate_location(value):
    if not isinstance(value, dict):
        raise ValueError("Choose a location first.")
    lat, lon = float(value["latitude"]), float(value["longitude"])
    if not math.isfinite(lat) or not math.isfinite(lon) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("Latitude must be −90 to 90; longitude must be −180 to 180.")
    return {"latitude": lat, "longitude": lon, "name": str(value.get("name", "Custom location")).strip()[:120] or "Custom location"}


def find_tools():
    command = os.environ.get("IPHONE_LOCATION_CLI") or shutil.which("pymobiledevice3")
    if not command:
        candidate = Path.home() / ".local/bin/pymobiledevice3"
        if candidate.is_file():
            command = str(candidate)
    if not command:
        raise RuntimeError("pymobiledevice3 is missing. See PROTOCOL.md for setup.")
    command = str(Path(command).resolve())
    lines = Path(command).read_text().splitlines()
    interpreter = None
    if lines[0].startswith("#!"):
        first = shlex.split(lines[0][2:])
        if first and "python" in Path(first[0]).name:
            interpreter = first[0]
    if not interpreter:
        for line in lines[:5]:
            if "'''exec'" in line:
                interpreter = shlex.split(line)[1]
                break
    interpreter = os.environ.get("IPHONE_LOCATION_PYTHON", interpreter or sys.executable)
    return command, interpreter


class Controller:
    def __init__(self):
        self.lock = threading.RLock()
        self.operation = threading.Lock()
        self.process = None
        self.device = None
        self.requested = None
        self.applied = None
        self.phase = "idle"
        self.message = "Connect and unlock your iPhone, then refresh devices."
        self.last_ack = None
        self.events = collections.deque(maxlen=35)
        self.ready = threading.Event()
        self.search_lock = threading.Lock()
        self.last_search = 0
        self.cli, self.python = find_tools()

    def update(self, phase, message):
        with self.lock:
            self.phase, self.message = phase, message

    def snapshot(self):
        with self.lock:
            if self.process and self.process.poll() is None and self.phase == "active" and self.last_ack and time.time() - self.last_ack > 50:
                self.phase, self.message = "reconnecting", "Waiting for the next iPhone acknowledgement."
            return {"phase": self.phase, "message": self.message, "device": self.device,
                    "requested": self.requested, "applied": self.applied, "last_ack": self.last_ack,
                    "worker_running": bool(self.process and self.process.poll() is None), "events": list(self.events)}

    def devices(self):
        result = subprocess.run([self.cli, "--no-color", "usbmux", "list"], capture_output=True, text=True, timeout=20)
        if result.returncode:
            raise RuntimeError((result.stderr or result.stdout)[-1600:].strip())
        items = json.loads(result.stdout)
        unique = {}
        for item in items:
            if item.get("DeviceClass") == "iPhone":
                udid = item["UniqueDeviceID"]
                value = {"udid": udid, "name": item["DeviceName"], "ios": item["ProductVersion"], "connection": item["ConnectionType"]}
                if udid not in unique or value["connection"] == "USB":
                    unique[udid] = value
        return list(unique.values())

    def start(self, value):
        location = validate_location(value)
        udid = str(value.get("udid", ""))
        if not udid or len(udid) > 100:
            raise ValueError("Select your iPhone first.")
        if not self.operation.acquire(blocking=False):
            raise ValueError("A device operation is already in progress.")
        self.update("preparing", "Preparing your iPhone…")
        threading.Thread(target=self._start, args=(udid, location), daemon=True).start()

    def _start(self, udid, location):
        try:
            with self.lock:
                process = self.process
                current_device = self.device
            if process and process.poll() is None:
                if not current_device or current_device["udid"] != udid:
                    raise ValueError("Restore the current iPhone before switching devices.")
                with self.lock:
                    self.requested = location
                self.update("connecting", "Applying the selected location…")
                process.stdin.write(json.dumps({"op": "set", **location}) + "\n")
                process.stdin.flush()
                return
            candidates = self.devices()
            device = next((item for item in candidates if item["udid"] == udid), None)
            if device is None:
                raise ValueError("That iPhone is no longer connected. Unlock it and refresh devices.")
            with self.lock:
                self.device, self.requested = device, location
            mounted = subprocess.run([self.cli, "--no-color", "mounter", "auto-mount", "--udid", udid], capture_output=True, text=True, timeout=90)
            if mounted.returncode:
                raise RuntimeError((mounted.stderr or mounted.stdout)[-1600:].strip())
            self._spawn(udid, location)
        except Exception as exc:
            with self.lock:
                alive = bool(self.process and self.process.poll() is None)
            self.update("error", str(exc) + (" The previous simulation may still be active." if alive else ""))
        finally:
            self.operation.release()

    def _spawn(self, udid, location, clear=False):
        arguments = [self.python, "-u", str(ROOT / "device_worker.py"), "--udid", udid,
                     "--latitude", str(location["latitude"]), "--longitude", str(location["longitude"]), "--name", location["name"]]
        if clear:
            arguments.append("--clear")
        self.update("restoring" if clear else "connecting", "Restoring the phone’s real location…" if clear else "Opening the developer connection…")
        process = subprocess.Popen(arguments, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, bufsize=1, start_new_session=True)
        with self.lock:
            self.process = process
        threading.Thread(target=self._read_worker, args=(process,), daemon=True).start()

    def _read_worker(self, process):
        for line in process.stdout:
            text = line.strip()
            if not text:
                continue
            try:
                event = json.loads(text)
            except json.JSONDecodeError:
                with self.lock:
                    self.events.append(text[-600:])
                continue
            with self.lock:
                if self.process is not process:
                    continue
                kind = event.get("event")
                if kind == "applied":
                    self.applied = {key: event[key] for key in ("name", "latitude", "longitude")}
                    self.last_ack = event["at"]
                    if self.requested and all(self.requested[key] == self.applied[key] for key in ("latitude", "longitude", "name")):
                        self.phase, self.message = "active", "iPhone acknowledged the simulated location."
                    self.ready.set()
                elif kind == "cleared":
                    self.phase, self.message = "idle", "iPhone acknowledged the restore command."
                    self.applied, self.requested, self.last_ack = None, None, None
                elif kind == "clear_failed":
                    self.phase, self.message = "error", event["message"] + " Reconnect the same iPhone and try Restore again."
                elif kind in ("connecting", "reconnecting"):
                    self.phase = "restoring" if event.get("restoring") else kind
                    self.message = event.get("message", "Connecting to your iPhone…")
                elif kind == "command_error":
                    self.phase, self.message = "error", event["message"]
                if kind != "applied" or not self.events or not self.events[-1].endswith("Location acknowledged"):
                    self.events.append(time.strftime("%H:%M:%S") + "  " + ("Location acknowledged" if kind == "applied" else kind + (": " + event["message"] if "message" in event else "")))
        code = process.wait()
        with self.lock:
            if self.process is process and self.phase not in ("idle", "error"):
                self.phase, self.message = "error", "The simulation connection ended. Reconnect your iPhone and apply again, or Restore."
                self.events.append("Worker exited with status " + str(code))

    def restore(self, value=None):
        if not self.operation.acquire(blocking=False):
            raise ValueError("Wait for the current operation to finish, then restore.")
        try:
            with self.lock:
                process, device = self.process, self.device
                target = self.requested or self.applied or PRESETS[0]
            requested_udid = str((value or {}).get("udid", ""))
            if requested_udid and device and requested_udid != device["udid"] and process and process.poll() is None:
                raise ValueError("Select the iPhone with the active session before restoring.")
            if device is None or (requested_udid and requested_udid != device["udid"]):
                device = next((item for item in self.devices() if item["udid"] == requested_udid), None)
                with self.lock:
                    self.device = device
            if device is None:
                raise ValueError("Connect and select the iPhone you want to restore.")
            self.update("restoring", "Restoring the phone’s real location…")
            if process and process.poll() is None:
                process.stdin.write(json.dumps({"op": "clear"}) + "\n")
                process.stdin.flush()
            else:
                self._spawn(device["udid"], target, clear=True)
        finally:
            self.operation.release()

    def search(self, query):
        if len(query) < 3 or len(query) > 180:
            raise ValueError("Enter a place name between 3 and 180 characters.")
        with self.search_lock:
            time.sleep(max(0, 1.1 - (time.monotonic() - self.last_search)))
            self.last_search = time.monotonic()
            url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode({"q": query, "format": "jsonv2", "limit": 5})
            request = urllib.request.Request(url, headers={"User-Agent": "iPhoneLocationLocal/1.0 (personal desktop map selector)"})
            system_bundle = Path("/etc/ssl/cert.pem")
            context = ssl.create_default_context(cafile=str(system_bundle) if system_bundle.is_file() else None)
            with urllib.request.urlopen(request, timeout=12, context=context) as response:
                items = json.load(response)
        return [{"name": item.get("name") or item["display_name"].split(",")[0], "detail": item["display_name"],
                 "latitude": float(item["lat"]), "longitude": float(item["lon"])} for item in items]


def read_favorites():
    try:
        items = json.loads((DATA / "favorites.json").read_text())
        return [validate_location(item) for item in items][:100]
    except (OSError, ValueError, TypeError, KeyError):
        return []


def save_favorite(value):
    place = validate_location(value)
    items = read_favorites()
    items = [item for item in items if item["name"] != place["name"]]
    items.append(place)
    DATA.mkdir(exist_ok=True)
    temporary = DATA / "favorites.tmp"
    temporary.write_text(json.dumps(items[-100:], indent=2))
    temporary.replace(DATA / "favorites.json")
    return items[-100:]


class Handler(BaseHTTPRequestHandler):
    controller = None
    favorites_lock = threading.Lock()

    def log_message(self, *args):
        pass

    def send(self, data, code=200, content_type="application/json"):
        payload = json.dumps(data).encode() if content_type == "application/json" else data.encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: https://tile.openstreetmap.org; connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(payload)

    def allowed(self):
        return self.headers.get("Host") in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}")

    def authenticated(self):
        token = self.headers.get("X-Session-Token", "")
        return token.isascii() and secrets.compare_digest(token, TOKEN)

    def do_GET(self):
        if not self.allowed():
            return self.send({"error": "Invalid host."}, 403)
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/app.js", "/style.css"):
            name, kind = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}[path]
            return self.send((ROOT / name).read_text(), content_type=kind)
        if path == "/api/status":
            if not self.authenticated():
                return self.send({"error": "Open the app as directed by the launcher."}, 403)
            status = self.controller.snapshot()
            status.pop("worker_running", None)
            device = status["device"]
            status["device"] = {"udid": device["udid"]} if device else None
            return self.send({**status, "presets": PRESETS, "favorites": read_favorites()})
        return self.send({"error": "Not found."}, 404)

    def do_POST(self):
        if not self.allowed() or not self.authenticated():
            return self.send({"error": "Refresh this app before trying again."}, 403)
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://127.0.0.1:{self.server.server_port}", f"http://localhost:{self.server.server_port}"):
            return self.send({"error": "Invalid origin."}, 403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 10000:
                raise ValueError("Request is too large.")
            value = json.loads(self.rfile.read(length) or "{}")
            if not isinstance(value, dict):
                raise ValueError("Invalid request.")
            if self.path == "/api/devices":
                return self.send({"devices": self.controller.devices()})
            if self.path == "/api/start":
                self.controller.start(value)
                return self.send({"accepted": True}, 202)
            if self.path == "/api/restore":
                self.controller.restore(value)
                return self.send({"accepted": True}, 202)
            if self.path == "/api/favorite":
                with self.favorites_lock:
                    result = save_favorite(value)
                return self.send({"favorites": result})
            if self.path == "/api/search":
                return self.send({"results": self.controller.search(str(value.get("query", "")).strip())})
            return self.send({"error": "Not found."}, 404)
        except (ValueError, TypeError, KeyError) as exc:
            self.send({"error": str(exc)}, 400)
        except Exception as exc:
            self.send({"error": str(exc)}, 500)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--initial-udid")
    args = parser.parse_args()
    controller = Controller()
    Handler.controller = controller
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError:
        print("Port is already in use. If this app is already open, use that window.", flush=True)
        return 1
    url = f"http://127.0.0.1:{server.server_port}"
    print("iPhone Location is running at " + url, flush=True)
    launch_url = url + "/#session=" + TOKEN
    if args.no_browser:
        print("Open this private session link: " + launch_url, flush=True)
    else:
        webbrowser.open(launch_url)
    if args.initial_udid:
        controller.start({**PRESETS[0], "udid": args.initial_udid})

    def shutdown(signum, frame):
        state = controller.snapshot()
        if state["worker_running"]:
            try:
                controller.restore()
                controller.process.wait(timeout=25)
            except Exception:
                print("Restoration could not be confirmed. Reconnect the iPhone and use Restore, or restart the iPhone.", flush=True)
                if controller.process and controller.process.poll() is None:
                    controller.process.kill()
        raise KeyboardInterrupt

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
