# iPhone Location

[Contributing](CONTRIBUTING.md) · [Security and privacy](SECURITY.md) · [Source history](https://github.com/fruscai/iphone-location/commits/work/)

Local web interface for setting a connected iPhone’s simulated GPS location through Apple’s developer services.

The current version sets and holds a fixed location. It includes saved places, place search, a clickable map, custom coordinates, connection status, and a restore control.

## Requirements

- macOS and Python 3.14 were used for the current verification.
- `pymobiledevice3` 11.7.0 in an accessible Python environment.
- An unlocked, paired iPhone with Developer Mode enabled.

Install the device utility in an isolated environment:

```sh
pipx install pymobiledevice3==11.7.0
```

## Run

Double-click `Start.command`, or run:

```sh
python3 app.py
```

The launcher opens an authenticated local tab at `http://127.0.0.1:8766`. With `--no-browser`, open the private session link printed in the terminal. Keep that link private. Select the connected iPhone, choose a destination, and click **Use this location**. The status changes after the device acknowledges the coordinates.

The Mac and the worker must keep running. USB is preferred; a paired iPhone can also appear over Wi-Fi. Closing the browser tab leaves the worker running.

## Restore

Click **Restore real location** and wait for the device acknowledgement. Check the location in the app that receives it. If the connection is unavailable, reconnect and unlock the same iPhone before trying again.

Pressing Control-C in the server’s Terminal attempts restoration before exiting. Disconnecting a cable or ending a process is not a verified restore.

## Scope

Device acknowledgement confirms the developer command. It does not verify what Find My, Instagram, or another recipient displays. Live fixed-location commands have been verified on an iPhone running iOS 26.6.2. The restore response handling has automated tests; a live restore has not been tested.

This version has no route playback, packaged macOS installer, or standalone iPhone app. It does not provide a guarantee against tracking or detection of software simulation.

## Local data and network requests

Favorites are stored in `.state/favorites.json`. The server binds to loopback and requires a per-run request token for device commands. Device identifiers and simulation commands stay local.

Map tiles come from OpenStreetMap. Place searches go to Nominatim. These services receive the viewed map area or search text. Map and search availability depend on those services.

## Checks

```sh
python3 -B -m unittest -v test_app.py
node test_map.js
```

To use a different device utility installation, set `IPHONE_LOCATION_CLI` and, if needed, `IPHONE_LOCATION_PYTHON` before launching. The worker requires the userspace tunnel API present in the verified dependency version.

Online map tiles are off until you enable them. Enabling tiles sends requests for the viewed area to OpenStreetMap. Searching for a place sends the typed query to the search provider. Coordinates and saved places remain usable without map tiles.

## Separating the map from the device

[app.js](app.js) handles the browser interface. [app.py](app.py) serves the local page and checks request origins. [device_worker.py](device_worker.py) handles the device operation separately.

For an offline check run `node test_map.js` followed by `python3 -B -m unittest test_app`. Neither requires moving a real device. Use these results to distinguish map or request failures from device pairing problems.

**Troubleshooting.** If the page loads but a request is rejected, use the exact loopback host and port shown by the server. The default port is 8766. Do not disable host or origin checks. For a device failure, check pairing and Developer Mode separately.

## Source status

**December 26, 2026.** The ten Python tests and the map check passed without a paired phone. Setting and restoring a location still require an authorized device.

No GitHub release was published as of this check. Use the source history above to identify the revision you tested.
