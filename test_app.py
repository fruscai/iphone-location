import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import app


class LocationTests(unittest.TestCase):
    def make_controller(self):
        with patch.object(app, "find_tools", return_value=("/fake/pmd", "/fake/python")):
            return app.Controller()

    def test_rejects_invalid_coordinates(self):
        for lat, lon in [(float("nan"), 2), (1, float("inf")), (91, 2), (1, -181), ("", 1)]:
            with self.subTest(latitude=lat, longitude=lon), self.assertRaises((ValueError, TypeError)):
                app.validate_location({"latitude": lat, "longitude": lon})

    def test_negative_longitude_is_preserved(self):
        value = app.validate_location({"latitude": 37.9383, "longitude": -122.4894, "name": "San Quentin"})
        self.assertEqual(value["longitude"], -122.4894)

    def test_favorites_persist_and_replace_by_name(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(app, "DATA", Path(directory)):
            app.save_favorite({"name": "Saved place", "latitude": 1, "longitude": 2})
            app.save_favorite({"name": "Saved place", "latitude": 3, "longitude": -4})
            saved = app.read_favorites()
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0]["longitude"], -4)
            self.assertFalse((Path(directory) / "favorites.tmp").exists())

    def test_stale_acknowledgement_is_not_active(self):
        controller = self.make_controller()
        controller.process = Mock()
        controller.process.poll.return_value = None
        controller.phase, controller.last_ack = "active", time.time() - 60
        self.assertEqual(controller.snapshot()["phase"], "reconnecting")

    def test_failed_restore_preserves_last_applied_location(self):
        controller = self.make_controller()
        controller.applied = dict(app.PRESETS[0])
        process = Mock()
        process.stdout = [json.dumps({"event": "clear_failed", "message": "Device disconnected"})]
        process.wait.return_value = 1
        controller.process = process
        controller._read_worker(process)
        self.assertEqual(controller.phase, "error")
        self.assertIsNotNone(controller.applied)
        self.assertIn("Device disconnected", controller.message)

    def test_restore_requires_device_acknowledgement(self):
        controller = self.make_controller()
        process = Mock()
        process.poll.return_value = None
        controller.process, controller.device = process, {"udid": "phone-a"}
        controller.restore()
        self.assertEqual(controller.phase, "restoring")
        self.assertEqual(json.loads(process.stdin.write.call_args.args[0]), {"op": "clear"})
        process.kill.assert_not_called()

    def test_restore_cannot_target_another_phone_during_session(self):
        controller = self.make_controller()
        process = Mock()
        process.poll.return_value = None
        controller.process, controller.device = process, {"udid": "phone-a"}
        with self.assertRaises(ValueError):
            controller.restore({"udid": "phone-b"})
        process.stdin.write.assert_not_called()

    def test_previous_target_ack_does_not_confirm_new_target(self):
        controller = self.make_controller()
        controller.requested = {"name": "New", "latitude": 10, "longitude": 20}
        controller.phase = "connecting"
        event = {"event": "applied", "at": time.time(), "name": "Old", "latitude": 1, "longitude": 2}
        process = Mock()
        process.stdout = [json.dumps(event)]
        process.wait.return_value = 1
        controller.process = process
        controller._read_worker(process)
        self.assertNotEqual(controller.phase, "active")

    def test_token_and_origin_are_required_for_device_commands(self):
        for headers in [
            {"Host": "127.0.0.1:8766"},
            {"Host": "127.0.0.1:8766", "X-Session-Token": app.TOKEN, "Origin": "https://example.org"},
            {"Host": "attacker.example:8766", "X-Session-Token": app.TOKEN},
        ]:
            handler = app.Handler.__new__(app.Handler)
            handler.headers, handler.server = headers, Mock(server_port=8766)
            handler.controller, handler.send = Mock(), Mock()
            handler.path = "/api/start"
            handler.do_POST()
            self.assertEqual(handler.send.call_args.args[1], 403)
            handler.controller.start.assert_not_called()

    def test_successful_clear_removes_active_coordinates(self):
        controller = self.make_controller()
        controller.applied = controller.requested = dict(app.PRESETS[0])
        process = Mock()
        process.stdout = [json.dumps({"event": "cleared"})]
        process.wait.return_value = 0
        controller.process = process
        controller._read_worker(process)
        self.assertEqual(controller.phase, "idle")
        self.assertIsNone(controller.applied)


if __name__ == "__main__":
    unittest.main()
