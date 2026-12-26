# Contributing to iPhone Location

Use the map tests for coordinate changes and the Python suite for request handling. Reproduce issues with fictional coordinates. Leave device identifiers, pairing records and location histories out of reports.

From the repository root, run the following check in a POSIX shell.

```sh
python3 -B -m unittest test_app && node test_map.js
```

## What to include in a change

Test the map with invented coordinates and include the expected latitude and longitude order. State whether the issue occurred before or after a device request.

Include the revision you tested and the first failing step. See [setup and troubleshooting](README.md) and [security guidance](SECURITY.md).
