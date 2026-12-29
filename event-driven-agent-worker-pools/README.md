# Event-driven multi-agent AI architecture for long-running tasks using Cloud Run worker pools

This sample provides a deployable Terraform implementation for the Google Cloud Architecture Center reference architecture *Event-driven multi-agent AI architecture for long-running tasks using Cloud Run worker pools*.

In this architecture, specialized AI agents (built with the Agent Development Kit and Gemini) run as background consumers on Cloud Run worker pools, hand off work through Pub/Sub, track idempotent job and task state in Firestore, and scale on their own subscription backlogs with Cloud Run External Metrics Autoscaling (CREMA). The code separates the generic pipeline (`app/`) from the sample **contract risk review** use case (`app/usecases/contract_review/`), so you can swap in your own agents, prompts, and knowledge base.

> [!NOTE]
> The code in this repository is for reference and testing purposes only and is not intended for production use without modification.

## Architecture overview

```
event source -> inbox bucket -> <prefix>-intake topic
(upload)                             | pull
                                     v
                     +------------------------------+   Firestore (agent-tasks)
                     | coordinator worker pool      |--> jobs/{id}, jobs/{id}/tasks/{id}
                     | plans the job, writes inputs |   state + idempotency
                     | to work bucket (claim check) |
                     +--------------+---------------+
                                    | fan-out: one message per task
                                    v <prefix>-tasks topic (pull)
                     +------------------------------+
                     | specialist worker pool       |   Cloud Storage remote MCP server
                     | completes one long task      |   (read-only playbook lookups)
                     +--------------+---------------+
                                    v <prefix>-review topic (pull)
                     +------------------------------+
                     | evaluator worker pool        |   fan-in: last reviewer assembles
                     | reviews one task             |   final report -> outbox bucket
                     +------------------------------+

CREMA (Cloud Run service) -- polls each subscription backlog --> scales each worker pool (0..N)
Every subscription -- after max_delivery_attempts --> <prefix>-dlq --> evaluator flags failed tasks
```

| Role | Consumes | Does | Produces |
| --- | --- | --- | --- |
| **Coordinator** | `agents-intake` | Screens uploads with Model Armor (optional), splits the job into tasks, stores large task inputs in the work bucket (claim-check pattern), and records job/task metadata in Firestore | One message per task (`agents-tasks`) |
| **Specialist** | `agents-tasks` | Reviews one contract against 10 clause types using the playbook through the Google-managed Cloud Storage remote MCP server | One review request per task (`agents-review`) |
| **Evaluator** | `agents-review` and `agents-dlq-handler` | Verifies quotes in code, reviews risk ratings, handles dead-lettered tasks, and assembles the final risk report when the last task completes | Assembled Markdown report in `outbox` |

## Prerequisites

We recommend using [Cloud Shell](https://cloud.google.com/docs/terraform/install-configure-terraform#cloud-shell), which comes pre-configured with Terraform, `gcloud`, and authentication.

If running locally, ensure you have:

- **Google Cloud project** with billing enabled.
- **IAM permissions:** Owner (or Editor plus Project IAM Admin) on the target project so Terraform can enable APIs, create service accounts, and configure least-privilege IAM bindings.
- **Tools:** [Terraform](https://developer.hashicorp.com/terraform/install) 1.5 or later, and the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install) (`gcloud`) authenticated to your project (used by Terraform's Cloud Build step to build `./app`).
- **Python 3.12+** (optional, for running the local unit tests).

## Deployment

### 1. Clone and configure

```bash
git clone https://github.com/GoogleCloudPlatform/architecture-center-samples.git
cd architecture-center-samples/event-driven-agent-worker-pools
cp terraform.tfvars.example terraform.tfvars
```

Edit `terraform.tfvars` and set `project_id` to your Google Cloud project ID. Review optional settings (such as `region`, `model`, `model_location`, `enable_model_armor`, and per-agent scaling limits in `agents`).

### 2. Initialize, plan, and apply

```bash
terraform init
terraform plan
terraform apply
```

Enter `yes` when prompted. Terraform enables the required Google Cloud APIs, builds the container image in `./app` with Cloud Build, uploads the sample playbook in `knowledge-base/contract_review/`, and deploys all resources.

> [!NOTE]
> If the first `terraform apply` fails while newly enabled APIs or service agents propagate, wait a minute and run `terraform apply` again.

## Testing the deployment

For a full walkthrough (including load testing, idempotency, dead-letter handling, Model Armor blocking, and Cloud Trace inspection), see [TESTING.md](TESTING.md).

Quick end-to-end smoke test using the 6 synthetic contracts in `samples/contract_review/cymbal-robotics-contracts.zip`:

```bash
INBOX=$(terraform output -raw inbox_bucket)
OUTBOX=$(terraform output -raw outbox_bucket)

# Upload the sample contract bundle to start a job
gcloud storage cp samples/contract_review/cymbal-robotics-contracts.zip gs://$INBOX/

# Open the Cloud Monitoring dashboard and Firestore console links
terraform output dashboard_url
terraform output firestore_url
```

Once the job finishes (typically a few minutes with `min_instances = 1`, or about 20 minutes with the default `min_instances = 0`, mostly spent waiting for each agent to scale up from zero; see [TESTING.md](TESTING.md#what-happens-and-when)), inspect the assembled risk report:

```bash
gcloud storage ls gs://$OUTBOX/
gcloud storage cat "gs://$OUTBOX/cymbal-robotics-contracts-*-risk-report.md"
```

### Run local unit tests

```bash
python3 -m unittest discover -s app/tests
```

## Components deployed

| Component | Google Cloud product | Purpose |
| --- | --- | --- |
| Storage buckets | Cloud Storage | Inbox (uploads), outbox (final reports), knowledge (playbook), and work (claim-check task inputs) |
| Messaging | Pub/Sub | `intake`, `tasks`, `review`, and `dlq` topics with pull subscriptions, exponential retry backoff, and dead lettering (`max_delivery_attempts` defaults to 10) |
| Agent runtimes | Cloud Run worker pools | Three worker pools (`coordinator`, `specialist`, `evaluator`) running the same container image with `SIGTERM` in-flight message nacking (`app/inflight.py`) |
| Autoscaler | Cloud Run service + Parameter Manager | `agents-crema` polls Pub/Sub subscription backlogs (including the evaluator's dead-letter subscription) and scales each worker pool |
| State store | Firestore (Native mode) | Single source of truth for jobs, tasks, verdicts, and transactional fan-in counters |
| AI models and tools | Gemini on Vertex AI, ADK, Cloud Storage MCP | Agent reasoning, structured outputs, and read-only playbook retrieval through the Google-managed Cloud Storage remote MCP server |
| Content screening (optional) | Model Armor | Screens incoming documents before agent processing (`enable_model_armor = true`) and optionally configures regional inline floor settings (`model_armor_inline_screening = true`) |
| Observability | Cloud Monitoring, Cloud Logging, Cloud Trace | Structured JSON logs, custom Monitoring dashboard, log-based pipeline metrics, optional alerts, and OpenTelemetry traces |

## Directory layout

| Path | Description |
| --- | --- |
| `*.tf`, `terraform.tfvars.example` | Terraform configuration for all Google Cloud resources, IAM bindings, and Cloud Build image build |
| `app/` | Agent worker runtime (`main.py`, `inflight.py`, `pipeline.py`, `state.py`, `adk_runner.py`, `model_armor.py`), use-case agents (`usecases/contract_review/agents/`), and unit tests (`app/tests/`) |
| `knowledge-base/contract_review/` | Clause-by-clause legal review playbook uploaded to the knowledge bucket by Terraform |
| `samples/` | Synthetic test contracts (`contract_review/`) and a prompt-injection test file (`prompt-injection-test.md`) |
| `TESTING.md` | Step-by-step verification guide |

## Cleanup

Remove all created resources to avoid ongoing charges:

```bash
terraform destroy
```

Enter `yes` when prompted.

> [!IMPORTANT]
> If you enabled `model_armor_inline_screening = true` with `model_armor_manage_floor_setting = true`, Terraform configures project-level Model Armor floor settings that outlive `terraform destroy`. Disable enforcement separately in **Security > Model Armor > Floor settings** when no longer needed.

## Contributing

See the repository [CONTRIBUTING.md](../CONTRIBUTING.md) and [Code of Conduct](https://opensource.google/conduct/) for contribution guidelines.

## License

Apache 2.0. See [LICENSE](../LICENSE) for more information.
