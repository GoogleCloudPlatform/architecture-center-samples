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

"""Entrypoint for every agent worker pool.

One image runs all three roles (coordinator, specialist, evaluator); the ROLE
environment variable selects the handler, and USE_CASE selects the agents. A
worker pool instance has no HTTP endpoint: it streams messages from
its own Pub/Sub pull subscription. The client library extends the ack deadline
while an agent works (up to MAX_LEASE_SECONDS), so long agent runs don't cause
redelivery. FlowControl caps how many messages one instance works on at a time,
which is also the per-instance target that CREMA scales on.

On SIGTERM (for example, when CREMA scales the pool in), the worker nacks the
messages it's working on, so they're redelivered to another instance after the
retry backoff instead of after their lease expires, and stops pulling (see
inflight.py).

With ENABLE_TRACING=true, each message is a span in Cloud Trace that contains
the ADK agent, model, and tool spans (see tracing.py).
"""

import concurrent.futures
import json
import logging
import os
import signal
import sys

from google.cloud import pubsub_v1

import common
import tracing
from inflight import InFlight

tracing.setup()  # before any client is created, so ADK and Pub/Sub use it


class JsonFormatter(logging.Formatter):
    """Structured logs that Cloud Logging parses from stdout."""

    def format(self, record):
        entry = {
            "severity": record.levelname,
            "message": record.getMessage(),
            "role": os.environ.get("ROLE"),
            "logger": record.name,
            **tracing.log_fields(),
            **getattr(record, "json_fields", {}),
        }
        if record.exc_info:
            entry["stack_trace"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(JsonFormatter())
# force=True replaces any handler that an imported library installed, so every
# log line is single-line JSON (parsed by Cloud Logging into jsonPayload).
logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
# Keep library chatter (HTTP requests, ADK internals) out of the pipeline logs.
for noisy in ("httpx", "httpcore", "google_adk", "google_genai", "google.auth", "urllib3"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger("worker")

import pipeline  # noqa: E402  (after logging is configured)

ROLE = os.environ["ROLE"]
PROJECT = os.environ["PROJECT_ID"]
SUBSCRIPTION = os.environ["SUBSCRIPTION_ID"]
# Optional: the evaluator also pulls dead-lettered messages, so a task that failed
# every retry is recorded as failed and its job still completes (see
# pipeline.dead_letter).
DLQ_SUBSCRIPTION = os.environ.get("DLQ_SUBSCRIPTION_ID", "")
MAX_MESSAGES = int(os.environ.get("MAX_MESSAGES", "4"))
MAX_LEASE_SECONDS = int(os.environ.get("MAX_LEASE_SECONDS", "3600"))


in_flight = InFlight()


def make_callback(kind: str, handle):
    """Wraps a handler: tracing span, ack on success, nack (retry) on failure."""

    def callback(message):
        if not in_flight.add(message):
            return  # shutting down: nacked, so another instance takes it
        try:
            _process(kind, handle, message)
        finally:
            in_flight.remove(message)

    return callback


def _process(kind: str, handle, message) -> None:
    """Runs one message in a tracing span; acks on success, nacks on failure."""
    fields = {"message_id": message.message_id,
              "delivery_attempt": message.delivery_attempt}
    attributes = dict(message.attributes)
    ids = {}
    if ROLE != "coordinator" or kind == "dead letter":
        # Never raises: an exception outside the handler's try block below would
        # make the client library end the whole stream, not just fail this message.
        ids = common.message_ids(message.data)
    span_attributes = {
        "role": ROLE,
        "job_id": ids.get("job_id") or attributes.get("job_id"),
        "task_id": ids.get("task_id"),
        "object": attributes.get("objectId"),
        "message_id": message.message_id,
        "delivery_attempt": message.delivery_attempt,
    }
    with tracing.span(f"{ROLE} {kind}", span_attributes):
        try:
            handle(message.data, attributes)
            message.ack()
        except Exception:
            if in_flight.closing:
                # Already nacked on SIGTERM; the failure is the shutdown, not the task.
                log.warning(f"{kind} interrupted by shutdown", extra={"json_fields": fields})
                return
            log.exception(f"{kind} handler failed; nacking for retry", extra={"json_fields": {
                **fields, "job_id": span_attributes["job_id"],
                "task_id": span_attributes["task_id"]}})
            message.nack()


def wait_for_streams(futures: list, stop) -> bool:
    """Blocks until every stream ends. If one fails, stops the others. Returns True on failure.

    Waits on all the streams at once: the evaluator has two, and waiting on them
    in order would hide a failure of the second one while the first one runs.

    exception() is safe on a cancelled stream: unlike a standard future, a Pub/Sub
    streaming pull future returns None instead of raising CancelledError. Don't skip
    cancelled streams here: stop() cancels every stream, including the failed one.
    """
    concurrent.futures.wait(futures, return_when=concurrent.futures.FIRST_COMPLETED)
    if any(f.done() and f.exception() is not None for f in futures):
        stop()
    concurrent.futures.wait(futures)
    errors = [f.exception() for f in futures if f.exception() is not None]
    for exc in errors:
        log.error("subscription stream failed", exc_info=exc)
    return bool(errors)


def main() -> None:
    subscriber = pubsub_v1.SubscriberClient(
        subscriber_options=pubsub_v1.types.SubscriberOptions(
            enable_open_telemetry_tracing=tracing.ENABLED))
    flow = pubsub_v1.types.FlowControl(
        max_messages=MAX_MESSAGES, max_lease_duration=MAX_LEASE_SECONDS)

    streams = [(SUBSCRIPTION, make_callback("task", pipeline.HANDLERS[ROLE]))]
    if DLQ_SUBSCRIPTION:
        streams.append((DLQ_SUBSCRIPTION, make_callback("dead letter", pipeline.dead_letter)))
    futures = []
    for sub, callback in streams:
        path = subscriber.subscription_path(PROJECT, sub)
        futures.append(subscriber.subscribe(path, callback=callback, flow_control=flow))
        log.info("worker started", extra={"json_fields": {
            "subscription": path, "max_messages": MAX_MESSAGES}})

    def stop(*_):
        # Nack first, so no message waits for its lease to expire, then stop pulling.
        # Order matters: cancelling first would stop lease extension without
        # releasing the messages that are still being worked on.
        released = in_flight.release()
        for f in futures:
            f.cancel()
        log.info("shutting down", extra={"json_fields": {"released_messages": released}})

    # Cloud Run sends SIGTERM before it stops an instance (for example, on scale-in),
    # then SIGKILL 10 seconds later, possibly in the middle of a task. Nack the
    # messages in progress so Pub/Sub redelivers them to another instance soon,
    # and stop pulling. See inflight.py.
    signal.signal(signal.SIGTERM, stop)
    with subscriber:
        failed = wait_for_streams(futures, stop)
    tracing.shutdown()
    log.info("worker stopped")
    if failed:
        sys.exit(1)  # report the failure to Cloud Run instead of a clean exit


if __name__ == "__main__":
    main()
