#!/usr/bin/env python3
"""Constrained host-side SocketCAN configurator; communicates over a Unix socket."""
import json
import os
import socketserver
import subprocess
import threading

SOCKET_PATH = '/run/can-fd-workstation/control.sock'
INTERFACES = ('can0', 'can1')
BITRATES = (125000, 250000, 500000)
DATA_BITRATES = (500000, 2000000)
IP = '/usr/sbin/ip'
LOCK = threading.Lock()


def run_ip(*args):
    p = subprocess.run([IP, *args], capture_output=True, text=True, timeout=5, check=False)
    if p.returncode:
        raise RuntimeError(p.stderr.strip() or f'ip exited with status {p.returncode}')
    return p.stdout


def state(iface):
    entry = json.loads(run_ip('-details', '-json', 'link', 'show', 'dev', iface))[0]
    info = entry.get('linkinfo', {})
    if info.get('info_kind') != 'can':
        raise RuntimeError(f'{iface} is not a CAN interface')
    details = info.get('info_data', {})
    nominal = details.get('bittiming', {})
    data = details.get('data_bittiming', {})
    return {'interface': iface, 'up': 'UP' in entry.get('flags', []),
            'mode': 'fd' if 'FD' in details.get('ctrlmode', []) else 'can',
            'bitrate': nominal.get('bitrate'), 'dbitrate': data.get('bitrate'),
            'sample_point': nominal.get('sample_point'), 'sjw': nominal.get('sjw'),
            'dsample_point': data.get('sample_point'), 'dsjw': data.get('sjw'),
            'tdc': data.get('tdc', {}), 'ctrlmode': details.get('ctrlmode', [])}


def apply_one(iface, cfg, restore=False):
    run_ip('link', 'set', 'dev', iface, 'down')
    cmd = ['link', 'set', 'dev', iface, 'type', 'can', 'bitrate', str(cfg['bitrate'])]
    if restore and cfg.get('sample_point') is not None:
        cmd += ['sample-point', str(cfg['sample_point'])]
    if restore and cfg.get('sjw'):
        cmd += ['sjw', str(cfg['sjw'])]
    if cfg['mode'] == 'fd':
        cmd += ['dbitrate', str(cfg['dbitrate'])]
        if restore and cfg.get('dsample_point') is not None:
            cmd += ['dsample-point', str(cfg['dsample_point'])]
        if restore and cfg.get('dsjw'):
            cmd += ['dsjw', str(cfg['dsjw'])]
        if restore and cfg.get('tdc'):
            tdc = cfg['tdc']
            modes = cfg.get('ctrlmode', [])
            manual = any(m in modes for m in ('TDC-MANUAL', 'TDC_MANUAL'))
            automatic = any(m in modes for m in ('TDC-AUTO', 'TDC_AUTO'))
            if manual or automatic:
                if 'tdco' not in tdc or (manual and 'tdcv' not in tdc):
                    raise RuntimeError(f'{iface}: incomplete TDC settings for rollback')
                for name in ('tdcv', 'tdco', 'tdcf'):
                    if name in tdc and (name != 'tdcv' or manual):
                        cmd += [name, str(tdc[name])]
                cmd += ['tdc-mode', 'manual' if manual else 'auto']
        cmd += ['fd', 'on']
    else:
        cmd += ['fd', 'off']
    run_ip(*cmd)
    if not restore or cfg['up']:
        run_ip('link', 'set', 'dev', iface, 'up')


def handle(req):
    if not isinstance(req, dict):
        raise ValueError('Request must be an object')
    action = req.get('action')
    if action not in ('status', 'apply'):
        raise ValueError('Unsupported action')
    if action == 'apply':
        mode, bitrate, dbitrate = req.get('mode'), req.get('bitrate'), req.get('dbitrate')
        if mode not in ('can', 'fd') or type(bitrate) is not int or bitrate not in BITRATES:
            raise ValueError('Invalid CAN mode or bitrate')
        if mode == 'fd' and (type(dbitrate) is not int or dbitrate not in DATA_BITRATES):
            raise ValueError('Invalid CAN FD data bitrate')
    with LOCK:
        if action == 'status':
            result = {}
            for iface in INTERFACES:
                try:
                    result[iface] = state(iface)
                except Exception as exc:
                    result[iface] = {'interface': iface, 'error': str(exc)}
            return {'ok': True, 'interfaces': result}
        # Read both before touching either. A failed preflight leaves both untouched.
        previous = {iface: state(iface) for iface in INTERFACES}
        for iface, old in previous.items():
            if not old['bitrate'] or (old['mode'] == 'fd' and not old['dbitrate']):
                raise RuntimeError(f'{iface}: cannot read existing timing for rollback')
        requested = {'mode': mode, 'bitrate': bitrate, 'dbitrate': dbitrate}
        touched = []
        try:
            for iface in INTERFACES:
                touched.append(iface)
                apply_one(iface, requested)
            observed = {iface: state(iface) for iface in INTERFACES}
            for iface, actual in observed.items():
                if (not actual['up'] or actual['mode'] != mode or actual['bitrate'] != bitrate
                        or (mode == 'fd' and actual['dbitrate'] != dbitrate)):
                    raise RuntimeError(f'{iface}: kernel state does not match request')
            return {'ok': True, 'interfaces': observed}
        except Exception as exc:
            rollback_errors = {}
            for iface in touched:
                try:
                    apply_one(iface, previous[iface], restore=True)
                except Exception as rollback_exc:
                    rollback_errors[iface] = str(rollback_exc)
            observed = {}
            for iface in INTERFACES:
                try:
                    observed[iface] = state(iface)
                except Exception as state_exc:
                    observed[iface] = {'interface': iface, 'error': str(state_exc)}
            return {'ok': False, 'error': str(exc), 'rollback_errors': rollback_errors, 'interfaces': observed}


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(10)
        try:
            line = self.rfile.readline(4097)
            if not line.endswith(b'\n') or len(line) > 4096:
                raise ValueError('Invalid request length')
            result = handle(json.loads(line))
        except Exception as exc:
            result = {'ok': False, 'error': str(exc)}
        self.wfile.write(json.dumps(result).encode() + b'\n')


if __name__ == '__main__':
    os.umask(0o077)
    if os.path.exists(SOCKET_PATH):
        os.unlink(SOCKET_PATH)
    with socketserver.UnixStreamServer(SOCKET_PATH, Handler) as server:
        os.chmod(SOCKET_PATH, 0o600)
        server.serve_forever()
