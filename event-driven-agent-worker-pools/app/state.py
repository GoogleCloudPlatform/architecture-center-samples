# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Task state in Firestore (use-case agnostic).

jobs/{job_id}
    use_case, source_uri, source_name,
    status (in_progress | assembling | done | awaiting_review | blocked | failed),
    total, completed, flagged, output_uri, created_at, updated_at
jobs/{job_id}/tasks/{task_id}
    input_uri (gs:// URI of the task's input in the work bucket; the input itself
    can be too large for a Firestore document), label (short name for reports),
    status (pending | worked | reviewed),
    result (dict, set by the specialist; {"failed": reason} if the task was
    dead-lettered), verdict, issues (set by the evaluator)

Every state change is conditional on the current status, so a redelivered
Pub/Sub message never applies the same step twice.
"""

import datetime
import os

from google.api_core import exceptions
from google.cloud import firestore

db = firestore.Client(database=os.environ.get("FIRESTORE_DATABASE", "(default)"))
JOBS = db.collection("jobs")
# With JOB_RETENTION_DAYS, every job and task gets an expire_at time, and a
# Firestore TTL policy (Terraform) deletes them after it. No cleanup code.
RETENTION_DAYS = os.environ.get("JOB_RETENTION_DAYS", "")


def _expiry() -> dict:
    if not RETENTION_DAYS:
        return {}
    expire_at = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=int(RETENTION_DAYS))
    return {"expire_at": expire_at}


def job_ref(job_id: str):
    return JOBS.document(job_id)


def task_ref(job_id: str, task_id: str):
    return job_ref(job_id).collection("tasks").document(task_id)


def get_job(job_id: str):
    snap = job_ref(job_id).get()
    return snap.to_dict() if snap.exists else None


def list_tasks(job_id: str) -> list:
    return [{"id": s.id, **s.to_dict()} for s in job_ref(job_id).collection("tasks").stream()]


def create_job(job_id: str, use_case: str, source_uri: str, source_name: str, tasks: list,
               omitted: int = 0) -> bool:
    """Creates the job and its tasks atomically. Returns False if the job already exists.

    Each task is {"id", "input_uri", "label"}: the input itself is in the work bucket (see
    pipeline._store_inputs), so the batch stays far below Firestore's limits. omitted is
    the number of planned tasks beyond the task limit, so the output can report them.
    """
    batch = db.batch()
    batch.create(job_ref(job_id), {
        "use_case": use_case,
        "source_uri": source_uri,
        "source_name": source_name,
        "status": "in_progress",
        "total": len(tasks),
        "omitted": omitted,
        "completed": 0,
        "flagged": 0,
        "created_at": firestore.SERVER_TIMESTAMP,
        "updated_at": firestore.SERVER_TIMESTAMP,
        **_expiry(),
    })
    for t in tasks:
        batch.set(task_ref(job_id, t["id"]), {
            "input_uri": t["input_uri"], "label": t.get("label", t["id"]),
            "status": "pending", **_expiry()})
    try:
        batch.commit()
        return True
    except exceptions.AlreadyExists:
        # Not the broader Conflict: it includes Aborted, which must be retried.
        return False


def _create_closed_job(job_id: str, use_case: str, source_uri: str, source_name: str,
                       status: str, details: dict) -> bool:
    try:
        job_ref(job_id).create({
            "use_case": use_case,
            "source_uri": source_uri,
            "source_name": source_name,
            "status": status,
            **details,
            **_expiry(),
            "total": 0,
            "completed": 0,
            "flagged": 0,
            "created_at": firestore.SERVER_TIMESTAMP,
            "updated_at": firestore.SERVER_TIMESTAMP,
        })
        return True
    except exceptions.AlreadyExists:
        return False


def create_blocked_job(job_id: str, use_case: str, source_uri: str, source_name: str,
                       reason: str, filters: list) -> bool:
    """Records a job whose document was blocked before any agent read it."""
    return _create_closed_job(job_id, use_case, source_uri, source_name, "blocked",
                              {"blocked_reason": reason, "blocked_filters": filters})


def create_failed_job(job_id: str, use_case: str, source_uri: str, source_name: str,
                      reason: str) -> bool:
    """Records a job that couldn't be planned (rejected upload or dead-lettered message)."""
    return _create_closed_job(job_id, use_case, source_uri, source_name, "failed",
                              {"failed_reason": reason})


def mark_job_failed(job_id: str, reason: str) -> None:
    """Closes a job that can't be assembled, so it doesn't look in progress forever."""
    job_ref(job_id).update({
        "status": "failed",
        "failed_reason": reason,
        "updated_at": firestore.SERVER_TIMESTAMP,
    })


def get_task(job_id: str, task_id: str):
    snap = task_ref(job_id, task_id).get()
    return snap.to_dict() if snap.exists else None


@firestore.transactional
def _save_result(tx, ref, result: dict) -> bool:
    snap = ref.get(transaction=tx)
    if not snap.exists or snap.get("status") != "pending":
        return False
    tx.update(ref, {"result": result, "status": "worked"})
    return True


def save_result(job_id: str, task_id: str, result: dict) -> bool:
    return _save_result(db.transaction(), task_ref(job_id, task_id), result)


@firestore.transactional
def _record_review(tx, jref, tref, review: dict):
    """Returns True if this call completed the job (caller must assemble it),
    False if recorded, and None if the task was already reviewed."""
    job = jref.get(transaction=tx)
    task = tref.get(transaction=tx)
    if not job.exists or not task.exists or task.get("status") == "reviewed":
        return None
    completed = job.get("completed") + 1
    flagged = job.get("flagged") + (0 if review["verdict"] == "approved" else 1)
    tx.update(tref, {**review, "status": "reviewed"})
    update = {"completed": completed, "flagged": flagged, "updated_at": firestore.SERVER_TIMESTAMP}
    finish = completed >= job.get("total") and job.get("status") == "in_progress"
    if finish:
        update["status"] = "assembling"
    tx.update(jref, update)
    return finish


def record_review(job_id: str, task_id: str, review: dict):
    return _record_review(db.transaction(), job_ref(job_id), task_ref(job_id, task_id), review)


def finish_job(job_id: str, output_uri: str, flagged: int) -> None:
    job_ref(job_id).update({
        "status": "awaiting_review" if flagged else "done",
        "output_uri": output_uri,
        "updated_at": firestore.SERVER_TIMESTAMP,
    })
