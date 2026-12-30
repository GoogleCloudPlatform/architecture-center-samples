# Event-driven multi-agent AI on Cloud Run worker pools

This sample deploys AI agents that work in the background. You upload a set of contracts, the agents review them in parallel, and a risk report appears in a Cloud Storage bucket. Each agent type runs in its own Cloud Run worker pool and scales to zero when there's no work.

It accompanies the Cloud Architecture Center reference architecture *Event-driven multi-agent AI architecture for long-running tasks using Cloud Run worker pools*.

> [!NOTE]
> This sample is for learning and testing. It isn't intended for production use.

## How it works

1. You upload contracts to the **inbox** bucket, which publishes a Pub/Sub message.
2. The **coordinator** agent identifies each contract and creates one task per contract.
3. **Specialist** agents review the contracts in parallel against a playbook of risk rules.
4. The **evaluator** agent checks each review. After the last one, it writes the report to the **outbox** bucket.

Pub/Sub carries the work between agents, and Firestore tracks its progress. Cloud Run External Metrics Autoscaling (CREMA) starts and stops agent instances based on how many messages are waiting.

## Before you begin

You need:

- A Google Cloud project with [billing enabled](https://cloud.google.com/billing/docs/how-to/verify-billing-enabled). Use a test project, so that cleanup is easy.
- The **Owner** role on that project.
- [Cloud Shell](https://shell.cloud.google.com), which already has the tools and credentials that you need.

<details>
<summary>Using your own machine instead of Cloud Shell</summary>

Install [Terraform](https://developer.hashicorp.com/terraform/install) 1.5 or later, the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install), and Python 3. Then sign in twice: the first command is for `gcloud`, and the second is for Terraform.

```bash
gcloud auth login
gcloud auth application-default login
```

</details>

**Cost:** you pay for the resources while they're deployed. The autoscaler runs one small Cloud Run instance all the time, and each contract uses several Gemini calls. [Clean up](#clean-up) when you're done.

## Deploy

**1. Get the code.**

```bash
git clone https://github.com/GoogleCloudPlatform/architecture-center-samples.git
cd architecture-center-samples/event-driven-agent-worker-pools
```

**2. Choose your project.** Replace `example-project-id` with your project ID.

```bash
export PROJECT_ID=example-project-id
gcloud config set project $PROJECT_ID
echo "project_id = \"$PROJECT_ID\"" > terraform.tfvars
```

**3. Enable the APIs that Terraform needs to start.** Terraform enables the rest.

```bash
gcloud services enable cloudresourcemanager.googleapis.com serviceusage.googleapis.com compute.googleapis.com
```

**4. Deploy.** Review the plan, and enter `yes` to continue. This takes a few minutes.

```bash
terraform init
terraform apply
```

When it finishes, Terraform prints the bucket names and links to the dashboard, logs, and job status.

> [!TIP]
> If `apply` fails with a permission or "API not enabled" error, wait a minute and run it again. New APIs and permissions can take a short time to become active.

## Try it

**1. Upload the sample contracts.** This bundles six fictional contracts and starts one job.

```bash
python3 -m zipfile -c contracts.zip samples/contract_review/contracts/*.md
gcloud storage cp contracts.zip gs://$(terraform output -raw inbox_bucket)/
```

**2. Watch the progress.** Open the dashboard link in your browser.

```bash
terraform output dashboard_url
```

The first report takes **about 20 minutes**. Most of that is waiting for each agent to start from zero, about 5 minutes per agent. To make it faster, see [Configure](#configure).

**3. Read the report.**

```bash
gcloud storage cat "gs://$(terraform output -raw outbox_bucket)/*-risk-report.md"
```

Expect about five of the six contracts to be marked **NEEDS LAWYER REVIEW**. Results vary slightly between runs, because AI models produce them.

To test scaling, failures, and security screening, see [TESTING.md](TESTING.md).

## Configure

Add settings to `terraform.tfvars`, and run `terraform apply` again. These are the most useful ones. For all of them, see [terraform.tfvars.example](terraform.tfvars.example).

| Setting | Default | What it does |
| --- | --- | --- |
| `region` | `us-central1` | Where the resources are created |
| `model` | `gemini-3.8-flash` | The Gemini model that the agents use |
| `agents` | Scale from 0 | Size and scaling of each agent |
| `enable_model_armor` | `false` | Screens uploads for prompt injection and harmful content before an agent reads them |

**Get faster results:** keep one instance of each agent running, so that jobs finish in a few minutes. You then pay for those instances all the time. When you change `agents`, also change `crema_config_version`, so that the autoscaler loads the new settings.

```hcl
agents = {
  coordinator = { min_instances = 1, max_instances = 2, messages_per_instance = 1, concurrency = 2 }
  specialist  = { min_instances = 1, max_instances = 10 }
  evaluator   = { min_instances = 1, max_instances = 5 }
}
crema_config_version = "2"
```

**Use your own agents:** copy `app/usecases/contract_review/`, change the agents and prompts, add your reference documents under `knowledge-base/<name>/`, and set `use_case = "<name>"`. The pipeline and infrastructure stay the same.

## Troubleshooting

To see errors, open the link from `terraform output logs_url`.

| Problem | What to do |
| --- | --- |
| Nothing happens after an upload | Wait 10 minutes, because agents start from zero. Then check that the file is a `.zip`, `.md`, or `.txt` file |
| Agents still don't start after 10 minutes | In the console, open **Cloud Run > Services > agents-crema > Logs**. For a permission error, run `terraform apply` again |
| Logs show `404` or "model not found" | The model isn't offered in `model_location`. Use `global`, or choose another model |
| Logs show `429` | You reached a Gemini quota. Calls are retried automatically; lower `max_instances` in `agents` if it continues |
| The report warns that some contracts weren't reviewed | The upload has more contracts than `max_tasks` (40 by default). Upload the rest separately, or raise the limit |
| Logs show `upload rejected` | The ZIP file is damaged, or its contracts expand to more than 10 MB. The log entry gives the reason |
| A job ends as `blocked` | Model Armor blocked the upload. The job in Firestore lists the filters that matched |

## Clean up

This deletes everything that the sample created, including uploaded files and reports. Enter `yes` to continue.

```bash
terraform destroy
```

The APIs stay enabled. If you turned on `model_armor_inline_screening`, also turn off enforcement in the console under **Security > Model Armor > Floor settings**, because that setting stays on for the whole project.

## What's in this folder

| Path | Contents |
| --- | --- |
| `*.tf` | The infrastructure |
| `app/` | The agent code, with its tests in `app/tests/` |
| `app/usecases/contract_review/agents/` | The coordinator, specialist, and evaluator agents |
| `knowledge-base/` | The playbook of risk rules that the agents follow |
| `samples/` | Test inputs |

To run the unit tests, which don't need a Google Cloud project:

```bash
python3 -m unittest discover -s app/tests
```
