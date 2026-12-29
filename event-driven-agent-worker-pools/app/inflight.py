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

"""Tracks the messages an instance is working on, so it can release them on shutdown.

Cloud Run sends SIGTERM before it stops a worker pool instance, for example on
scale-in, and sends SIGKILL 10 seconds later. Cloud Run can't tell busy
instances from idle ones, so it can stop an instance in the middle of a task
that takes minutes. Without this tracker, the client library only nacks the
messages that haven't started yet. The messages being worked on stop getting
lease extensions, and Pub/Sub redelivers them only after their ack deadline
expires, which can take several minutes.

On SIGTERM, release() nacks every message in progress. Pub/Sub then
redelivers it to another instance after the subscription's retry backoff
(at least retry_minimum_backoff, 10 seconds by default) instead of after the
lease expires. The work on this instance is lost and is redone. That's safe
because results are written to Firestore with conditional transactions: if
the handler still finishes before SIGKILL, the redelivered message finds the
task already done and does nothing.

Every redelivery counts toward the dead-letter policy's max_delivery_attempts,
so set that limit high enough that tasks interrupted by scale-in aren't
dead-lettered (see variables.tf).

No Google Cloud imports, so this module is unit tested.
"""

import threading


class InFlight:
    def __init__(self):
        self._lock = threading.Lock()
        self._messages = {}
        self._closing = False

    def add(self, message) -> bool:
        """Starts tracking a message. Returns False (and nacks it) when shutting down."""
        with self._lock:
            if not self._closing:
                self._messages[message.message_id] = message
                return True
        message.nack()
        return False

    def remove(self, message) -> None:
        with self._lock:
            self._messages.pop(message.message_id, None)

    @property
    def closing(self) -> bool:
        return self._closing

    def release(self) -> int:
        """Stops accepting messages and nacks every message in progress. Returns the count."""
        with self._lock:
            self._closing = True
            messages = list(self._messages.values())
            self._messages.clear()
        for message in messages:
            message.nack()
        return len(messages)
