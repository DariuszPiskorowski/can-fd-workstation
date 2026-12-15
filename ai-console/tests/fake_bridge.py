"""Stand-in for the CAN container, so tests never put frames on a real bus. Port 5055.

Every send_frame is answered with a UDS-like response: ID+8, service+0x40, then D2 04 (= 1234 little endian).
"""
import logging
import time

import socketio
from werkzeug.serving import run_simple

sio = socketio.Server(async_mode="threading")


@sio.event
def connect(sid, environ):
    sio.emit("status", {"can0": True, "can1": True}, to=sid)


@sio.on("send_frame")
def send_frame(sid, f):
    data = f["data"]
    if f["canId"] == "1BFE5200":  # module start: a few frames with one changing counter, plus unrelated traffic
        for n in range(4):
            for can_id, payload in (("1BFE5201", ["02", "EA", f"{n:02X}", "55", "00", f"{16 * n:02X}", "00", "00"]),
                                    ("1BFE2200", ["11", "22", "33", f"{n:02X}"])):
                sio.emit("rx_frame", {"canId": can_id, "data": payload, "interface": "can1", "isFd": True,
                                      "timestamp": int(time.time() * 1000), "isExtendedId": True})
            sio.sleep(0.2)
        return
    reply = [f"{int(data[0], 16) + 0x40:02X}"] + data[1:3] + ["D2", "04"]
    sio.emit("rx_frame", {"canId": f"{int(f['canId'], 16) + 8:X}", "data": reply, "interface": f["interface"],
                          "timestamp": int(time.time() * 1000), "isFd": False, "isExtendedId": f["isExtendedId"]})


logging.getLogger("werkzeug").setLevel(logging.ERROR)
run_simple("127.0.0.1", 5055, socketio.WSGIApp(sio), threaded=True)
