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
# One Cloud Run worker pool per agent role. Same image: ROLE selects the role,
# USE_CASE selects the agents and prompts (app/usecases/<use_case>).
#
# Worker pools don't autoscale on their own: scaling_mode is MANUAL and CREMA
# changes manual_instance_count based on the subscription backlog. Terraform
# ignores that field after creation so `apply` doesn't fight the autoscaler.
# ---------------------------------------------------------------------------
locals {
  # Only the evaluator pulls dead letters (see pubsub.tf: dlq_handler).
  dlq_env = { for k in keys(local.agent_io) : k => (
    k == "evaluator" && var.handle_dead_letters
    ? { DLQ_SUBSCRIPTION_ID = google_pubsub_subscription.dlq_handler[0].name }
    : {}
  ) }

  # Only the specialist calls tools, through the Cloud Storage MCP server.
  mcp_env = { for k in keys(local.agent_io) : k => (
    k == "specialist" ? { STORAGE_MCP_URL = var.storage_mcp_url } : {}
  ) }

  topic_env = {
    TASKS_TOPIC   = google_pubsub_topic.topic["tasks"].name
    REVIEW_TOPIC  = google_pubsub_topic.topic["review"].name
    OUTBOX_BUCKET = google_storage_bucket.bucket["outbox"].name
    WORK_BUCKET   = google_storage_bucket.bucket["work"].name
  }
}

resource "google_cloud_run_v2_worker_pool" "agent" {
  for_each            = local.agent_io
  project             = var.project_id
  name                = "${var.name_prefix}-${each.key}"
  location            = local.wp_region
  deletion_protection = var.deletion_protection
  labels              = var.labels

  template {
    service_account = google_service_account.agent[each.key].email
    labels          = var.labels

    dynamic "vpc_access" {
      for_each = var.vpc_network == null ? [] : [1]
      content {
        egress = var.vpc_egress
        network_interfaces {
          network    = var.vpc_network
          subnetwork = var.vpc_subnetwork
        }
      }
    }

    containers {
      image = local.app_image

      resources {
        limits = {
          cpu    = var.agents[each.key].cpu
          memory = var.agents[each.key].memory
        }
      }

      dynamic "env" {
        for_each = merge(local.topic_env, local.dlq_env[each.key], local.mcp_env[each.key], {
          ROLE                      = each.key
          PROJECT_ID                = var.project_id
          SUBSCRIPTION_ID           = google_pubsub_subscription.agent[each.key].name
          MAX_MESSAGES              = tostring(var.agents[each.key].concurrency)
          MAX_LEASE_SECONDS         = tostring(var.max_lease_seconds)
          MAX_TASKS                 = tostring(var.max_tasks)
          MODEL_RETRY_ATTEMPTS      = tostring(var.model_retry_attempts)
          JOB_RETENTION_DAYS        = var.job_retention_days == null ? "" : tostring(var.job_retention_days)
          USE_CASE                  = var.use_case
          MODEL_ARMOR_TEMPLATE      = var.enable_model_armor ? local.model_armor_template : ""
          KNOWLEDGE_BASE_URI        = local.knowledge_base_uri
          ENABLE_TRACING            = var.enable_tracing ? "true" : "false"
          OTEL_SERVICE_NAME         = "${var.name_prefix}-${each.key}"
          FIRESTORE_DATABASE        = google_firestore_database.state.name
          MODEL                     = coalesce(var.agents[each.key].model, var.model)
          GOOGLE_GENAI_USE_VERTEXAI = "TRUE"
          GOOGLE_CLOUD_PROJECT      = var.project_id
          GOOGLE_CLOUD_LOCATION     = coalesce(var.agents[each.key].model_location, var.model_location)
        })
        content {
          name  = env.key
          value = env.value
        }
      }
    }
  }

  scaling {
    scaling_mode          = "MANUAL"
    manual_instance_count = var.agents[each.key].min_instances
  }

  lifecycle {
    ignore_changes = [scaling[0].manual_instance_count]
    precondition {
      condition     = var.vpc_network == null || var.vpc_subnetwork != null
      error_message = "Set vpc_subnetwork when vpc_network is set."
    }
  }

  depends_on = [
    terraform_data.app_build,
    google_project_iam_member.agent_project_roles,
    google_pubsub_subscription_iam_member.agent_subscriber,
    google_pubsub_subscription_iam_member.dlq_handler_subscriber,
    google_pubsub_topic_iam_member.agent_publisher,
    google_model_armor_template.documents,
    google_storage_bucket_object.knowledge,
    google_storage_bucket_iam_member.coordinator_reads_inbox,
    google_storage_bucket_iam_member.evaluator_writes_outbox,
    google_storage_bucket_iam_member.agents_read_knowledge,
    google_storage_bucket_iam_member.coordinator_writes_work,
    google_storage_bucket_iam_member.agents_read_work,
    google_project_iam_member.specialist_mcp_tool_user,
    google_project_iam_member.coordinator_model_armor,
  ]
}
