import json
import logging
import os
import queue

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s: %(message)s")

# Load .env file if it exists
def _load_env():
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, _, value = line.partition("=")
                    key, value = key.strip(), value.strip().strip('"').strip("'")
                    if value and not os.environ.get(key):
                        os.environ[key] = value

_load_env()

from flask import (
    Flask, flash, redirect, render_template, request,
    Response, send_file, stream_with_context, url_for,
)

import config
from tasks.manager import (
    TaskManager, broadcast_progress, subscribe_sse, unsubscribe_sse,
)

app = Flask(__name__)
app.secret_key = config.SECRET_KEY
app.config["MAX_CONTENT_LENGTH"] = config.MAX_CONTENT_LENGTH

task_manager = TaskManager()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/upload", methods=["POST"])
def upload():
    file = request.files.get("transcript")
    if not file or not file.filename:
        flash("请选择一个文件 / No file selected", "error")
        return redirect(url_for("index"))

    if not file.filename.lower().endswith(".txt"):
        flash("仅支持 .txt 文件 / Only .txt files supported", "error")
        return redirect(url_for("index"))

    content = file.read()
    if len(content) == 0:
        flash("文件为空 / File is empty", "error")
        return redirect(url_for("index"))

    # Try utf-8, fall back to latin-1
    try:
        content.decode("utf-8")
    except UnicodeDecodeError:
        try:
            content.decode("latin-1")
        except UnicodeDecodeError:
            flash("无法读取文件编码 / Cannot decode file", "error")
            return redirect(url_for("index"))

    provider = request.form.get("provider", config.DEFAULT_PROVIDER)
    if provider not in ("openai", "anthropic"):
        provider = config.DEFAULT_PROVIDER

    task_id = task_manager.create_task(file.filename, content, provider=provider)
    task_manager.start_task(task_id)
    return redirect(url_for("task_page", task_id=task_id))


@app.route("/task/<task_id>")
def task_page(task_id):
    progress = task_manager.get_progress(task_id)
    if not progress:
        flash("任务不存在 / Task not found", "error")
        return redirect(url_for("index"))
    return render_template("task.html", task=progress, is_active=task_manager.is_active(task_id))


@app.route("/task/<task_id>/stream")
def task_stream(task_id):
    q: queue.Queue = queue.Queue()
    subscribe_sse(task_id, q)

    def generate():
        try:
            while True:
                try:
                    msg = q.get(timeout=30)
                    if msg is None:
                        break
                    yield f"data: {json.dumps(msg, ensure_ascii=False)}\n\n"
                except queue.Empty:
                    yield ": heartbeat\n\n"
        finally:
            unsubscribe_sse(task_id, q)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/task/<task_id>/resume", methods=["POST"])
def resume_task(task_id):
    progress = task_manager.get_progress(task_id)
    if not progress:
        flash("任务不存在 / Task not found", "error")
        return redirect(url_for("index"))
    task_manager.start_task(task_id)
    return redirect(url_for("task_page", task_id=task_id))


@app.route("/task/<task_id>/cancel", methods=["POST"])
def cancel_task(task_id):
    task_manager.cancel_task(task_id)
    return redirect(url_for("task_page", task_id=task_id))


@app.route("/task/<task_id>/download")
def download_task(task_id):
    progress = task_manager.get_progress(task_id)
    if not progress or progress["status"] != "completed":
        flash("文件未就绪 / File not ready", "error")
        return redirect(url_for("task_page", task_id=task_id))

    output_path = os.path.join(config.OUTPUT_DIR, f"{task_id}.md")
    if not os.path.exists(output_path):
        flash("输出文件不存在 / Output file missing", "error")
        return redirect(url_for("task_page", task_id=task_id))

    download_name = os.path.splitext(progress["filename"])[0] + "_bilingual.md"
    return send_file(output_path, as_attachment=True, download_name=download_name)


@app.route("/task/<task_id>/delete", methods=["POST"])
def delete_task(task_id):
    if task_manager.is_active(task_id):
        task_manager.cancel_task(task_id)
    task_manager.delete_task(task_id)
    flash("任务已删除 / Task deleted", "info")
    return redirect(url_for("history"))


@app.route("/history")
def history():
    tasks = task_manager.list_tasks()
    return render_template("history.html", tasks=tasks)


if __name__ == "__main__":
    app.run(debug=True, port=5000, threaded=True)
