import argparse
import asyncio
import json
import math
import signal
import sys
import time

from pymobiledevice3.remote.userspace_tunnel import UserspaceRsdTunnel
from pymobiledevice3.services.dvt.instruments.dvt_provider import DvtProvider
from pymobiledevice3.services.dvt.instruments.location_simulation import LocationSimulation


def emit(event, **values):
    print(json.dumps({"event": event, "at": time.time(), **values}), flush=True)


def coordinates(value):
    lat, lon = float(value["latitude"]), float(value["longitude"])
    if not math.isfinite(lat) or not math.isfinite(lon) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("Coordinates are outside the valid range.")
    return lat, lon


async def run(args):
    loop = asyncio.get_running_loop()
    changed = asyncio.Event()
    target = {"latitude": args.latitude, "longitude": args.longitude, "name": args.name}
    restoring = args.clear
    shutdown = False
    restore_attempts = 0

    def receive():
        nonlocal target, restoring, shutdown
        line = sys.stdin.readline()
        if not line:
            shutdown = True
            restoring = True
        else:
            try:
                command = json.loads(line)
                if command.get("op") == "clear":
                    restoring = True
                elif command.get("op") == "set":
                    coordinates(command)
                    target = command
                    restoring = False
                else:
                    raise ValueError("Unknown command.")
            except (ValueError, TypeError, KeyError) as exc:
                emit("command_error", message=str(exc))
        changed.set()
        if shutdown:
            loop.remove_reader(sys.stdin.fileno())

    loop.add_reader(sys.stdin.fileno(), receive)

    def request_stop():
        nonlocal restoring, shutdown
        restoring = True
        shutdown = True
        changed.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, request_stop)

    while True:
        changed.clear()
        emit("connecting", restoring=restoring)
        try:
            tunnel = UserspaceRsdTunnel(serial=args.udid, autopair=False)
            try:
                rsd = await asyncio.wait_for(tunnel.aopen(), 30)
                async with DvtProvider(rsd) as dvt, LocationSimulation(dvt) as location:
                    while True:
                        changed.clear()
                        if restoring:
                            await asyncio.wait_for(location.clear(), 15)
                            emit("cleared")
                            return 0
                        current = dict(target)
                        lat, lon = coordinates(current)
                        await asyncio.wait_for(location.set(lat, lon), 15)
                        emit("applied", latitude=lat, longitude=lon, name=current.get("name", "Custom location"))
                        try:
                            await asyncio.wait_for(changed.wait(), 15)
                        except asyncio.TimeoutError:
                            pass
            finally:
                await asyncio.wait_for(tunnel.aclose(), 10)
        except Exception as exc:
            message = str(exc).strip() or type(exc).__name__
            if restoring:
                restore_attempts += 1
                if restore_attempts >= 3 or shutdown:
                    emit("clear_failed", message="Could not confirm restoration: " + message)
                    return 1
            emit("reconnecting", message=message, restoring=restoring)
            try:
                await asyncio.wait_for(changed.wait(), 5)
            except asyncio.TimeoutError:
                pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--udid", required=True)
    parser.add_argument("--latitude", type=float, default=0)
    parser.add_argument("--longitude", type=float, default=0)
    parser.add_argument("--name", default="Custom location")
    parser.add_argument("--clear", action="store_true")
    sys.exit(asyncio.run(run(parser.parse_args())))
