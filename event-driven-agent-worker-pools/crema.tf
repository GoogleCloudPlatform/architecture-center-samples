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
# CREMA (Cloud Run External Metrics Autoscaling)
#
# A Cloud Run service that polls each agent subscription's backlog through the
# KEDA gcp-pubsub scaler and sets each worker pool's instance count. Mirrors the
# official module: github.com/GoogleCloudPlatform/cloud-run-external-metrics-autoscaling/terraform
# ---------------------------------------------------------------------------
locals {
  crema_config = yamlencode({
    apiVersion = "crema/v1"
    kind       = "CremaConfig"
    spec = {
      pollingInterval = 15 # seconds
      triggerAuthentications = [{
        metadata = { name = "adc-trigger-auth" }
        spec     = { podIdentity = { provider = "gcp" } }
      }]
      scaledObjects = [for name, wp in google_cloud_run_v2_worker_pool.agent : {
        spec = {
          scaleTargetRef  = { name = "projects/${var.project_id}/locations/${var.region}/workerpools/${wp.name}" }
          minReplicaCount = var.agents[name].min_instances
          maxReplicaCount = var.agents[name].max_instances
          # The evaluator also scales on dead letters, so they're handled even when
          # no new reviews arrive (KEDA uses the larger of the two triggers).
          triggers = concat([{
            type = "gcp-pubsub"
            name = "${name}-backlog"
            metadata = {
              subscriptionName = google_pubsub_subscription.agent[name].name
              mode             = "SubscriptionSize"
              value            = tostring(var.agents[name].messages_per_instance)
            }
            authenticationRef = { name = "adc-trigger-auth" }
            }], name == "evaluator" ? [{
            type = "gcp-pubsub"
            name = "dead-letters"
            metadata = {
              subscriptionName = google_pubsub_subscription.dlq_handler.name
              mode             = "SubscriptionSize"
              value            = "1"
            }
            authenticationRef = { name = "adc-trigger-auth" }
          }] : [])
        }
      }]
    }
  })
}

resource "google_parameter_manager_parameter" "crema" {
  count        = var.enable_crema ? 1 : 0
  project      = var.project_id
  parameter_id = "${var.name_prefix}-crema-config"
  format       = "YAML"
  labels       = var.labels
  depends_on   = [google_project_service.apis]
}

resource "google_parameter_manager_parameter_version" "crema" {
  count                = var.enable_crema ? 1 : 0
  parameter            = google_parameter_manager_parameter.crema[0].id
  parameter_version_id = var.crema_config_version
  parameter_data       = local.crema_config
}

# --- CREMA permissions -------------------------------------------------------
resource "google_project_iam_member" "crema_project_roles" {
  for_each = var.enable_crema ? toset([
    "roles/parametermanager.parameterViewer", # read its config
    "roles/monitoring.viewer",                # read Pub/Sub backlog metrics
    "roles/monitoring.metricWriter",          # write instance-count metrics
  ]) : toset([])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.crema.email}"
}

resource "google_pubsub_subscription_iam_member" "crema_viewer" {
  for_each     = var.enable_crema ? local.agent_io : {}
  project      = var.project_id
  subscription = google_pubsub_subscription.agent[each.key].name
  role         = "roles/pubsub.viewer"
  member       = "serviceAccount:${google_service_account.crema.email}"
}

resource "google_pubsub_subscription_iam_member" "crema_viewer_dlq" {
  count        = var.enable_crema ? 1 : 0
  project      = var.project_id
  subscription = google_pubsub_subscription.dlq_handler.name
  role         = "roles/pubsub.viewer"
  member       = "serviceAccount:${google_service_account.crema.email}"
}

resource "google_cloud_run_v2_worker_pool_iam_member" "crema_developer" {
  for_each = var.enable_crema ? local.agent_io : {}
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_worker_pool.agent[each.key].name
  role     = "roles/run.developer"
  member   = "serviceAccount:${google_service_account.crema.email}"
}

# Changing a worker pool's instance count requires actAs on its identity.
resource "google_service_account_iam_member" "crema_act_as" {
  for_each           = var.enable_crema ? local.agent_io : {}
  service_account_id = google_service_account.agent[each.key].name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.crema.email}"
}

resource "time_sleep" "wait_for_crema_iam" {
  count           = var.enable_crema ? 1 : 0
  create_duration = "45s"
  depends_on = [
    google_project_iam_member.crema_project_roles,
    google_pubsub_subscription_iam_member.crema_viewer,
    google_pubsub_subscription_iam_member.crema_viewer_dlq,
    google_cloud_run_v2_worker_pool_iam_member.crema_developer,
    google_service_account_iam_member.crema_act_as,
  ]
}

# --- CREMA service -----------------------------------------------------------
resource "google_cloud_run_v2_service" "crema" {
  count               = var.enable_crema ? 1 : 0
  project             = var.project_id
  name                = "${var.name_prefix}-crema"
  location            = var.region
  deletion_protection = var.deletion_protection
  ingress             = "INGRESS_TRAFFIC_INTERNAL_ONLY" # it needs no inbound traffic
  labels              = merge(var.labels, { "created-by" = "crema" })

  template {
    service_account = google_service_account.crema.email

    # Exactly one always-on instance: CREMA is a control loop, not a web service.
    scaling {
      min_instance_count = 1
      max_instance_count = 1
    }

    containers {
      # Use tag 1.2 or later: earlier images have a known memory leak.
      image          = "us-central1-docker.pkg.dev/cloud-run-oss-images/crema-v1/autoscaler:1.2"
      base_image_uri = "us-central1-docker.pkg.dev/serverless-runtimes/google-24/runtimes/java25"

      resources {
        cpu_idle = false # no CPU throttling: CREMA runs a background control loop
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
      }

      env {
        name  = "CREMA_CONFIG"
        value = google_parameter_manager_parameter_version.crema[0].id
      }
      env {
        name  = "OUTPUT_SCALER_METRICS"
        value = "True"
      }
    }
  }

  depends_on = [time_sleep.wait_for_crema_iam]
}
