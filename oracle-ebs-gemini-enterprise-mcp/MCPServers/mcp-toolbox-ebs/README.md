# Oracle EBS MCP Server (`mcp-toolbox-ebs`) — Artifact Registry & Cloud Run Deployment Guide

This directory contains the containerized **Oracle E-Business Suite (EBS) Model Context Protocol (MCP) Server** built on Google's **GenAI Toolbox for Databases (`genai-toolbox`)**.

## Choosing Between the Two Deployment Modes

This directory supports two deployment modes depending on your security and operational requirements:

1. **Quick-Start Single-File Deployment (`./deploy.sh` + `tools.yaml` — documented in Sections 1–5 below):**
   - Packages the official `genai-toolbox` runtime (`1.16.0`) and the **21 baseline Oracle EBS tools** (`tools.yaml`) into a single container image in your project's **Google Artifact Registry** (`ebs-mcp-repo`) via Cloud Build, backed by `EBSScripts/install_all_mcp_db.sql` (`APPS.GE_EBS_MCP_TOOLS`).
   - Best for rapid evaluation, single-file configuration, or self-contained Artifact Registry container builds.
2. **Production-Hardened Modular Deployment (`../../oracle-mcp-common/scripts/deploy_mcp_server.sh` + `tools_sec/` or `tools_agent/` + `install/`):**
   - Deploys **45 modular Oracle EBS tools** across 11 domain toolset YAML files (generated from `sql/*.sql` and `templates/plsql_wrapper.sql` via `oracle-mcp-common/scripts/build_and_validate.py`) mounted at runtime from a regional Cloud Storage bucket via Cloud Storage FUSE (`--config-folder`).
   - Wraps every tool execution in a **fail-closed PL/SQL security block** (`APPS.XX_AI_SECURITY_PKG.init_user_session(:user_id)`) so pooled connections always enforce the caller's EBS Responsibility and Multi-Org (`MOAC`) context, and adds **Oracle Text `AUTO_FILTER` extraction** (`APPS.XX_AI_ATTACHMENT_PKG`) for binary PDF, Word, and RTF attachments (`install/README.md`).
   - Supports two authentication variants:
     - `tools_sec/` (`--variant sec`): MCP Toolbox cryptographically binds `:user_id` directly from the caller's verified Google OAuth ID token (`google-auth`).
     - `tools_agent/` (`--variant agent`): `:user_id` is passed as a required parameter by a trusted upstream agent behind private Cloud Run IAM (`--no-allow-unauthenticated`).
   - Commands (run from the repository root `architecture-center-samples/`):
     ```bash
     # 1. Initialize mcp-toolbox-ebs/.env.<variant> and .env.database:
     ./oracle-mcp-common/scripts/deploy_mcp_server.sh --system ebs --variant sec --init-env

     # 2. Run preflight checks (and auto-remediate missing APIs, IAM, or Subnet Private Google Access):
     ./oracle-mcp-common/scripts/deploy_mcp_server.sh --system ebs --variant sec --preflight --fix

     # 3. Deploy to Cloud Run:
     ./oracle-mcp-common/scripts/deploy_mcp_server.sh --system ebs --variant sec

     # 4. Verify with the MCP test harness:
     ./oracle-mcp-common/scripts/test_mcp_server.sh --system ebs --variant sec --list-only

     # 5. Regenerate tools/, tools_agent/, and tools_sec/ after editing sql/*.sql:
     python3 oracle-mcp-common/scripts/build_and_validate.py --system ebs --nocompile
     ```

## Key Capabilities (Quick-Start `./deploy.sh` + `tools.yaml`)

- **Pre-Configured Artifact Registry Image (`Dockerfile`):** Packages the official `genai-toolbox` runtime (`us-central1-docker.pkg.dev/database-toolbox/toolbox/toolbox:1.16.0`) together with the 21 parameterized Oracle EBS tool definitions (`/app/tools.yaml`) into your project's own **Google Artifact Registry** repository (`ebs-mcp-repo`).
- **Zero Plaintext Credentials in `tools.yaml`:** `tools.yaml` uses native `genai-toolbox` environment variable substitution (`${EBS_DB_CONNECTION_STRING}`, `${EBS_DB_USER}`, `${EBS_DB_PASSWORD}`), backed by **Google Cloud Secret Manager**.
- **Direct VPC Egress to Oracle EBS (`1521/tcp`):** Connects privately to your Oracle EBS database tier over your VPC network and subnet without exposing database ports to the public internet.

## Quick Start (1-Command Automated Deployment)

1. Copy `.env.example` to `.env` and populate your project, VPC, and Oracle EBS connection settings:
   ```bash
   cp .env.example .env
   ```
2. Run `deploy.sh` to automatically create the Artifact Registry repository (`ebs-mcp-repo`), build and push the container image via Cloud Build, store credentials in Secret Manager, and deploy `mcp-toolbox-ebs` to Cloud Run:
   ```bash
   ./deploy.sh
   ```

## Manual Step-by-Step Commands

If you prefer to run each `gcloud` step manually instead of executing `./deploy.sh`:

### 1. Set Environment Variables

```bash
export PROJECT_ID="your-project-id"
export REGION="us-central1"
export SERVICE_ACCOUNT_EMAIL="project-service-account@${PROJECT_ID}.iam.gserviceaccount.com"
export AR_REPO_NAME="ebs-mcp-repo"
export SERVICE_NAME="mcp-toolbox-ebs"
export VPC_NAME="your-vpc-network"
export SUBNET_NAME="your-subnet"
export EBS_DB_CONNECTION_STRING="10.0.0.10:1521/EBSDB"
export EBS_DB_USER="apps_ai"
export EBS_DB_PASSWORD="your-apps-ai-password"
```

### 2. Create Artifact Registry Repository & Build Image

> **Assured Workloads Prerequisites:**
> 1. **Build-time:** When building regionally (`--region "${REGION}"`) inside an Assured Workloads folder (`constraints/gcp.resourceLocations`), ensure your Cloud Build service account (`<PROJECT_NUMBER>-compute@developer.gserviceaccount.com` or custom `CLOUD_BUILD_SERVICE_ACCOUNT`) holds `roles/cloudbuild.builds.builder`.
> 2. **Runtime:** Enable Private Google Access on your target subnet so that the zero-external-IP environment can reach Google APIs:
>    ```bash
>    gcloud compute networks subnets update "${SUBNET_NAME}" --region="${REGION}" --enable-private-ip-google-access --project="${PROJECT_ID}"
>    ```

```bash
gcloud artifacts repositories create "${AR_REPO_NAME}" \
    --repository-format=docker \
    --location="${REGION}" \
    --project="${PROJECT_ID}" \
    --description="Oracle EBS Gemini Enterprise MCP Server Container Repository"

export IMAGE_URL="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO_NAME}/${SERVICE_NAME}:latest"

gcloud builds submit . \
    --tag "${IMAGE_URL}" \
    --project "${PROJECT_ID}" \
    --region "${REGION}" \
    --default-buckets-behavior=regional-user-owned-bucket
# Optional for Assured Workloads: append --service-account="projects/${PROJECT_ID}/serviceAccounts/${SERVICE_ACCOUNT_EMAIL}"
```

### 3. Store Oracle EBS Credentials & Tool Definitions in Secret Manager

```bash
# Create regional secrets (uses official gcloud CLI flags --replication-policy="user-managed" --locations="${REGION}" per 'gcloud secrets create --help')
printf "%s" "${EBS_DB_CONNECTION_STRING}" | gcloud secrets create "${SERVICE_NAME}-db-conn" \
    --replication-policy="user-managed" \
    --locations="${REGION}" \
    --data-file=- \
    --project="${PROJECT_ID}"
printf "%s" "${EBS_DB_USER}"              | gcloud secrets create "${SERVICE_NAME}-db-user" \
    --replication-policy="user-managed" \
    --locations="${REGION}" \
    --data-file=- \
    --project="${PROJECT_ID}"
printf "%s" "${EBS_DB_PASSWORD}"          | gcloud secrets create "${SERVICE_NAME}-db-pass" \
    --replication-policy="user-managed" \
    --locations="${REGION}" \
    --data-file=- \
    --project="${PROJECT_ID}"
gcloud secrets create "${SERVICE_NAME}-secret" \
    --replication-policy="user-managed" \
    --locations="${REGION}" \
    --data-file=tools.yaml \
    --project="${PROJECT_ID}"

for SECRET_ID in "${SERVICE_NAME}-db-conn" "${SERVICE_NAME}-db-user" "${SERVICE_NAME}-db-pass" "${SERVICE_NAME}-secret"; do
    gcloud secrets add-iam-policy-binding "${SECRET_ID}" \
        --member="serviceAccount:${SERVICE_ACCOUNT_EMAIL}" \
        --role="roles/secretmanager.secretAccessor" \
        --project="${PROJECT_ID}"
done
```

### 4. Deploy to Cloud Run

```bash
gcloud run deploy "${SERVICE_NAME}" \
    --project "${PROJECT_ID}" \
    --image "${IMAGE_URL}" \
    --service-account "${SERVICE_ACCOUNT_EMAIL}" \
    --region "${REGION}" \
    --set-secrets "/app/tools.yaml=${SERVICE_NAME}-secret:latest,EBS_DB_CONNECTION_STRING=${SERVICE_NAME}-db-conn:latest,EBS_DB_USER=${SERVICE_NAME}-db-user:latest,EBS_DB_PASSWORD=${SERVICE_NAME}-db-pass:latest" \
    --args="--config=/app/tools.yaml","--address=0.0.0.0","--port=8080","--log-level=DEBUG" \
    --network "${VPC_NAME}" \
    --subnet "${SUBNET_NAME}" \
    --vpc-egress "${VPC_EGRESS:-private-ranges-only}" \
    --ingress "${INGRESS:-all}" \
    --no-allow-unauthenticated
```

### 5. Retrieve & Verify the Authenticated MCP Server URL

Since the service is deployed with `--no-allow-unauthenticated`, include an OIDC ID token scoped to the Cloud Run service URL (`--audiences="${SERVICE_URL}"`) in the `Authorization` header when making requests:

```bash
export SERVICE_URL="$(gcloud run services describe ${SERVICE_NAME} --project ${PROJECT_ID} --region ${REGION} --format 'value(status.url)')"
export MCP_URL="${SERVICE_URL}/mcp"
echo "${MCP_URL}"
curl -s -X POST "${MCP_URL}" \
    -H "Content-Type: application/json" \
    -H "Authorization: Bearer $(gcloud auth print-identity-token --audiences="${SERVICE_URL}")" \
    -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
```
