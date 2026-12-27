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

# ---------------------------------------------------------------------------
# Topics: intake (upload events) -> tasks -> review, plus a dead-letter topic.
# ---------------------------------------------------------------------------
resource "google_pubsub_topic" "topic" {
  for_each   = toset(["intake", "tasks", "review", "dlq"])
  project    = var.project_id
  name       = "${var.name_prefix}-${each.key}"
  labels     = var.labels
  depends_on = [google_project_service.apis]
}

# One pull subscription per agent. Worker pools pull; there's no push endpoint.
resource "google_pubsub_subscription" "agent" {
  for_each = local.agent_io
  project  = var.project_id
  name     = "${var.name_prefix}-${each.key}"
  topic    = google_pubsub_topic.topic[each.value.consumes].id
  labels   = var.labels

  ack_deadline_seconds       = var.ack_deadline_seconds
  message_retention_duration = var.message_retention_duration

  retry_policy {
    minimum_backoff = var.retry_minimum_backoff
    maximum_backoff = var.retry_maximum_backoff
  }

  dead_letter_policy {
    dead_letter_topic     = google_pubsub_topic.topic["dlq"].id
    max_delivery_attempts = var.max_delivery_attempts
  }

  expiration_policy {
    ttl = ""
  }
}

# Keep dead letters for inspection: gcloud pubsub subscriptions pull <prefix>-dlq --auto-ack
resource "google_pubsub_subscription" "dlq" {
  project                    = var.project_id
  name                       = "${var.name_prefix}-dlq"
  topic                      = google_pubsub_topic.topic["dlq"].id
  labels                     = var.labels
  message_retention_duration = var.dlq_retention_duration
  expiration_policy {
    ttl = ""
  }
}

# The evaluator workers consume dead letters through this subscription and close
# the loop: the failed task is recorded as failed and flagged for people, and the
# job completes (app/pipeline.py: dead_letter). The <prefix>-dlq subscription
# above keeps a copy of every dead letter for inspection.
resource "google_pubsub_subscription" "dlq_handler" {
  count                      = var.handle_dead_letters ? 1 : 0
  project                    = var.project_id
  name                       = "${var.name_prefix}-dlq-handler"
  topic                      = google_pubsub_topic.topic["dlq"].id
  labels                     = var.labels
  ack_deadline_seconds       = var.ack_deadline_seconds
  message_retention_duration = var.dlq_retention_duration

  retry_policy {
    minimum_backoff = var.retry_minimum_backoff
    maximum_backoff = var.retry_maximum_backoff
  }

  expiration_policy {
    ttl = ""
  }
}

resource "google_pubsub_subscription_iam_member" "dlq_handler_subscriber" {
  count        = var.handle_dead_letters ? 1 : 0
  project      = var.project_id
  subscription = google_pubsub_subscription.dlq_handler[0].name
  role         = "roles/pubsub.subscriber"
  member       = "serviceAccount:${google_service_account.agent["evaluator"].email}"
}

# Each agent subscribes to its own subscription...
resource "google_pubsub_subscription_iam_member" "agent_subscriber" {
  for_each     = local.agent_io
  project      = var.project_id
  subscription = google_pubsub_subscription.agent[each.key].name
  role         = "roles/pubsub.subscriber"
  member       = "serviceAccount:${google_service_account.agent[each.key].email}"
}

# ...and publishes only to the next topic in the chain.
resource "google_pubsub_topic_iam_member" "agent_publisher" {
  for_each = { for k, v in local.agent_io : k => v if v.publishes != null }
  project  = var.project_id
  topic    = google_pubsub_topic.topic[each.value.publishes].name
  role     = "roles/pubsub.publisher"
  member   = "serviceAccount:${google_service_account.agent[each.key].email}"
}

# The Pub/Sub service agent forwards failed messages to the dead-letter topic.
resource "google_pubsub_topic_iam_member" "dlq_publisher" {
  project = var.project_id
  topic   = google_pubsub_topic.topic["dlq"].name
  role    = "roles/pubsub.publisher"
  member  = local.pubsub_agent
}

resource "google_pubsub_subscription_iam_member" "dlq_subscriber" {
  for_each     = local.agent_io
  project      = var.project_id
  subscription = google_pubsub_subscription.agent[each.key].name
  role         = "roles/pubsub.subscriber"
  member       = local.pubsub_agent
}
