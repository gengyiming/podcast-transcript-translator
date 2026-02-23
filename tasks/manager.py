import hashlib
import json
import os
import threading
from datetime import datetime, timezone

from core.formatter import generate_bilingual_markdown
from core.parser import parse_transcript
from core.translator import create_client, translate_paragraphs
from config import UPLOAD_DIR, OUTPUT_DIR, PROGRESS_DIR, BATCH_SIZE, MAX_RETRIES, DEFAULT_PROVIDER


def generate_task_id(file_content: bytes) -> str:
    return hashlib.sha256(file_content).hexdigest()[:12]


def save_progress(task_id: str, progress: dict):
    """Atomically write progress to disk."""
    path = os.path.join(PROGRESS_DIR, f"{task_id}.json")
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(progress, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


# SSE message queues: task_id -> list of subscriber queues
_sse_queues: dict[str, list] = {}
_sse_lock = threading.Lock()


def broadcast_progress(task_id: str, message):
    """Send a progress update to all SSE subscribers."""
    with _sse_lock:
        for q in _sse_queues.get(task_id, []):
            q.put(message)


def subscribe_sse(task_id: str, q):
    with _sse_lock:
        _sse_queues.setdefault(task_id, []).append(q)


def unsubscribe_sse(task_id: str, q):
    with _sse_lock:
        if task_id in _sse_queues:
            try:
                _sse_queues[task_id].remove(q)
            except ValueError:
                pass


class TaskManager:
    def __init__(self):
        self._active_tasks: dict[str, dict] = {}
        self._lock = threading.Lock()
        for d in [UPLOAD_DIR, OUTPUT_DIR, PROGRESS_DIR]:
            os.makedirs(d, exist_ok=True)
        self._recover_interrupted_tasks()

    def _recover_interrupted_tasks(self):
        """Mark stale running tasks as interrupted on startup."""
        for fname in os.listdir(PROGRESS_DIR):
            if not fname.endswith(".json"):
                continue
            path = os.path.join(PROGRESS_DIR, fname)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    progress = json.load(f)
                if progress.get("status") in ("translating", "parsing"):
                    progress["status"] = "interrupted"
                    save_progress(progress["task_id"], progress)
            except (json.JSONDecodeError, KeyError):
                pass

    def create_task(self, filename: str, file_content: bytes, provider: str = DEFAULT_PROVIDER) -> str:
        task_id = generate_task_id(file_content)
        progress_path = os.path.join(PROGRESS_DIR, f"{task_id}.json")

        if os.path.exists(progress_path):
            return task_id

        upload_path = os.path.join(UPLOAD_DIR, f"{task_id}.txt")
        with open(upload_path, "wb") as f:
            f.write(file_content)

        progress = {
            "task_id": task_id,
            "filename": filename,
            "provider": provider,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "status": "created",
            "total_paragraphs": 0,
            "paragraphs": [],
            "translations": {},
            "error": None,
        }
        save_progress(task_id, progress)
        return task_id

    def start_task(self, task_id: str):
        with self._lock:
            if task_id in self._active_tasks:
                return
        cancel_event = threading.Event()
        thread = threading.Thread(
            target=self._run_task, args=(task_id, cancel_event), daemon=True
        )
        with self._lock:
            self._active_tasks[task_id] = {"thread": thread, "cancel": cancel_event}
        thread.start()

    def cancel_task(self, task_id: str):
        with self._lock:
            if task_id in self._active_tasks:
                self._active_tasks[task_id]["cancel"].set()

    def is_active(self, task_id: str) -> bool:
        with self._lock:
            return task_id in self._active_tasks

    def get_progress(self, task_id: str) -> dict | None:
        path = os.path.join(PROGRESS_DIR, f"{task_id}.json")
        if not os.path.exists(path):
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def list_tasks(self) -> list[dict]:
        tasks = []
        for fname in os.listdir(PROGRESS_DIR):
            if not fname.endswith(".json"):
                continue
            path = os.path.join(PROGRESS_DIR, fname)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    progress = json.load(f)
                tasks.append({
                    "task_id": progress["task_id"],
                    "filename": progress["filename"],
                    "status": progress["status"],
                    "created_at": progress["created_at"],
                    "total": progress["total_paragraphs"],
                    "completed": len(progress.get("translations", {})),
                })
            except (json.JSONDecodeError, KeyError):
                pass
        tasks.sort(key=lambda t: t["created_at"], reverse=True)
        return tasks

    def delete_task(self, task_id: str):
        """Remove a task's progress, upload, and output files."""
        for d, ext in [(PROGRESS_DIR, ".json"), (UPLOAD_DIR, ".txt"), (OUTPUT_DIR, ".md")]:
            path = os.path.join(d, f"{task_id}{ext}")
            if os.path.exists(path):
                os.remove(path)

    def _run_task(self, task_id: str, cancel_event: threading.Event):
        progress = self.get_progress(task_id)
        if not progress:
            return

        try:
            provider = progress.get("provider", DEFAULT_PROVIDER)
            client = create_client(provider)

            # Phase 1: Parse
            if not progress["paragraphs"]:
                progress["status"] = "parsing"
                save_progress(task_id, progress)
                broadcast_progress(task_id, {
                    "type": "progress", "message": "Parsing transcript...",
                    "completed": 0, "total": 0, "percent": 0,
                })

                upload_path = os.path.join(UPLOAD_DIR, f"{task_id}.txt")
                with open(upload_path, "r", encoding="utf-8") as f:
                    content = f.read()

                parsed = parse_transcript(content)
                if not parsed:
                    raise ValueError("Could not parse any paragraphs from this file.")

                progress["paragraphs"] = [
                    {"index": p.index, "speaker": p.speaker, "text": p.text}
                    for p in parsed
                ]
                progress["total_paragraphs"] = len(parsed)
                save_progress(task_id, progress)

            # Phase 2: Translate
            progress["status"] = "translating"
            save_progress(task_id, progress)

            existing = progress.get("translations", {})
            untranslated = [
                p for p in progress["paragraphs"]
                if str(p["index"]) not in existing
            ]

            if untranslated:
                total = progress["total_paragraphs"]

                def on_progress(msg):
                    completed = len(progress["translations"])
                    pct = int(completed / total * 100) if total > 0 else 0
                    broadcast_progress(task_id, {
                        "type": "progress",
                        "completed": completed,
                        "total": total,
                        "percent": pct,
                        "message": msg,
                    })

                def on_batch_done(batch_results: dict):
                    for idx, text in batch_results.items():
                        progress["translations"][str(idx)] = text
                    progress["updated_at"] = datetime.now(timezone.utc).isoformat()
                    save_progress(task_id, progress)

                translate_paragraphs(
                    client,
                    provider,
                    untranslated,
                    batch_size=BATCH_SIZE,
                    max_retries=MAX_RETRIES,
                    progress_callback=on_progress,
                    is_cancelled=cancel_event.is_set,
                    on_batch_complete=on_batch_done,
                )

            if cancel_event.is_set():
                progress["status"] = "interrupted"
                save_progress(task_id, progress)
                broadcast_progress(task_id, {"type": "cancelled"})
                return

            # Phase 3: Generate output
            title = os.path.splitext(progress["filename"])[0]
            output_path = os.path.join(OUTPUT_DIR, f"{task_id}.md")
            generate_bilingual_markdown(
                progress["paragraphs"], progress["translations"], output_path, title
            )

            progress["status"] = "completed"
            progress["updated_at"] = datetime.now(timezone.utc).isoformat()
            save_progress(task_id, progress)

            broadcast_progress(task_id, {
                "type": "complete",
                "download_url": f"/task/{task_id}/download",
            })

        except Exception as e:
            progress["status"] = "failed"
            progress["error"] = str(e)
            save_progress(task_id, progress)
            broadcast_progress(task_id, {"type": "error", "message": str(e)})

        finally:
            broadcast_progress(task_id, None)
            with self._lock:
                self._active_tasks.pop(task_id, None)
