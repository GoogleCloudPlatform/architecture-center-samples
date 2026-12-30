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

"""The event-driven multi-agent pipeline (use-case agnostic).

coordinator  <prefix>-intake  -> use_case.plan()   -> <prefix>-tasks  (one message per task)
specialist   <prefix>-tasks   -> use_case.work()   -> <prefix>-review
evaluator    <prefix>-review  -> use_case.review() -> when every task is reviewed,
                                                     use_case.render() -> outbox bucket

The use case (USE_CASE env var, a package under usecases/) supplies the agents
and prompts; this module supplies fan-out, fan-in, idempotency, and hand-offs.

A handler returns normally to ack. Any exception nacks the message, so Pub/Sub
retries it with backoff and eventually forwards it to the dead-letter topic.
dead_letter() (run by the evaluator workers) then records the task as failed and
flagged for people, so the job still completes instead of waiting forever.
"""

import json
import logging
import os
import pathlib

from google.api_core import exceptions
from google.cloud import pubsub_v1, storage

import common
import model_armor
import state
import usecases

log = logging.getLogger("worker")

PROJECT = os.environ["PROJECT_ID"]
TASKS_TOPIC = os.environ.get("TASKS_TOPIC", "")
REVIEW_TOPIC = os.environ.get("REVIEW_TOPIC", "")
OUTBOX_BUCKET = os.environ.get("OUTBOX_BUCKET", "")
WORK_BUCKET = os.environ.get("WORK_BUCKET", "")
MAX_TASKS = int(os.environ.get("MAX_TASKS", "40"))

use_case = usecases.load(os.environ.get("USE_CASE", "contract_review"))
use_case.warmup(os.environ.get("ROLE", ""))
publisher = pubsub_v1.PublisherClient(
    publisher_options=pubsub_v1.types.PublisherOptions(
        enable_open_telemetry_tracing=os.environ.get("ENABLE_TRACING", "false").lower() == "true"))
gcs = storage.Client()


def _publish(topic: str, job_id: str, task_id: str) -> None:
    path = publisher.topic_path(PROJECT, topic)
    data = json.dumps({"job_id": job_id, "task_id": task_id}).encode()
    publisher.publish(path, data, job_id=job_id).result()


def _event(msg: str, **fields) -> None:
    log.info(msg, extra={"json_fields": fields})


# ---------------------------------------------------------------------------
# Task inputs (claim check). A task's input can be large, such as the full text
# of one contract, but a Firestore document is limited to 1 MiB and a batch
# write to 10 MiB. The coordinator writes each input to the work bucket, and
# Firestore stores only its URI, so state stays small however large the inputs.
# ---------------------------------------------------------------------------
def _store_inputs(job_id: str, inputs: list) -> list:
    """Writes each input to the work bucket. Returns [{"id", "input_uri", "label"}] for state.create_job.

    The label is a short, human-readable name for the task (for example, the
    contract's file name), kept in Firestore so the report can be assembled
    without downloading every input again.
    """
    label = getattr(use_case, "label", None)  # optional use case hook
    bucket = gcs.bucket(WORK_BUCKET)
    tasks = []
    for i, task_input in enumerate(inputs):
        tid = common.task_id(i + 1)
        name = f"{job_id}/{tid}.json"
        try:
            # Write once: on redelivery, keep the input that an earlier attempt wrote.
            bucket.blob(name).upload_from_string(
                json.dumps(task_input), content_type="application/json", if_generation_match=0)
        except exceptions.PreconditionFailed:
            pass
        tasks.append({"id": tid, "input_uri": f"gs://{WORK_BUCKET}/{name}",
                      "label": str(label(task_input))[:200] if label else tid})
    return tasks


def _load_input(task: dict) -> dict:
    """Returns a task's input from the work bucket."""
    bucket, name = common.split_gs_uri(task["input_uri"])
    return json.loads(gcs.bucket(bucket).blob(name).download_as_bytes())


# ---------------------------------------------------------------------------
# Coordinator: plan the job and fan out one task per unit of work.
# ---------------------------------------------------------------------------
def _intake(data: bytes, attrs: dict):
    """Returns the object for an intake message, or None if there's nothing to do.

    A message in an unknown format is logged as an error and acknowledged: retrying
    can't fix it. Translate other events into the job message format (see
    common.parse_intake) before they reach the intake topic.
    """
    try:
        return common.parse_intake(data, attrs)
    except ValueError as exc:
        log.error("rejected intake message", extra={"json_fields": {
            "reason": str(exc), "attributes": sorted(attrs), "size": len(data or b"")}})
        return None


def _plan(job_id: str, content: bytes, mime: str, name: str, source_uri: str, source_name: str):
    """Screens an upload and returns its task inputs, or None if Model Armor blocked it."""
    # Screen the untrusted document before any agent reads it. Model Armor's
    # inline Agent Platform integration doesn't screen documents such as PDFs.
    # A use case can split an upload into the documents to screen (for example,
    # each file in a ZIP archive); by default the upload itself is screened.
    if model_armor.enabled():
        split = getattr(use_case, "screening_documents", None)
        documents = split(content, mime, name) if split else [(content, mime)]
        for doc_bytes, doc_mime in documents:
            screening = model_armor.screen_document(doc_bytes, doc_mime)
            if screening["blocked"]:
                state.create_blocked_job(job_id, use_case.NAME, source_uri, source_name,
                                         "Model Armor blocked the document", screening["filters"])
                _event("document blocked by Model Armor", job_id=job_id,
                       filters=screening["filters"])
                return None

    try:
        return use_case.plan(content, mime, name)
    except Exception as exc:
        if not model_armor.is_block_error(exc):
            raise
        state.create_blocked_job(job_id, use_case.NAME, source_uri, source_name,
                                 "Model Armor blocked the planning call", [])
        _event("planning blocked by Model Armor", job_id=job_id)
        return None


def coordinator(data: bytes, attrs: dict) -> None:
    """Plans a job from one upload and publishes one message per task.

    Steps: read the upload, screen it with Model Armor, ask the use case for the
    tasks, write each task's input to the work bucket, create the job and its
    tasks in Firestore, and publish the pending tasks.

    Safe to redeliver: the job ID is derived from the object and its generation,
    the job is created only if it doesn't exist, and only pending tasks are
    published again.
    """
    intake = _intake(data, attrs)
    if intake is None:
        return
    bucket, name, generation = intake
    mime = use_case.SUPPORTED_TYPES.get(pathlib.Path(name).suffix.lower())
    if mime is None:
        _event("skipping unsupported file", object=name)
        return

    job_id = common.job_id(bucket, name, generation)
    source_uri, source_name = f"gs://{bucket}/{name}", pathlib.Path(name).name
    job = state.get_job(job_id)
    if job is not None and job.get("status") in ("blocked", "failed"):
        return
    if job is None:
        content = gcs.bucket(bucket).blob(name, generation=int(generation)).download_as_bytes()

        try:
            inputs = _plan(job_id, content, mime, name, source_uri, source_name)
        except common.RejectedUploadError as exc:
            # Retrying can't fix the upload, so close the job now.
            state.create_failed_job(job_id, use_case.NAME, source_uri, source_name, str(exc))
            log.error("upload rejected", extra={"json_fields": {
                "job_id": job_id, "object": name, "reason": str(exc)}})
            return
        if inputs is None:
            return
        if not inputs:
            raise ValueError(f"no tasks planned for gs://{bucket}/{name}")
        omitted = max(0, len(inputs) - MAX_TASKS)
        if omitted:
            # Fan-out cap (a cost guardrail). The extra units of work, such as contracts
            # beyond the cap, aren't reviewed, so log it and let the output report it.
            log.warning("plan exceeds max tasks; extra tasks dropped", extra={"json_fields": {
                "job_id": job_id, "planned": len(inputs), "max_tasks": MAX_TASKS}})
            inputs = inputs[:MAX_TASKS]
        tasks = _store_inputs(job_id, inputs)
        created = state.create_job(job_id, use_case.NAME, source_uri, source_name, tasks,
                                   omitted=omitted)
        _event("job created" if created else "job already existed", job_id=job_id,
               use_case=use_case.NAME, tasks=len(tasks))

    # Fan out every task that's still pending. On redelivery this republishes only
    # unfinished tasks; the specialist ignores duplicates.
    pending = [t for t in state.list_tasks(job_id) if t.get("status") == "pending"]
    for t in pending:
        _publish(TASKS_TOPIC, job_id, t["id"])
    _event("tasks published", job_id=job_id, published=len(pending))


# ---------------------------------------------------------------------------
# Specialist: do one task.
# ---------------------------------------------------------------------------
def specialist(data: bytes, attrs: dict) -> None:
    """Does one task with the use case's agent and hands the result to review.

    Safe to redeliver: the agent runs only while the task is pending, and the
    result is saved only if the task is still pending (a transaction), so a
    duplicate delivery never overwrites a result. A worked task is handed off
    again, in case an earlier delivery saved the result but failed to publish.
    """
    msg = json.loads(data)
    job_id, tid = msg["job_id"], msg["task_id"]
    task = state.get_task(job_id, tid)
    if task is None:
        raise ValueError(f"unknown task {job_id}/{tid}")
    if task["status"] == "pending":
        try:
            result = use_case.work(_load_input(task))
        except Exception as exc:
            if not model_armor.is_block_error(exc):
                raise
            # Don't retry a blocked request: record it, and let the evaluator flag it.
            result = {"blocked": "Model Armor blocked this task's model call"}
            _event("task blocked by Model Armor", job_id=job_id, task_id=tid)
        if state.save_result(job_id, tid, result):
            _event("task completed", job_id=job_id, task_id=tid, **use_case.summarize(result))
    elif task["status"] == "reviewed":
        return
    # Worked (now, or by an earlier delivery whose publish may have failed): hand off.
    _publish(REVIEW_TOPIC, job_id, tid)


# ---------------------------------------------------------------------------
# Evaluator: review one task; the reviewer of the last task assembles the job.
# ---------------------------------------------------------------------------
def evaluator(data: bytes, attrs: dict) -> None:
    """Reviews one task's result; the evaluator that reviews a job's last task assembles it.

    The review and the job's reviewed-task count are updated in one transaction
    (state.record_review), so exactly one evaluator sees the count reach the
    total and assembles the output, even when the last tasks finish at once.
    """
    msg = json.loads(data)
    job_id, tid = msg["job_id"], msg["task_id"]
    task = state.get_task(job_id, tid)
    if task is None:
        return
    if task["status"] == "reviewed":
        # Redelivery after a failed assembly: the job is stuck in "assembling".
        job = state.get_job(job_id)
        if job and job.get("status") == "assembling":
            assemble(job_id)
        return
    if task["status"] != "worked":
        raise ValueError(f"task {job_id}/{tid} hasn't been worked yet")

    # Never send an empty result to the review: with no findings to check, the code
    # checks pass, so the model alone could approve a contract nobody reviewed.
    result = task.get("result") or {"failed": "The specialist agent saved no result."}
    if result.get("blocked") or result.get("failed"):
        review = {"verdict": "needs_review", "issues": [result.get("blocked") or result["failed"]]}
    else:
        try:
            review = use_case.review(_load_input(task), result)
        except Exception as exc:
            if not model_armor.is_block_error(exc):
                raise
            review = {"verdict": "needs_review", "issues": ["Model Armor blocked the review call"]}
    finished = state.record_review(job_id, tid, review)
    _event("task reviewed", job_id=job_id, task_id=tid, verdict=review["verdict"])
    if finished:
        assemble(job_id)


def assemble(job_id: str) -> None:
    """Writes the job's output to the outbox and closes the job.

    Safe to repeat: the output name is derived from the job, so a retry after a
    failure overwrites the same file instead of creating a second one.
    """
    job = {"id": job_id, **state.get_job(job_id)}
    # Tasks carry their label, result, and verdict from Firestore. The inputs
    # aren't downloaded: the report doesn't need the full source documents.
    tasks = sorted(state.list_tasks(job_id), key=lambda t: t["id"])
    body = use_case.render(job, tasks)
    name = f"{pathlib.Path(job['source_name']).stem}-{job_id[:8]}-{use_case.OUTPUT_SUFFIX}"
    gcs.bucket(OUTBOX_BUCKET).blob(name).upload_from_string(body, content_type="text/markdown")
    uri = f"gs://{OUTBOX_BUCKET}/{name}"
    state.finish_job(job_id, uri, job["flagged"])
    _event("result assembled", job_id=job_id, output_uri=uri, flagged=job["flagged"])


# ---------------------------------------------------------------------------
# Dead letters: a message failed every delivery attempt. Close the loop so the
# job completes, with the failed task flagged for people, instead of waiting
# forever for a review that never arrives.
# ---------------------------------------------------------------------------
DLQ_SOURCE = "CloudPubSubDeadLetterSourceSubscription"
DLQ_ATTEMPTS = "CloudPubSubDeadLetterSourceDeliveryCount"


def dead_letter(data: bytes, attrs: dict) -> None:
    source = attrs.get(DLQ_SOURCE, "")
    role = source.rsplit("-", 1)[-1]
    reason = (f"Not completed: the {role or 'unknown'} agent failed "
              f"{attrs.get(DLQ_ATTEMPTS, 'several')} delivery attempts. Check the logs and rerun.")

    if role in ("specialist", "evaluator"):
        ids = common.message_ids(data)
        if not ids.get("job_id") or not ids.get("task_id"):
            # Retrying can't fix a malformed message, and this subscription has no
            # dead-letter topic of its own. Log it and acknowledge it. The
            # <prefix>-dlq subscription keeps a copy for inspection.
            log.error("rejected malformed dead letter", extra={"json_fields": {
                "source_subscription": source, "size": len(data or b"")}})
            return
        _fail_task(ids["job_id"], ids["task_id"], reason)
    elif role == "coordinator":
        intake = _intake(data, attrs)
        if intake is None:
            return
        bucket, name, generation = intake
        job_id = common.job_id(bucket, name, generation)
        job = state.get_job(job_id)
        if job is None:
            # Planning never succeeded: record the failure so it's visible.
            state.create_failed_job(job_id, use_case.NAME, f"gs://{bucket}/{name}",
                                    pathlib.Path(name).name, reason)
        elif job.get("status") == "in_progress":
            # The job was created but its tasks weren't all handed off.
            for t in state.list_tasks(job_id):
                if t.get("status") != "reviewed":
                    _fail_task(job_id, t["id"], reason)
    else:
        log.warning("dead letter from an unknown subscription", extra={"json_fields": {
            "source_subscription": source}})
        return
    _event("dead letter handled", source_subscription=source, role=role)


def _fail_task(job_id: str, tid: str, reason: str) -> None:
    """Records the task as failed and reviewed (needs_review); assembles if it was the last one."""
    if state.get_task(job_id, tid) is None:
        return
    if state.save_result(job_id, tid, {"failed": reason}):
        _event("task failed", job_id=job_id, task_id=tid)
    finished = state.record_review(job_id, tid, {"verdict": "needs_review", "issues": [reason]})
    if finished is None:
        job = state.get_job(job_id) or {}
        finished = job.get("status") == "assembling"
    if finished:
        try:
            assemble(job_id)
        except Exception as exc:
            log.exception("assembly failed after a dead letter", extra={"json_fields": {"job_id": job_id}})
            state.mark_job_failed(job_id, f"Assembly failed: {exc}")


HANDLERS = {"coordinator": coordinator, "specialist": specialist, "evaluator": evaluator}
