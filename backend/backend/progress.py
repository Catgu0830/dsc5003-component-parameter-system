"""Best-effort extraction progress updates for the task detail page."""
from __future__ import annotations

from .db import connect


def report(task, config, stage, current=0, total=0, message=None):
    """Persist a coarse stage without failing the extraction if SQLite is busy."""
    task_id = task["task_id"] if hasattr(task, "keys") else task.get("task_id")
    if not task_id:
        return
    db = connect(config["DATABASE"])
    try:
        with db:
            db.execute(
                "UPDATE extraction_task SET progress_stage=?,progress_current=?,"
                "progress_total=?,progress_message=? "
                "WHERE task_id=? AND status='processing'",
                (stage, max(0, int(current or 0)), max(0, int(total or 0)), message, task_id),
            )
    except Exception:
        pass
    finally:
        db.close()
