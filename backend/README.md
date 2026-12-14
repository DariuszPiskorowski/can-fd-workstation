# CAN FD Bridge - Backend

Python WebSocket bridge between SocketCAN and the React UI.

## Requirements

```bash
pip install flask flask-socketio python-can
```

## Setup CAN interfaces on Raspberry Pi

```bash
sudo ip link set can0 up type can bitrate 500000 dbitrate 2000000 fd on
sudo ip link set can1 up type can bitrate 500000 dbitrate 2000000 fd on
```

## Run standalone

```bash
python3 can_bridge.py
```

## Run as Docker container

```bash
docker build -t can-fd-workstation .
docker run --privileged --network=host can-fd-workstation
```

The bridge listens on `ws://0.0.0.0:5000` and:
- Forwards all RX frames from can0/can1 to UI via `rx_frame` event (includes `isFd`, `bitrateSwitch`, `isExtendedId`)
- Accepts `send_frame` for one-shot TX (supports `isExtendedId`, `isFd`, `bitrateSwitch`)
- Accepts `start_cyclic` / `stop_cyclic` for cyclic sending
- Emits `status` with interface availability on connect
- Graceful shutdown with cleanup of CAN buses and cyclic tasks

## CAN interface settings

The CAN bus settings dialog applies one mode and nominal bitrate to both
interfaces. It supports CAN or CAN FD, nominal rates of 125, 250 and 500 kbit/s,
and CAN FD data rates of 500 and 2000 kbit/s. Changing settings briefly brings
both interfaces down. Stop cyclic sends and sequences before applying. The dialog
reads back each interface and shows errors rather than assuming success.

The container intentionally does not need NET_ADMIN. The optional host-side
`can-configd.py` service accepts only a small, validated set of operations on
`can0` and `can1` through a root-only Unix socket. It reads current settings
before making changes and attempts to restore them if a change fails; rollback
is best effort and its errors and actual interface state are reported.

When deploying a future image, install the host service from the repository:

```bash
sudo install -d /usr/local/libexec/can-fd-workstation
sudo install -m 755 host/can-configd.py /usr/local/libexec/can-fd-workstation/can-configd.py
sudo install -m 644 host/can-fd-config.service /etc/systemd/system/can-fd-config.service
sudo systemctl daemon-reload
sudo systemctl enable --now can-fd-config.service
```

The application container also needs the service socket directory mounted at
the same path, for example `--mount type=bind,src=/run/can-fd-workstation,dst=/run/can-fd-workstation,readonly`.
Preserve the deployment's existing network, device and restart settings when
recreating the container. Without the host service and mount, the new dialog
reports that configuration is unavailable and normal CAN messaging is unchanged.
The host service itself does not change settings at startup. Settings are applied
on demand and are not made persistent across host reboots by this feature.

The existing web application has no user authentication. Anyone with access to
it can use this dialog to change both CAN interfaces; restrict network access to
the application and backend to trusted users.
