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

data "google_project" "this" {
  project_id = var.project_id
}

data "google_storage_project_service_account" "gcs" {
  project    = var.project_id
  depends_on = [google_project_service.apis]
}

locals {
  # Location defaults: everything follows var.region unless overridden.
  wp_region          = coalesce(var.worker_pool_region, var.region)
  bucket_location    = coalesce(var.bucket_location, var.region)
  artifact_location  = coalesce(var.artifact_location, var.region)
  firestore_location = coalesce(var.firestore_location, var.region)
  bucket_names = {
    inbox     = coalesce(var.inbox_bucket_name, "${var.project_id}-${var.name_prefix}-inbox")
    outbox    = coalesce(var.outbox_bucket_name, "${var.project_id}-${var.name_prefix}-outbox")
    knowledge = coalesce(var.knowledge_bucket_name, "${var.project_id}-${var.name_prefix}-knowledge")
    work      = coalesce(var.work_bucket_name, "${var.project_id}-${var.name_prefix}-work")
  }
  knowledge_base_dir = abspath("${path.module}/${coalesce(var.knowledge_base_dir, "knowledge-base/${var.use_case}")}")
  knowledge_base_uri = "gs://${local.bucket_names.knowledge}/${var.use_case}/"

  pubsub_agent = "serviceAccount:service-${data.google_project.this.number}@gcp-sa-pubsub.iam.gserviceaccount.com"

  # Topic each agent consumes, and the topic it publishes to.
  #   coordinator: plans a job and fans out one task per unit of work
  #   specialist:  does one task
  #   evaluator:   reviews one task; the reviewer of the last task assembles the job
  agent_io = {
    coordinator = { consumes = "intake", publishes = "tasks" }
    specialist  = { consumes = "tasks", publishes = "review" }
    evaluator   = { consumes = "review", publishes = null }
  }

  apis = [
    "aiplatform.googleapis.com",
    "cloudtrace.googleapis.com",
    "artifactregistry.googleapis.com",
    "cloudbuild.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "firestore.googleapis.com",
    "iam.googleapis.com",
    "modelarmor.googleapis.com",
    "monitoring.googleapis.com",
    "parametermanager.googleapis.com",
    "pubsub.googleapis.com",
    "run.googleapis.com",
    "storage.googleapis.com",
  ]
}

resource "google_project_service" "apis" {
  for_each           = var.enable_apis ? toset(local.apis) : toset([])
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

# ---------------------------------------------------------------------------
# One identity per agent (least privilege), plus one for CREMA.
# ---------------------------------------------------------------------------
resource "google_service_account" "agent" {
  for_each     = local.agent_io
  project      = var.project_id
  account_id   = "${var.name_prefix}-${each.key}"
  display_name = "${each.key} agent (Cloud Run worker pool)"
  depends_on   = [google_project_service.apis]
}

resource "google_service_account" "crema" {
  project      = var.project_id
  account_id   = "${var.name_prefix}-crema"
  display_name = "CREMA autoscaler for the agent worker pools"
  depends_on   = [google_project_service.apis]
}

# Every agent calls Gemini and reads and writes task state.
resource "google_project_iam_member" "agent_project_roles" {
  for_each = {
    for pair in setproduct(keys(local.agent_io), concat(
      ["roles/aiplatform.user", "roles/datastore.user"],
      var.enable_tracing ? ["roles/cloudtrace.agent"] : [],
    )) :
    "${pair[0]}-${pair[1]}" => { agent = pair[0], role = pair[1] }
  }
  project = var.project_id
  role    = each.value.role
  member  = "serviceAccount:${google_service_account.agent[each.value.agent].email}"
}
