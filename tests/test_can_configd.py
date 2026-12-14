import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('can_configd', Path(__file__).parents[1] / 'host/can-configd.py')
configd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(configd)


def channel(iface, mode='fd', bitrate=500000, dbitrate=2000000):
    return {'interface': iface, 'up': True, 'mode': mode, 'bitrate': bitrate, 'dbitrate': dbitrate,
            'sample_point': '0.875', 'sjw': 1, 'dsample_point': '0.750', 'dsjw': 1}


class ConfigTests(unittest.TestCase):
    def test_reads_real_ip_json_shape(self):
        ip_info = [{'flags': ['UP'], 'linkinfo': {'info_kind': 'can', 'info_data': {
            'ctrlmode': ['FD', 'TDC-AUTO'], 'bittiming': {'bitrate': 500000},
            'data_bittiming': {'bitrate': 2000000}}}}]
        with patch.object(configd, 'run_ip', return_value=json.dumps(ip_info)):
            actual = configd.state('can0')
        self.assertEqual((actual['up'], actual['mode'], actual['bitrate'], actual['dbitrate']),
                         (True, 'fd', 500000, 2000000))

    def test_validation_never_runs_ip_for_injected_input(self):
        with patch.object(configd, 'run_ip') as run:
            for bad in [{'action': 'apply', 'mode': 'fd', 'bitrate': '500000;reboot', 'dbitrate': 500000},
                        {'action': 'apply', 'mode': 'fd', 'bitrate': 500000, 'dbitrate': 12345},
                        {'action': 'apply', 'mode': 'fd', 'bitrate': True, 'dbitrate': 500000}]:
                with self.assertRaises(ValueError):
                    configd.handle(bad)
            run.assert_not_called()

    def test_apply_both_can_fd(self):
        previous = [channel('can0'), channel('can1')]
        after = [channel('can0', bitrate=250000, dbitrate=500000), channel('can1', bitrate=250000, dbitrate=500000)]
        with patch.object(configd, 'state', side_effect=previous + after), patch.object(configd, 'apply_one') as apply:
            result = configd.handle({'action': 'apply', 'mode': 'fd', 'bitrate': 250000, 'dbitrate': 500000})
        self.assertTrue(result['ok'])
        self.assertEqual([call.args[0] for call in apply.call_args_list], ['can0', 'can1'])

    def test_classic_command_omits_data_bitrate(self):
        with patch.object(configd, 'run_ip') as run:
            configd.apply_one('can0', {'mode': 'can', 'bitrate': 125000})
        command = run.call_args_list[1].args
        self.assertNotIn('dbitrate', command)
        self.assertEqual(command[-2:], ('fd', 'off'))

    def test_restore_manual_tdc_settings(self):
        old = channel('can0')
        old.update({'ctrlmode': ['FD', 'TDC-MANUAL'], 'tdc': {'tdcv': 2, 'tdco': 5, 'tdcf': 1}})
        with patch.object(configd, 'run_ip') as run:
            configd.apply_one('can0', old, restore=True)
        command = run.call_args_list[1].args
        self.assertIn('tdc-mode', command)
        self.assertEqual(command[command.index('tdc-mode') + 1], 'manual')
        self.assertEqual(command[command.index('tdco') + 1], '5')

    def test_second_channel_failure_attempts_rollback_on_both(self):
        previous = [channel('can0'), channel('can1')]
        with patch.object(configd, 'state', side_effect=previous + previous), patch.object(configd, 'apply_one', side_effect=[None, RuntimeError('invalid timing'), None, None]) as apply:
            result = configd.handle({'action': 'apply', 'mode': 'can', 'bitrate': 125000})
        self.assertFalse(result['ok'])
        self.assertEqual([c.args[0] for c in apply.call_args_list], ['can0', 'can1', 'can0', 'can1'])
        self.assertTrue(apply.call_args_list[2].kwargs['restore'])
        self.assertEqual(result['rollback_errors'], {})

    def test_preflight_failure_does_not_touch_either_channel(self):
        with patch.object(configd, 'state', side_effect=[channel('can0'), RuntimeError('missing can1')]), patch.object(configd, 'apply_one') as apply:
            with self.assertRaises(RuntimeError):
                configd.handle({'action': 'apply', 'mode': 'fd', 'bitrate': 500000, 'dbitrate': 500000})
        apply.assert_not_called()

if __name__ == '__main__':
    unittest.main()
