import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'backend'))
import can_bridge


class BridgeConfigTests(unittest.TestCase):
    def setUp(self):
        self.client = can_bridge.socketio.test_client(can_bridge.app)
        self.client.get_received()

    def tearDown(self):
        can_bridge.cyclic_tasks.clear()
        self.client.disconnect()

    def test_status_returns_helper_result(self):
        response = {'ok': True, 'interfaces': {'can0': {'mode': 'fd'}}}
        with patch.object(can_bridge, 'can_config_request', return_value=response) as helper:
            self.assertEqual(self.client.emit('can_config_status', callback=True), response)
        helper.assert_called_once_with({'action': 'status'})

    def test_valid_request_is_applied_and_broadcast(self):
        response = {'ok': True, 'interfaces': {}}
        with patch.object(can_bridge, 'can_config_request', return_value=response) as helper, \
             patch.dict(can_bridge.buses, {'can0': object(), 'can1': object()}):
            result = self.client.emit('can_config_apply', {'mode': 'fd', 'bitrate': 500000, 'dbitrate': 500000}, callback=True)
        self.assertTrue(result['ok'])
        helper.assert_called_once_with({'action': 'apply', 'mode': 'fd', 'bitrate': 500000, 'dbitrate': 500000})
        self.assertIn('can_config_changed', [event['name'] for event in self.client.get_received()])

    def test_apply_refuses_to_change_settings_when_cyclic_active(self):
        can_bridge.cyclic_tasks['cycle'] = object()
        with patch.object(can_bridge, 'can_config_request') as helper:
            result = self.client.emit('can_config_apply', {'mode': 'can', 'bitrate': 250000, 'dbitrate': None}, callback=True)
        self.assertFalse(result['ok'])
        self.assertIn('cyclic', result['error'])
        helper.assert_not_called()

    def test_invalid_request_never_reaches_host_helper(self):
        with patch.object(can_bridge, 'can_config_request') as helper:
            result = self.client.emit('can_config_apply', {'mode': 'can', 'bitrate': '500000;reboot'}, callback=True)
        self.assertFalse(result['ok'])
        helper.assert_not_called()

if __name__ == '__main__':
    unittest.main()
