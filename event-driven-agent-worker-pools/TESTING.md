# Testing guide

This guide walks through testing the sample after `terraform apply`, using the **contract_review** use case. For each step it says what to run, what to expect, and where to look in the Google Cloud console. Run all commands from the sample folder (`event-driven-agent-worker-pools/`).

| # | Test | Proves | Time |
|---|---|---|---|
| 0 | [Check the deployment](#0-check-the-deployment) | Everything was created and is healthy | 5 min |
| 1 | [One contract set end to end](#1-one-contract-set-end-to-end) | Fan-out and fan-in across three agents; scale from zero and back | About 25 min |
| 2 | [Scaling under load](#2-scaling-under-load) | Each agent scales independently on its backlog | 20–30 min |
| 3 | [Idempotency](#3-idempotency-redelivery-is-safe) | Duplicate events don't duplicate work | 5 min |
| 4 | [Failure and dead letters](#4-failure-path-and-dead-letters) | Failures are retried, then parked in the DLQ | 15 min |
| 5 | [Model Armor](#5-model-armor-optional) | Untrusted documents are screened before agents read them | 15 min |
| 6 | [Model calls and traces](#6-model-calls-and-traces-in-the-console) | See every agent step, Gemini call, and tool call in the console | 5 min |

> [!TIP]
> **Faster first run:** with the default `min_instances = 0`, each agent waits for CREMA to scale it up. Each stage that starts from zero adds about 5 minutes. Most of that is the delay before Cloud Monitoring reports the Pub/Sub backlog that CREMA reads (3.5 to 4.5 minutes in a test run). Starting the instances takes 1 to 1.5 minutes. An agent with `min_instances = 1` skips this wait, but you pay for the instance all the time. To check the agent logic quickly first, set `min_instances = 1` for all three agents in `terraform.tfvars`, bump `crema_config_version`, and apply. Then set them back to 0 for test 1.

There are no helper scripts. Everything you need comes from Terraform:

| Output | Use it to |
|---|---|
| `dashboard_url` | Watch backlog per agent, worker pool instances, CREMA scaling, pipeline events, dead letters, and the pipeline logs, in one Cloud Monitoring dashboard |
| `firestore_url` | See jobs (`status`, `completed`/`total`, `flagged`, `output_uri`) and their tasks |
| `logs_url` | Open the pipeline logs in Logs Explorer. Add `jsonPayload.job_id="<JOB_ID>"` for one job, or `severity>=ERROR` for failures |
| `commands` | Copy the commands to submit a document, run a load test, list results, and pull dead letters |

Set these once in your shell (from the sample folder):

```sh
INBOX=$(terraform output -raw inbox_bucket)
OUTBOX=$(terraform output -raw outbox_bucket)
terraform output dashboard_url   # open it in your browser
```

---

## 0. Check the deployment

```sh
terraform output
```

**Expect:** on the dashboard, **Backlog per agent** is 0 (or empty until there's traffic), and **Worker pool instances** is 0 for all three agents (1 if you set `min_instances = 1`). The Firestore `jobs` collection is empty.

**In the console:**

| Where | What you should see |
|---|---|
| **Cloud Run → Worker pools** | `agents-coordinator`, `agents-specialist`, `agents-evaluator`, each with a green check, scaling **Manual**, and 0 instances. Worker pools have no URL; that's expected. |
| **Cloud Run → Services** | `agents-crema` with a green check and 1 instance. |
| **Cloud Run → Services → agents-crema → Logs** | Every ~15 seconds: `[METRIC-PROVIDER] Starting metric collection cycle`, then `[SCALER] Recommended instances ...` = 0 for each worker pool. **If you see permission or config errors here, stop and fix them first** (see [Troubleshooting](#troubleshooting)). |
| **Pub/Sub → Subscriptions** | `agents-coordinator`, `agents-specialist`, `agents-evaluator` (pull, dead lettering on), `agents-dlq`, and `agents-dlq-handler`. |
| **Firestore → Databases** | `agent-tasks-<suffix>` (Native mode), empty. The suffix is a deployment timestamp (`terraform output firestore_database`). |
| **Cloud Storage → Buckets** | `<project>-agents-inbox`, `<project>-agents-outbox`, and `<project>-agents-work`, empty. `<project>-agents-knowledge`, with the playbook files. |
| **Parameter Manager** (search for it in the console) | `agents-crema-config` (global), version `1`. Open it to see the rendered scaling rules. |

---

## 1. One contract set end to end

**Scenario:** the legal team uploads the contracts of *Cymbal Robotics*, the company their client plans to buy.

```sh
gcloud storage cp samples/contract_review/cymbal-robotics-contracts.zip gs://$INBOX/   # 6 contracts
```

Then watch the dashboard (refresh it, or set auto-refresh) and the Firestore `jobs` collection.

### What happens, and when

Times are approximate, with `min_instances = 0`. In a test run, the report was ready 20 minutes after the upload. With `min_instances = 1`, the whole job finishes in a few minutes, mostly limited by how long each contract review takes.

| When | Stage | Dashboard and Firestore show | Agent log events (dashboard logs panel) |
|---|---|---|---|
| Upload | Upload; the event lands on `agents-intake` | coordinator backlog 1 (after the metric delay) | none yet |
| 5–7 min after the upload | CREMA scales **coordinator 0 → 1**. It unpacks the ZIP file, identifies each contract, and creates **one task per contract** | coordinator instances 1 | `worker started` → `job created {"use_case": "contract_review", "tasks": 6}` → `tasks published {"published": 6}` |
| | Job appears in Firestore | job `in_progress`, `0/6 done` | |
| About 5 min after the tasks are published | specialist backlog 6 → CREMA scales **specialist 0 → 2** (6 ÷ 4 per instance). Each specialist reviews a whole contract against 10 clause types, with several playbook lookups. Expect **a minute or more per contract** | specialist instances up to 2 | `task completed {"overall_risk": "high", "high": 2, "medium": 1}`, ×6 |
| About 5 min after the first results | evaluator backlog grows → **evaluator 0 → 1..2** | evaluator instances > 0, `n/6 done` rising | `task reviewed {"verdict": "approved" or "needs_review"}`, ×6 |
| Last review | The evaluator that reviews the last contract assembles the report | job `awaiting_review`, `6/6 done, 5 flagged`, output `gs://...` | `result assembled {"output_uri": ..., "flagged": 5}` |
| +3–5 min | Backlogs are 0, so CREMA scales **every pool back to 0** | all instances 0 | `worker stopped` |

Each worker pool scales separately. You'll see the specialist pool busy while the coordinator is already back at 0. That's the core claim of the architecture. Note how long each `task completed` takes after its contract was published. These longer tasks are the case where worker pools beat services with push.

### Check the result

```sh
OUTBOX=$(terraform output -raw outbox_bucket)
gcloud storage ls gs://$OUTBOX/
gcloud storage cat "gs://$OUTBOX/cymbal-robotics-contracts-*-risk-report.md"
```

**Expected risk report:**
- A header with `Contracts reviewed: 6`, the number of findings by risk level, and `Contracts that need lawyer review: N`, followed by a summary table with one row per contract (type, overall risk, high and medium counts, status).
- For each contract: a summary, then the findings, each with its risk level, clause type, section, explanation, and the **exact quote** from the contract.
- Expect about **5 contracts marked NEEDS LAWYER REVIEW** (high risk). Three have risky clauses:
  - **Customer agreement (Brightline Retail):** termination on change of control (section 4.1), and 15-day termination for convenience (3.2).
  - **Supplier agreement (Altamira Manufacturing):** worldwide 5-year exclusivity that binds affiliates (2.1), one-sided indemnity that includes the supplier's own negligence (4.1). Medium: 5-year auto-renewal with 12 months' notice (3.2), and foreign arbitration at the buyer's cost (5.1).
  - **Software license (Meridian Analytics):** no assignment even in a merger (2.1), unlimited liability (5.1), and personal data with no data protection terms (absent clause).
- Two are flagged for what they leave out. The **NDA (Orion Software)** and the **office lease (Harbor Point)** have no limitation-of-liability clause, which the playbook rates as high risk (`knowledge-base/contract_review/limitation-of-liability.md`). Their other clauses are mostly low risk. To treat a missing cap differently for these contract types, edit that file and run `terraform apply`.
- Expect the **logistics agreement (Quantum Freight)** to be low risk and usually `Approved`. It might get a low or medium rating for its one-year auto-renewal.
- Exact ratings vary between runs, because the agents are LLMs. Every quote, though, is checked in code against the contract text. If a quote isn't found, the contract is flagged with `Quoted text not found in the contract for: ...`.

**In the console:**

| Where | What you should see |
|---|---|
| **Firestore → agent-tasks-<suffix> → `jobs`** (`terraform output firestore_database`) | One document. Its fields: `status: "awaiting_review"`, `total: 6`, `completed: 6`, `flagged: 5`, `output_uri`. Open the `tasks` subcollection: 6 documents (`t001`–`t006`), each with `input_uri` (the task's input in the work bucket), `label` (the contract's file name), `status: "reviewed"`, `result` (findings, overall_risk, summary), `verdict`, `issues`. |
| **Cloud Run → Worker pools → agents-specialist → Metrics** | **Instance count** rising to 2 and falling back to 0. The CPU chart shows activity only while instances exist. |
| **Cloud Run → Worker pools → agents-specialist → Logs** | JSON log lines, one per contract, with `job_id`, `task_id`, `overall_risk`, `high`, `medium`. |
| **Cloud Run → Services → agents-crema → Logs** | `Recommended instances` for `agents-specialist` going 0 → 2 → 0. |
| **Pub/Sub → Subscriptions → agents-specialist → Metrics** | **Unacked messages** rising to 6 and draining to 0. **Oldest unacked message age** shows how long work waited for a worker. |
| **Logs Explorer**, query `resource.type="cloud_run_worker_pool" jsonPayload.job_id="<JOB_ID>"` | The whole job across the three worker pools, in order. |
| **Monitoring → Metrics Explorer**, metric `custom.googleapis.com/recommended_instance_count` | CREMA's recommended instances per worker pool. |

You can also upload a single contract, for example `samples/contract_review/contracts/01-customer-agreement-brightline-retail.md`. That's a job with one task.

---

## 2. Scaling under load

```sh
for i in $(seq 1 10); do gcloud storage cp samples/contract_review/cymbal-robotics-contracts.zip gs://$INBOX/load-$i.zip; done   # 10 jobs, 60 contracts
```

Watch **Backlog per agent**, **Worker pool instances**, and **CREMA requested instances** on the dashboard.

**Expect:**
- **coordinator:** backlog 10, scales to its maximum of **2** instances (concurrency 2 each), and unpacks the 10 sets in a few minutes.
- **specialist:** backlog climbs to about 60, scales to **10** instances (60 ÷ 4 per instance would need 15; the cap is 10), and works through the contracts in parallel.
- **evaluator:** follows behind the specialist pool. It might not reach its maximum of **5** instances, because reviews are quick (2 instances in a test run).
- **Jobs:** all 10 end as `awaiting_review`, and the outbox has 10 risk reports.
- **Afterwards:** every pool returns to 0.

**What to note:**
- Time from first upload to last file.
- Peak instances per pool.
- How long backlog waited before scale-up (Pub/Sub **Oldest unacked message age**).
- Cost: **Billing → Reports**, filtered to Cloud Run and Vertex AI.

Try changing `agents.specialist.max_instances` or `messages_per_instance`, bump `crema_config_version`, apply, and re-run to see the effect.

---

## 3. Idempotency: redelivery is safe

**3a. Same event twice.** Replay the exact Cloud Storage notification of a finished job. This simulates Pub/Sub redelivering it:

```sh
INBOX=$(terraform output -raw inbox_bucket)
OBJ=$(gcloud storage ls "gs://$INBOX/" | head -1 | sed "s|gs://$INBOX/||")
GEN=$(gcloud storage objects describe "gs://$INBOX/$OBJ" --format='value(generation)')
gcloud pubsub topics publish agents-intake --message='{}' \
  --attribute="eventType=OBJECT_FINALIZE,bucketId=$INBOX,objectId=$OBJ,objectGeneration=$GEN"
# then check the dashboard logs panel
```

**Expect:** the coordinator logs `tasks published {"published": 0}` and doesn't log `job created`. The job ID is derived from bucket, object, and generation, so the replay maps to the existing job and nothing is pending. No new tasks, results, or response file appear. In Firestore, `completed` still equals `total`.

Re-uploading the same file is different: every upload is a new object generation, so it correctly starts a **new** job.

**3b. Instance killed mid-work.** While test 2 is running, open **Cloud Run → Worker pools → agents-specialist** and edit it to reduce instances, or deploy a new revision (Edit & deploy → Deploy).

**Expect:** messages that the stopped instances were working on are redelivered (a `delivery_attempt` of 2 or more in the logs). The other instances pick them up. Jobs still complete with `completed == total` and one response file each.

---

## 4. Failure path and dead letters

Break the model on purpose:

```sh
# terraform.tfvars: model = "does-not-exist"
terraform apply
gcloud storage cp samples/contract_review/cymbal-robotics-contracts.zip gs://$INBOX/failure-test.zip
# then open logs_url and add: severity>=ERROR
```

**Expect:**
- The coordinator logs `task handler failed; nacking for retry`, with a stack trace ending in a model-not-found error. It retries with increasing backoff (10 s, then up to 600 s).
- After 10 attempts (`max_delivery_attempts`), the message moves to the DLQ:

  ```sh
  gcloud pubsub subscriptions pull agents-dlq --limit 5 --auto-ack
  ```

  It shows the original Cloud Storage event, with attributes such as `bucketId`, `objectId`, and the `CloudPubSubDeadLetterSourceSubscription`.
- The evaluator handles the dead letter (log: `dead letter handled`) and creates a job document with the status `failed` and a `failed_reason`, so the failure is visible in Firestore. Nothing is lost: the original upload is still in the inbox.
- When a **specialist or evaluator** task is dead-lettered instead, the evaluator records that task as failed with the verdict `needs_review` (log: `task failed`). The job still completes, and the report in the outbox lists the task as needing review, with the failure reason.

**In the console:**
- **Pub/Sub → Subscriptions → agents-coordinator → Metrics**: **Dead letter message count** = 1.
- **Pub/Sub → agents-dlq**: **Messages → Pull** shows the message.
- **Firestore → jobs**: the job has `status: failed`.

Restore `model`, apply, and re-upload to recover.

---

## 5. Model Armor (optional)

Enable it in `terraform.tfvars` and apply:

```hcl
enable_model_armor = true   # document screening; works with any model_location
```

```sh
terraform apply
gcloud storage cp samples/prompt-injection-test.md gs://$INBOX/
```

**Expect:**
- The coordinator logs `document blocked by Model Armor {"filters": ["pi_and_jailbreak", ...]}`.
- In Firestore, the job has `status: "blocked"`, `total: 0`, and `blocked_filters`.
- No task messages are published, so the specialist and evaluator pools stay at 0.
- The sample contract set still completes normally, so the screening doesn't block legitimate documents.

**In the console:**

| Where | What you should see |
|---|---|
| **Security → Model Armor** | The `agents-documents` template |
| **Firestore → agent-tasks-<suffix> → `jobs`** (`terraform output firestore_database`) | The blocked job: `status: "blocked"`, `blocked_reason`, `blocked_filters` |
| **Logs Explorer**, query `resource.type="cloud_run_worker_pool" jsonPayload.message:"Model Armor"` | Blocked documents and any blocked model calls |
| **Logs Explorer**, query `protoPayload.serviceName="modelarmor.googleapis.com"` or the Model Armor sanitization logs | Sanitization results |

The test document is blocked at the document layer, before any Gemini call.

**Inline screening of model calls** is a separate, optional layer (`model_armor_inline_screening = true`). It needs a regional `model_location` for every agent, and a model that's offered in that region. The default model, Gemini 3.8 Flash, is offered only on `global`, `us`, and `eu`, so choose another model first. To see this layer on its own, also set `model_armor_enforcement = "INSPECT_ONLY"` and check the Model Armor logs while the normal sample runs. The floor settings apply to every Gemini call in the project.

## 6. Model calls and traces in the console

Tracing is built into the agents and switched on by Terraform (`enable_tracing = true`, the default). After `terraform apply` and one job, everything below is in the Google Cloud console. No scripts.

**Traces: what each agent did, step by step**
1. Open **Trace Explorer** (`terraform output traces_url`, or the console menu **Observability → Trace Explorer**).
2. Filter by **Span name** `specialist task` (or `coordinator task`, `evaluator task`), or by the attribute `job_id`.
3. Click a trace. The waterfall shows:
   - `specialist task`: one message, with `job_id` and `task_id`.
   - Inside it, the ADK spans: the agent run (`invoke_agent`), each **Gemini call** (`call_llm`, with the model and token counts), and each **tool call** through the Cloud Storage MCP server (`execute_tool read_object`, `MCP send tools/call read_object`).
   - Pub/Sub subscribe and publish spans around the work.
4. Click a span to see its attributes. Click **Logs** in the trace details to see the log lines from that span; each log line carries the trace ID.

**Gemini usage: requests, latency, tokens**
- On the dashboard (`terraform output dashboard_url`), the row **Gemini requests per minute (by response code)**, **Gemini request latency, p95**, and **Gemini tokens per minute** shows every model call that the agents made. A `404` or `429` response code there means a wrong model location or a quota limit.
- For more detail, open **Metrics Explorer** and select **Vertex AI → Publisher Model → Model invocation count** (or **Token count**, **Model invocation latencies**).

**Logs linked to traces**
- In **Logs Explorer**, run `resource.type="cloud_run_worker_pool"`. Pipeline log lines have a trace icon. Click it to open the trace for that task.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Backlog > 0 for over 10 minutes, but instances stay 0 | CREMA isn't scaling | Check the **agents-crema** logs. A `PERMISSION_DENIED` usually means IAM propagation: wait, or re-run `terraform apply`. Config errors mean the parameter version is wrong; bump `crema_config_version` and apply. |
| CREMA logs show the old scaling limits | CREMA reads a pinned config version | Bump `crema_config_version` after changing `agents`. |
| Instances start, then logs show `ImportError` or crash at startup (the agents load at startup, so dependency errors appear immediately) | Library version mismatch (`requirements.txt` uses minimum versions) | Check the first log lines of the worker pool, pin versions in `app/requirements.txt`, and apply (this rebuilds the image). |
| `handler failed` with `403` or `PERMISSION_DENIED` on Vertex AI or `aiplatform` | Model access or IAM | Confirm the model ID is available in `model_location`, and that the agent service account has `roles/aiplatform.user`. |
| `handler failed` with `404 ... database` | Firestore isn't ready, or the name doesn't match | Check that **Firestore → agent-tasks-<suffix>** exists and that `FIRESTORE_DATABASE` is set on the worker pool. |
| Job stuck at `n/N done` with `n < N` | Some tasks are failing | Open `logs_url` with `severity>=ERROR`, and check `agents-dlq`. Failing tasks end in the DLQ after 10 attempts. |
| Job stuck in `assembling` | Writing to the outbox failed | Check the evaluator logs for a storage error. Any redelivered review message for that job retries the assembly. |
| Apply fails granting `roles/modelarmor.user` to the Agent Platform service agent | The service agent doesn't exist yet | Run `terraform apply` again. Making any Gemini call in the project also creates it |
| Apply fails: "Model Armor inline screening supports regional model endpoints only" | `model_armor_inline_screening = true` with a `global`, `us`, or `eu` model location | Set `model_location` to a region where your model is offered, or set `model_armor_inline_screening = false` |
| Gemini response code `404` on the dashboard, or `Publisher model ... was not found` in the logs | The model isn't offered in `model_location` (for example, Gemini 3.8 Flash is offered only on `global`, `us`, and `eu`) | Set `model_location = "global"`, or pick a model that's available in your region |
| Every job is `blocked` | Filters too strict for your documents | Raise `model_armor_confidence_level` to `HIGH`, or check `blocked_filters` on the job |
| Nothing happens after upload | The notification didn't fire, or the file type was skipped | Accepted file types are `.zip`, `.md`, and `.txt`. Others log `skipping unsupported file`. If you set `inbox_object_prefix`, upload under that prefix. |
| Dashboard charts are empty | No monitoring data yet | Wait a few minutes after the first message. Pub/Sub and log-based metrics only exist once there's traffic, and can lag by several minutes. |

## Clean up

```sh
terraform destroy
```

Buckets, Firestore, worker pools, and CREMA are all removed (deletion protection is off by default). The APIs stay enabled.
