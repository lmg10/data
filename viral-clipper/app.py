"""
Viral Clipper – Flask web app.

Routes:
  GET  /                    Serve the UI
  POST /process             Start a background clip job, returns {task_id}
  GET  /status/<task_id>    Poll job status / results
  GET  /clips/<filename>    Download / stream a clip
"""

import threading
import uuid
import os
from pathlib import Path

from flask import Flask, request, jsonify, render_template, send_from_directory
from viral_detector import process_video

app = Flask(__name__)

CLIPS_DIR = Path(__file__).parent / "clips"
CLIPS_DIR.mkdir(exist_ok=True)

# In-memory task store  {task_id: {...}}
tasks: dict = {}
tasks_lock = threading.Lock()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/process", methods=["POST"])
def process():
    data = request.get_json(force=True)
    url = (data.get("url") or "").strip()
    if not url:
        return jsonify({"error": "Missing YouTube URL"}), 400

    n_clips = max(1, min(int(data.get("n_clips", 5)), 10))
    clip_duration = max(10, min(float(data.get("clip_duration", 30)), 120))

    task_id = str(uuid.uuid4())
    with tasks_lock:
        tasks[task_id] = {
            "status": "Initialising…",
            "progress": 0,
            "clips": [],
            "error": None,
            "done": False,
        }

    thread = threading.Thread(
        target=_run_task,
        args=(task_id, url, n_clips, clip_duration),
        daemon=True,
    )
    thread.start()

    return jsonify({"task_id": task_id})


@app.route("/status/<task_id>")
def status(task_id):
    with tasks_lock:
        task = tasks.get(task_id)
    if task is None:
        return jsonify({"error": "Unknown task"}), 404
    return jsonify(task)


@app.route("/clips/<path:filename>")
def serve_clip(filename):
    return send_from_directory(str(CLIPS_DIR), filename, as_attachment=False)


# ---------------------------------------------------------------------------
# Background worker
# ---------------------------------------------------------------------------

def _progress(task_id, pct, msg):
    with tasks_lock:
        if task_id in tasks:
            tasks[task_id]["progress"] = pct
            tasks[task_id]["status"] = msg


def _run_task(task_id, url, n_clips, clip_duration):
    try:
        clips = process_video(
            url,
            n_clips=n_clips,
            clip_duration=clip_duration,
            progress_cb=lambda pct, msg: _progress(task_id, pct, msg),
        )
        with tasks_lock:
            tasks[task_id]["clips"] = clips
            tasks[task_id]["done"] = True
            tasks[task_id]["status"] = "done"
            tasks[task_id]["progress"] = 100
    except Exception as exc:
        with tasks_lock:
            tasks[task_id]["error"] = str(exc)
            tasks[task_id]["done"] = True
            tasks[task_id]["status"] = "error"


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
