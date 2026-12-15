#!/usr/bin/env python3
"""CAN AI console. Talks to the CAN container over Socket.IO only; it never opens SocketCAN."""
import collections
import json
import os
import threading
import time
from pathlib import Path

import socketio
from flask import Flask, Response, abort, jsonify, request

from agent import ask
from decode import clean_rule, decode, matches, norm_id, parse_bytes
from store import MAX_FILE, Store

HERE = Path(__file__).parent
DATA = Path(os.environ.get("CAN_AI_DATA", HERE / "data"))
BRIDGE = os.environ.get("CAN_BRIDGE_URL", "http://127.0.0.1:5000")
PORT = int(os.environ.get("CAN_AI_PORT", "8080"))

app = Flask(__name__, static_folder=str(HERE / "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = MAX_FILE + 100_000
store = Store(Path(os.environ.get("CAN_AI_WORKSPACE", HERE / "workspace")), DATA / "trash")


def load(name, default):
    try:
        return json.loads((DATA / name).read_text())
    except FileNotFoundError:
        return default


def persist(name, value):
    DATA.mkdir(parents=True, exist_ok=True)
    temp = DATA / (name + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=1))
    temp.replace(DATA / name)


def track(table, frame):
    """Keep the latest frame per ID and remember when each byte last changed."""
    key = f"{frame['dir']}|{frame['interface']}|{frame['canId']}"
    old = table.get(key)
    if old is None and len(table) >= 500:
        return
    now, data = frame["time"] or 0, list(frame["data"])
    changed = dict(old["changed"]) if old else {}
    if old:
        for i, byte in enumerate(data):
            if i >= len(old["data"]) or old["data"][i] != byte:
                changed[i] = now
    table[key] = {"dir": frame["dir"], "interface": frame["interface"], "canId": frame["canId"],
                  "data": data, "changed": changed, "time": now,
                  "count": old["count"] + 1 if old else 1,
                  "period": now - old["time"] if old else None}


class State:
    def __init__(self):
        self.lock = threading.Condition()
        self.log = collections.deque(maxlen=2000)
        self.seq = 0
        self.version = 0  # bumps when results, status or files change
        self.rules = {r["name"]: r for r in load("rules.json", [])}
        self.results = {}
        self.chat = load("chat.json", [])
        self.projects = load("projects.json", [])
        self.table = {}  # one row per direction, interface and CAN ID
        self.module = {"tx": "1BFE5200", "rx": "1BFE5201", "bus": "can1", "auto": True,
                       **load("module.json", {})}
        self.bridge = False
        self.can = {"can0": None, "can1": None}  # None = unknown

    def add(self, entry):
        with self.lock:
            self.seq += 1
            self.log.append({"seq": self.seq, **entry})
            if entry["dir"] != "ERR":
                track(self.table, entry)
            if entry["dir"] == "RX":
                self.apply(entry)
            self.lock.notify_all()

    def apply(self, frame):
        for name, rule in self.rules.items():
            if not matches(rule, frame):
                continue
            out = decode(rule, frame["data"])
            if out is None:
                continue
            raw, value, verdict = out
            old = self.results.get(name, {"count": 0, "nok": 0, "min": value, "max": value})
            self.results[name] = {
                "raw": raw, "value": value, "verdict": verdict, "time": frame["time"],
                "count": old["count"] + 1, "nok": old["nok"] + (verdict == "NOK"),
                "min": min(old["min"], value), "max": max(old["max"], value)}
            self.version += 1

    def changed(self):
        with self.lock:
            self.version += 1
            self.lock.notify_all()

    def snapshot(self):
        with self.lock:
            return {"module": dict(self.module), "bridge": self.bridge, "can": dict(self.can), "projects": list(self.projects),
                    "rules": [{**r, "result": self.results.get(n)} for n, r in self.rules.items()]}

    def set_rules(self, rules, drop=()):
        with self.lock:
            for name in drop:
                self.rules.pop(name, None)
                self.results.pop(name, None)
            for rule in rules:
                self.rules[rule["name"]] = rule
                self.results.pop(rule["name"], None)
            persist("rules.json", list(self.rules.values()))
        self.changed()


state = State()
bridge = socketio.Client(reconnection=True)


@bridge.event
def connect():
    state.bridge = True
    state.changed()
    bridge.start_background_task(refresh_can)


def refresh_can(*_):
    # The container's "status" event is sent before a new client can receive it, so ask (read-only).
    try:
        reply = bridge.call("can_config_status", timeout=10)
    except socketio.exceptions.SocketIOError:
        return
    if isinstance(reply, dict) and reply.get("ok"):
        state.can = {k: bool(v.get("up")) for k, v in reply["interfaces"].items()}
        state.changed()


@bridge.event
def disconnect(*_):
    state.bridge = False
    state.can = {"can0": None, "can1": None}
    state.changed()


@bridge.on("status")
def on_status(data):
    state.can = {k: bool(data.get(k)) for k in ("can0", "can1")}
    state.changed()


@bridge.on("can_config_changed")
def on_config_changed(_):
    bridge.start_background_task(refresh_can)


@bridge.on("rx_frame")
def on_rx(data):
    state.add({"dir": "RX", "time": data.get("timestamp"), "interface": data.get("interface"),
               "canId": data.get("canId"), "data": data.get("data", []),
               "isFd": data.get("isFd"), "isExtendedId": data.get("isExtendedId")})


@bridge.on("error")
def on_error(data):
    state.add({"dir": "ERR", "time": int(time.time() * 1000), "text": str(data.get("message"))[:300]})


def connect_bridge():
    while True:
        try:
            bridge.connect(BRIDGE)
            return
        except socketio.exceptions.ConnectionError:
            time.sleep(3)


@app.before_request
def guard():
    # Local only: blocks DNS rebinding and cross-site form posts that could send CAN frames.
    if request.host not in (f"localhost:{PORT}", f"127.0.0.1:{PORT}"):
        abort(403)
    if request.method not in ("GET", "HEAD") and request.headers.get("X-CAN-UI") != "1":
        abort(403)


@app.errorhandler(ValueError)
@app.errorhandler(OSError)
def bad_request(error):
    return jsonify(error=str(error)), 400


@app.after_request
def no_cache(response):
    # A browser restoring an old tab must never run an outdated page against the new API.
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.get("/api/stream")
def stream():
    def events():
        seq, version = 0, -1
        sent = -1
        while True:
            with state.lock:
                if state.seq == seq and state.version == version:
                    state.lock.wait(timeout=10)
                errors = [e for e in state.log if e["seq"] > seq and e["dir"] == "ERR"][-5:]
                seq = state.seq
                table = list(state.table.values()) if seq != sent else None
                sent = seq
                snap = state.snapshot() if state.version != version else None
                version = state.version
            yield f"data: {json.dumps({'table': table, 'errors': errors, 'state': snap})}\n\n"
            time.sleep(0.15)  # batch bursts so a busy bus does not flood the browser

    return Response(events(), mimetype="text/event-stream", headers={"Cache-Control": "no-store"})


@app.get("/api/files")
def files():
    return jsonify(store.tree())


@app.get("/api/file")
def file_get():
    folder, name = request.args.get("folder", ""), request.args.get("name", "")
    return jsonify(text=store.read_text(folder, name),
                   editable=Path(name).suffix.lower() not in (".xlsx", ".xlsm", ".docx"))


@app.post("/api/folder")
def folder_new():
    store.mkdir(request.get_json()["name"])
    return jsonify(ok=True)


@app.post("/api/file")
def file_new():
    body = request.get_json()
    name = store.save(body.get("folder", ""), body["name"], body.get("text", "").encode(),
                      overwrite=bool(body.get("overwrite")))
    return jsonify(name=name)


@app.post("/api/upload")
def upload():
    item = request.files["file"]
    name = store.save(request.form.get("folder", ""), item.filename, item.read())
    return jsonify(name=name)


@app.post("/api/delete")
def delete():
    body = request.get_json()
    store.delete(body.get("folder", ""), body.get("name"))
    if body.get("name") is None:
        set_projects([p for p in state.projects if p != body.get("folder")])
    return jsonify(ok=True)


def set_projects(names):
    state.projects = [n for n in dict.fromkeys(names) if n in store.folders()]
    persist("projects.json", state.projects)
    state.changed()


@app.post("/api/projects")
def projects():
    set_projects(request.get_json()["projects"])
    return jsonify(ok=True)


@app.post("/api/rule")
def rule_save():
    body = request.get_json()
    rule = clean_rule(body["rule"])
    state.set_rules([rule], drop=[body["replaces"]] if body.get("replaces") else [])
    return jsonify(ok=True)


@app.post("/api/rule/delete")
def rule_delete():
    state.set_rules([], drop=[request.get_json()["name"]])
    return jsonify(ok=True)


@app.post("/api/reset")
def reset():
    with state.lock:
        state.results.clear()
        state.log.clear()
        state.table.clear()
        state.seq += 1
    state.changed()
    return jsonify(ok=True)


@app.post("/api/module")
def module_save():
    body = request.get_json()
    if body.get("bus") not in ("can0", "can1"):
        raise ValueError("Wybierz can0 albo can1")
    state.module = {"tx": norm_id(body.get("tx", "")), "rx": norm_id(body.get("rx", "")),
                    "bus": body["bus"], "auto": bool(body.get("auto"))}
    persist("module.json", state.module)
    state.changed()
    return jsonify(ok=True)


@app.post("/api/send")
def send():
    transmit(request.get_json())
    return jsonify(ok=True)


def transmit(body):
    """Validate a frame, show it in the terminal and hand it to the container."""
    interface = body.get("interface")
    if interface not in ("can0", "can1"):
        raise ValueError("Wybierz can0 albo can1")
    data = parse_bytes(body.get("data"))
    can_id = norm_id(body.get("canId", ""))
    extended = bool(body.get("isExtendedId"))
    is_fd = bool(body.get("isFd")) or len(data) > 8
    if not extended and int(can_id, 16) > 0x7FF:
        raise ValueError("ID powyżej 0x7FF wymaga ramki rozszerzonej (EXT)")
    if len(data) > 64:
        raise ValueError("Maksymalnie 64 bajty")
    if not bridge.connected:
        raise ValueError("Brak połączenia z kontenerem")
    payload = {"interface": interface, "canId": can_id, "data": [f"{b:02X}" for b in data],
               "isExtendedId": extended, "isFd": is_fd,
               "bitrateSwitch": is_fd and bool(body.get("bitrateSwitch", False))}
    # Log first so a fast response never shows up above its request.
    state.add({"dir": "TX", "time": int(time.time() * 1000), **payload})
    bridge.emit("send_frame", payload)
    return payload


MAX_ROUNDS, MAX_AUTO_FRAMES = 5, 20


def may_auto_send(frame):
    """The AI sends by itself only to the module; anything else waits for the user's click."""
    module = state.module
    try:
        return module["auto"] and frame.get("interface") == module["bus"] \
            and norm_id(frame.get("canId", "")) == module["tx"]
    except ValueError:
        return False


def exchange(frame, wait=1.0, settle=0.3):
    """Send one frame and collect what the module answers."""
    with state.lock:
        mark = state.seq
    sent = transmit(frame)
    rx_id = state.module["rx"]

    def answers():
        return [e for e in state.log if e["seq"] > mark and e["dir"] == "RX"
                and e["canId"] == rx_id and e["interface"] == sent["interface"]]

    with state.lock:
        state.lock.wait_for(answers, timeout=wait)
    time.sleep(settle)
    with state.lock:
        got = [" ".join(e["data"]) for e in answers()][:10]
    return {"label": str(frame.get("label", ""))[:200], "interface": sent["interface"],
            "canId": sent["canId"], "data": " ".join(sent["data"]), "rxId": rx_id, "rx": got}


def traffic_text():
    with state.lock:
        lines = []
        mine = set(state.module.values())
        others = [{**row, "seq": 0} for row in state.table.values() if row["canId"] not in mine][:60]
        recent = [e for e in state.log if e["dir"] == "ERR" or e["canId"] in mine][-120:]
        for e in others + recent:
            stamp = time.strftime("%H:%M:%S", time.localtime((e["time"] or 0) / 1000))
            if e["dir"] == "ERR":
                lines.append(f"{stamp} BŁĄD {e['text']}")
            else:
                lines.append(f"{stamp} {e['dir']} {e['interface']} {e['canId']} [{len(e['data'])}] "
                             + " ".join(e["data"]))
        return "\n".join(lines) or "(brak ramek)"


@app.get("/api/chat")
def chat_history():
    return jsonify(state.chat)


@app.post("/api/chat/clear")
def chat_clear():
    state.chat = []
    persist("chat.json", state.chat)
    return jsonify(ok=True)


chat_lock = threading.Lock()


@app.post("/api/chat")
def chat():
    message = str(request.get_json().get("message", "")).strip()
    if not message:
        raise ValueError("Pusta wiadomość")
    if not chat_lock.acquire(blocking=False):
        raise ValueError("Poprzednie pytanie jest jeszcze przetwarzane")
    try:
        mentioned = store.mentioned(message)
        if mentioned:
            set_projects(state.projects + mentioned)
        documents, used, cut = store.context(state.projects)
        history = "\n".join(f"{m['role']}: {m['text']}" for m in state.chat[-12:])
        others = [f for f in store.folders() if f not in state.projects]
        def build_prompt():
            snap = state.snapshot()
            return (f"{documents or '(brak plików)'}\n\n"
                  f"<projekty aktywne=\"{', '.join(state.projects)}\" nieaktywne=\"{', '.join(others)}\"/>\n"
                  f"<wyniki>\n{json.dumps(snap['rules'], ensure_ascii=False)}\n</wyniki>\n"
                  f"<modul magistrala=\"{state.module['bus']}\" tx_do_modulu=\"{state.module['tx']}\" "
                  f"rx_z_modulu=\"{state.module['rx']}\" wysylanie_automatyczne=\"{state.module['auto']}\"/>\n"
                  f"<ruch_can>\n{traffic_text()}\n</ruch_can>\n"
                  f"<historia>\n{history}\n</historia>\n\n"
                  f"Wiadomość użytkownika:\n{message}")
        rules, rejected, exchanges, pending, answer = [], [], [], [], {}
        for turn in range(MAX_ROUNDS):
            done = ""
            if exchanges:
                done = (f"\n\n<wykonane>\n{json.dumps(exchanges, ensure_ascii=False)}\n</wykonane>\n"
                        "Te ramki zostały już wysłane w ramach tej wiadomości. Nie powtarzaj ich bez potrzeby. "
                        "Jeśli nic więcej nie trzeba, zwróć pustą listę frames i odpowiedź końcową.")
            try:
                answer = ask(build_prompt() + done)
            except Exception as error:
                if not exchanges:
                    return jsonify(error=f"AI: {error}"), 502
                answer = {"reply": f"Ramki wysłane, ale AI przerwało: {error}"}
            fresh = []
            for raw in answer.get("rules", []):
                try:
                    fresh.append(clean_rule(raw))
                except (ValueError, TypeError) as error:
                    rejected.append(str(error))
            if fresh:
                state.set_rules(fresh)  # before sending, so the replies get decoded
                rules += fresh
            sent_now = 0
            for frame in answer.get("frames", []):
                if turn < MAX_ROUNDS - 1 and len(exchanges) < MAX_AUTO_FRAMES and may_auto_send(frame):
                    try:
                        exchanges.append(exchange(frame))
                        sent_now += 1
                    except ValueError as error:
                        rejected.append(f"Nie wysłano: {error}")
                else:
                    pending.append(frame)
            if not sent_now:
                break
        entry = {"role": "ai", "text": answer.get("reply", ""), "frames": pending,
                 "exchanges": exchanges, "rules": list(dict.fromkeys(r["name"] for r in rules)), "rejected": rejected, "files": used, "cut": cut}
        state.chat += [{"role": "user", "text": message}, entry]
        state.chat = state.chat[-100:]
        persist("chat.json", state.chat)
        return jsonify(entry)
    finally:
        chat_lock.release()


if __name__ == "__main__":
    threading.Thread(target=connect_bridge, daemon=True).start()
    print(f"CAN AI console: http://localhost:{PORT}  (kontener: {BRIDGE})")
    app.run(host="127.0.0.1", port=PORT, threaded=True)
