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
# Buckets: documents uploaded to the inbox start jobs; assembled results land in
# the outbox; the knowledge bucket holds the use case's reference documents; the
# work bucket holds each task's input (claim check: Firestore stores only its URI,
# because a document is limited to 1 MiB and a batch write to 10 MiB).
# ---------------------------------------------------------------------------
resource "google_storage_bucket" "bucket" {
  for_each                    = toset(["inbox", "outbox", "knowledge", "work"])
  project                     = var.project_id
  name                        = local.bucket_names[each.key]
  location                    = local.bucket_location
  storage_class               = var.storage_class
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = var.bucket_force_destroy
  labels                      = var.labels

  dynamic "lifecycle_rule" {
    for_each = var.bucket_retention_days == null || each.key == "knowledge" ? [] : [var.bucket_retention_days]
    content {
      condition {
        age = lifecycle_rule.value
      }
      action {
        type = "Delete"
      }
    }
  }

  depends_on = [google_project_service.apis]
}

# Upload events go to the intake topic as Cloud Storage Pub/Sub notifications.
# Other sources publish job messages to the same topic (see parse_intake in
# app/common.py). Either way, the worker pools only see Pub/Sub.
resource "google_pubsub_topic_iam_member" "gcs_publisher" {
  project = var.project_id
  topic   = google_pubsub_topic.topic["intake"].name
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:${data.google_storage_project_service_account.gcs.email_address}"
}

resource "google_storage_notification" "inbox" {
  bucket             = google_storage_bucket.bucket["inbox"].name
  topic              = google_pubsub_topic.topic["intake"].id
  payload_format     = "JSON_API_V1"
  event_types        = ["OBJECT_FINALIZE"]
  object_name_prefix = var.inbox_object_prefix
  depends_on         = [google_pubsub_topic_iam_member.gcs_publisher]
}

resource "google_storage_bucket_iam_member" "coordinator_reads_inbox" {
  bucket = google_storage_bucket.bucket["inbox"].name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.agent["coordinator"].email}"
}

# objectUser (not objectCreator) so a retried assembly can overwrite its file.
resource "google_storage_bucket_iam_member" "evaluator_writes_outbox" {
  bucket = google_storage_bucket.bucket["outbox"].name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${google_service_account.agent["evaluator"].email}"
}

# Work bucket: the coordinator writes each task's input once (objectCreator can't
# overwrite, so inputs are immutable); the specialist and evaluator read them.
resource "google_storage_bucket_iam_member" "coordinator_writes_work" {
  bucket = google_storage_bucket.bucket["work"].name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.agent["coordinator"].email}"
}

resource "google_storage_bucket_iam_member" "agents_read_work" {
  for_each = toset(["specialist", "evaluator"])
  bucket   = google_storage_bucket.bucket["work"].name
  role     = "roles/storage.objectViewer"
  member   = "serviceAccount:${google_service_account.agent[each.key].email}"
}

# Knowledge base: Terraform uploads every Markdown file in knowledge_base_dir.
# Changing a file and running `terraform apply` updates it; no image rebuild.
# Worker instances load the knowledge base when they start.
resource "google_storage_bucket_object" "knowledge" {
  for_each = fileset(local.knowledge_base_dir, "*.md")
  bucket   = google_storage_bucket.bucket["knowledge"].name
  name     = "${var.use_case}/${each.value}"
  source   = "${local.knowledge_base_dir}/${each.value}"
}

resource "google_storage_bucket_iam_member" "agents_read_knowledge" {
  for_each = toset(["specialist", "evaluator"])
  bucket   = google_storage_bucket.bucket["knowledge"].name
  role     = "roles/storage.objectViewer"
  member   = "serviceAccount:${google_service_account.agent[each.key].email}"
}

# The specialist calls the Google-managed Cloud Storage MCP server. MCP Tool User
# lets it call MCP tools; what it can read is still limited by the bucket IAM
# above (read-only, knowledge bucket only).
resource "google_project_iam_member" "specialist_mcp_tool_user" {
  project = var.project_id
  role    = "roles/mcp.toolUser"
  member  = "serviceAccount:${google_service_account.agent["specialist"].email}"
}

# Firestore TTL: Firestore deletes jobs and tasks after their expire_at time
# (set by the app when job_retention_days is set). No cleanup code to run.
resource "google_firestore_field" "expire_at" {
  for_each   = var.job_retention_days == null ? toset([]) : toset(["jobs", "tasks"])
  project    = var.project_id
  database   = google_firestore_database.state.name
  collection = each.key
  field      = "expire_at"
  ttl_config {}
}

# ---------------------------------------------------------------------------
# Firestore: task state (jobs and their tasks).
# ---------------------------------------------------------------------------
# Fixed at creation time and kept in state, so the database ID only changes when
# the database is recreated (for example, after `terraform destroy`).
resource "time_static" "firestore" {}

resource "google_firestore_database" "state" {
  project         = var.project_id
  name            = var.firestore_database_unique_suffix ? "${var.firestore_database_id}-${formatdate("MMDDhhmm", time_static.firestore.rfc3339)}" : var.firestore_database_id
  location_id     = local.firestore_location
  type            = "FIRESTORE_NATIVE"
  deletion_policy = var.deletion_protection ? "ABANDON" : "DELETE"

  delete_protection_state = var.deletion_protection ? "DELETE_PROTECTION_ENABLED" : "DELETE_PROTECTION_DISABLED"
  depends_on              = [google_project_service.apis]
}
