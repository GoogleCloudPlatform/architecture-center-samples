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

"""Use-case-agnostic helpers with no Google Cloud dependencies (unit tested)."""

import hashlib
import json
from typing import NamedTuple, Optional


class RejectedUploadError(ValueError):
    """An upload that can't be processed, however often it's retried."""


class Intake(NamedTuple):
    """The object that one job reads, pinned to a generation."""
    bucket: str
    name: str
    generation: str


def split_gs_uri(uri: str) -> tuple:
    """Splits gs://BUCKET/NAME into (bucket, name). The name is empty for a bucket's root."""
    bucket, _, name = uri.removeprefix("gs://").partition("/")
    return bucket, name


def parse_intake(data: bytes, attrs: dict) -> Optional[Intake]:
    """Parses an intake-topic message into the object to process.

    Two formats are accepted:
      * A Cloud Storage Pub/Sub notification: the object is in the attributes
        (bucketId, objectId, objectGeneration).
      * A job message, for any other source (for example, an application or
        Cloud Scheduler):
        a JSON body {"source_uri": "gs://BUCKET/OBJECT", "generation": "123"}.
        The generation pins the job to one version of the object and makes the
        job ID deterministic, so a redelivered message maps to the same job.

    Returns None for a Cloud Storage notification that isn't a new object (there's
    nothing to do). Raises ValueError for any other message, so the caller can log
    it instead of dropping it silently.
    """
    if "eventType" in attrs:
        if attrs["eventType"] != "OBJECT_FINALIZE":
            return None
        try:
            return Intake(attrs["bucketId"], attrs["objectId"], attrs["objectGeneration"])
        except KeyError as exc:
            raise ValueError(f"Cloud Storage notification without {exc.args[0]}") from None

    try:
        body = json.loads(data or b"null")
    except ValueError:
        raise ValueError("body isn't JSON") from None
    if not isinstance(body, dict):
        raise ValueError("body isn't a JSON object")
    uri, generation = body.get("source_uri"), body.get("generation")
    if not isinstance(uri, str) or not uri.startswith("gs://"):
        raise ValueError("source_uri must be gs://BUCKET/OBJECT")
    bucket, name = split_gs_uri(uri)
    if not bucket or not name:
        raise ValueError("source_uri must be gs://BUCKET/OBJECT")
    generation = str(generation) if isinstance(generation, (str, int)) else ""
    if not generation.isdigit():
        raise ValueError("generation must be the object's generation number")
    return Intake(bucket, name, generation)


def message_ids(data: bytes) -> dict:
    """The job_id and task_id in a message between agents, or {} if it's malformed. Never raises."""
    try:
        body = json.loads(data or b"null")
    except ValueError:
        return {}
    if not isinstance(body, dict):
        return {}
    return {k: body[k] for k in ("job_id", "task_id") if isinstance(body.get(k), str)}


def job_id(bucket: str, name: str, generation: str) -> str:
    """Deterministic job ID, so a redelivered upload event maps to the same job."""
    return hashlib.sha1(f"{bucket}/{name}#{generation}".encode()).hexdigest()[:20]


def task_id(index: int) -> str:
    return f"t{index:03d}"
