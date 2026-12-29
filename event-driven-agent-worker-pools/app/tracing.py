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

"""OpenTelemetry tracing to Cloud Trace (enabled when ENABLE_TRACING=true).

What you get in Cloud Trace (Trace Explorer):
- One span per Pub/Sub message that a worker handles ("<role> task"), with
  job_id and task_id attributes.
- The ADK spans inside it: the agent run, every Gemini call (model, token
  counts), and every tool call. ADK emits these automatically when a global
  tracer provider is set.
- Pub/Sub publish and subscribe spans. The Pub/Sub client libraries propagate
  the trace context in message attributes, so a coordinator's publish and the
  specialist work it triggers can be linked across worker pools.

Log lines include the trace and span IDs, so Logs Explorer and Trace Explorer
link to each other.
"""

import contextlib
import os

ENABLED = os.environ.get("ENABLE_TRACING", "false").lower() == "true"
PROJECT = os.environ.get("PROJECT_ID", "")

_provider = None


def setup() -> None:
    """Configures the global tracer provider. Call before creating any clients."""
    global _provider
    if not ENABLED or _provider is not None:
        return
    from opentelemetry import trace
    from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    service = os.environ.get("OTEL_SERVICE_NAME") or f"agents-{os.environ.get('ROLE', 'worker')}"
    _provider = TracerProvider(resource=Resource.create({"service.name": service}))
    _provider.add_span_processor(BatchSpanProcessor(CloudTraceSpanExporter(project_id=PROJECT)))
    trace.set_tracer_provider(_provider)


def shutdown() -> None:
    """Flushes spans that haven't been exported yet (for example, on SIGTERM)."""
    if _provider is not None:
        _provider.shutdown()


def span(name: str, attributes: dict):
    """A span around one unit of work, or a no-op when tracing is disabled."""
    if not ENABLED:
        return contextlib.nullcontext()
    from opentelemetry import trace
    clean = {k: v for k, v in attributes.items() if v is not None}
    return trace.get_tracer("agent-worker-pools").start_as_current_span(name, attributes=clean)


def log_fields() -> dict:
    """Cloud Logging fields that link a log line to the current trace and span."""
    if not ENABLED:
        return {}
    from opentelemetry import trace
    ctx = trace.get_current_span().get_span_context()
    if not ctx.is_valid:
        return {}
    return {
        "logging.googleapis.com/trace": f"projects/{PROJECT}/traces/{ctx.trace_id:032x}",
        "logging.googleapis.com/spanId": f"{ctx.span_id:016x}",
        "logging.googleapis.com/trace_sampled": bool(ctx.trace_flags.sampled),
    }
