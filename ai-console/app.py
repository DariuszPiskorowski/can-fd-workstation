#!/usr/bin/env python3
"""Optional web version of the CAN AI console (http://localhost:8080). The native window is native.py."""
import json
import os
import time
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request

import core
from core import state, store
from decode import clean_rule
from store import MAX_FILE

HERE = Path(__file__).parent
PORT = int(os.environ.get("CAN_AI_PORT", "8080"))

app = Flask(__name__, static_folder=str(HERE / "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = MAX_FILE + 100_000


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


@app.errorhandler(RuntimeError)
def ai_failed(error):
    return jsonify(error=str(error)), 502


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
        seq, version, sent = 0, -1, -1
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
        core.set_projects([p for p in state.projects if p != body.get("folder")])
    return jsonify(ok=True)


@app.post("/api/projects")
def projects():
    core.set_projects(request.get_json()["projects"])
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
    core.reset()
    return jsonify(ok=True)


@app.post("/api/module")
def module_save():
    core.save_module(request.get_json())
    return jsonify(ok=True)


@app.post("/api/send")
def send():
    core.transmit(request.get_json())
    return jsonify(ok=True)


@app.get("/api/chat")
def chat_history():
    return jsonify(state.chat)


@app.post("/api/chat/clear")
def chat_clear():
    core.clear_chat()
    return jsonify(ok=True)


@app.post("/api/chat")
def chat():
    return jsonify(core.run_chat(request.get_json().get("message", "")))


if __name__ == "__main__":
    core.start()
    print(f"CAN AI console (web): http://localhost:{PORT}  (kontener: {core.BRIDGE})")
    app.run(host="127.0.0.1", port=PORT, threaded=True)
