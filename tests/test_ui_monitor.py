import threading
import time
import unittest
from unittest import mock

import ui_monitor


class SnapshotTests(unittest.TestCase):
    def test_single_flight_and_nonblocking_request(self):
        started, release = threading.Event(), threading.Event()
        def collect(arg):
            started.set()
            release.wait(3)
            return {"selected": arg}
        poller = ui_monitor.SnapshotPoller(collect)
        self.assertTrue(poller.request("a"))
        try:
            self.assertTrue(started.wait(1))
            self.assertFalse(poller.request("b"))
            self.assertIsNone(poller.take())
        finally:
            release.set()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            result = poller.take()
            if result is not None:
                break
            time.sleep(.01)
        self.assertEqual(result["data"], {"selected": "a"})
        self.assertTrue(poller.request("b"))
        poller.close()
        self.assertFalse(poller.request("c"))

    def test_exception_is_reported_and_next_poll_possible(self):
        poller = ui_monitor.SnapshotPoller(mock.Mock(side_effect=ValueError("broken")))
        self.assertTrue(poller.request())
        deadline = time.monotonic() + 2
        result = None
        while result is None and time.monotonic() < deadline:
            result = poller.take()
            time.sleep(.01)
        self.assertIn("ValueError", result["error"])
        self.assertIsNone(result["data"])
        self.assertFalse(poller.pending)

    def test_active_states_filters_unowned_and_dead(self):
        self.assertEqual(ui_monitor.active_states({
            "a": {"managed": True, "alive": True},
            "b": {"managed": False, "alive": True},
            "c": {"managed": True, "alive": False},
        }), {"a": {"managed": True, "alive": True}})

    def test_snapshot_reads_models_once_and_telemetry_only_for_selected(self):
        import core
        import multi
        import custom_services
        state = {"backend_kind": "strata-cli", "managed": True, "alive": True}
        with mock.patch.object(multi, "all_states", return_value={"a": state, "b": state}) as states, \
             mock.patch.object(multi, "strata_telemetry", return_value={"ram_mib": 10}) as telemetry, \
             mock.patch.object(core, "all_gpu_metrics", return_value=[]), \
             mock.patch.object(core, "ram_metrics", return_value={}), \
             mock.patch.object(core, "get_status", return_value={}), \
             mock.patch.object(custom_services, "list_profiles", return_value=[]):
            result = ui_monitor.collect_snapshot("a", lambda sid, status: "stopped")
        states.assert_called_once_with()
        telemetry.assert_called_once_with(state)
        self.assertEqual(result["telemetry"], {"a": {"ram_mib": 10}})
        self.assertEqual(result["errors"], {})


if __name__ == "__main__":
    unittest.main()
