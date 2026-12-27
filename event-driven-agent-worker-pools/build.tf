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
# Container image: Artifact Registry repo + Cloud Build, all from terraform apply.
#
# If var.app_image is set, that image is used and nothing is built. Otherwise
# Terraform builds ./app with Cloud Build (requires gcloud on the machine that
# runs Terraform). The tag is a hash of the app sources, so the image is rebuilt
# and the worker pools redeployed only when the code changes.
# ---------------------------------------------------------------------------
locals {
  build_image = var.app_image == null

  app_dir   = "${path.module}/app"
  app_files = sort([for f in fileset(local.app_dir, "**") : f if !startswith(f, "tests/") && !strcontains(f, "__pycache__")])
  app_hash  = substr(sha1(join("", [for f in local.app_files : filesha1("${local.app_dir}/${f}")])), 0, 12)

  built_image = "${local.artifact_location}-docker.pkg.dev/${var.project_id}/${var.artifact_repo_id}/agents:${local.app_hash}"
  app_image   = local.build_image ? local.built_image : var.app_image

  build_sa = coalesce(
    var.cloud_build_service_account,
    "${data.google_project.this.number}-compute@developer.gserviceaccount.com",
  )
}

resource "google_artifact_registry_repository" "app" {
  count         = local.build_image ? 1 : 0
  project       = var.project_id
  location      = local.artifact_location
  repository_id = var.artifact_repo_id
  format        = "DOCKER"
  labels        = var.labels
  depends_on    = [google_project_service.apis]
}

resource "google_project_iam_member" "build_sa" {
  for_each = local.build_image && var.grant_cloud_build_roles ? toset([
    "roles/artifactregistry.writer",
    "roles/logging.logWriter",
    "roles/storage.objectViewer",
  ]) : toset([])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${local.build_sa}"
}

resource "terraform_data" "app_build" {
  count            = local.build_image ? 1 : 0
  triggers_replace = [local.built_image]

  provisioner "local-exec" {
    command = join(" ", [
      "gcloud builds submit ${local.app_dir}",
      "--tag ${local.built_image}",
      "--project ${var.project_id}",
      "--region ${local.artifact_location}",
      "--quiet",
    ])
  }

  depends_on = [
    google_artifact_registry_repository.app,
    google_project_iam_member.build_sa,
  ]
}
