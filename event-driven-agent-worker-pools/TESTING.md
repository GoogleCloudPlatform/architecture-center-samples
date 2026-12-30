# Testing guide

These optional tests show how the sample behaves under load, when things fail, and when an upload is unsafe. First, [deploy the sample and run one job](README.md).

| Test | What it shows | Time |
| --- | --- | --- |
| [1. Scaling](#1-scaling) | Each agent type scales on its own backlog, then back to zero | 25 min |
| [2. Duplicate events](#2-duplicate-events) | The same event twice doesn't repeat work | 10 min |
| [3. Failures](#3-failures) | Failed work is retried, then recorded for a person | 20 min |
| [4. Unsafe uploads](#4-unsafe-uploads) | Model Armor blocks a prompt injection | 10 min |
| [5. Traces](#5-traces) | Every agent step, model call, and tool call | 5 min |

Run the commands from the sample folder. Set these variables first:

```bash
INBOX=$(terraform output -raw inbox_bucket)
OUTBOX=$(terraform output -raw outbox_bucket)
```

These links show what's happening during each test:

| Command | Shows |
| --- | --- |
| `terraform output dashboard_url` | Backlog, instances, dead letters, and logs |
| `terraform output firestore_url` | Each job and its tasks |
| `terraform output logs_url` | Agent logs. Add `severity>=ERROR` to see only failures |

## What a normal job looks like

The sample contracts create one job with six tasks. In a test run with the default settings, the report was ready 20 minutes after the upload:

| Time after upload | Event | Log message |
| --- | --- | --- |
| 6 min | The coordinator starts and creates six tasks | `job created`, `tasks published` |
| 11 min | Two specialist instances start and review the contracts | `task completed` (six times) |
| 19 min | The evaluator starts and checks the reviews | `task reviewed` (six times) |
| 20 min | The evaluator writes the report | `result assembled` |

Most of the wait is the 3.5 to 4.5 minutes that Cloud Monitoring takes to report each backlog to the autoscaler.

Expect about five contracts to be marked **NEEDS LAWYER REVIEW**:

- The **customer**, **supplier**, and **software license** agreements contain risky clauses, such as termination on a change of control or unlimited liability.
- The **NDA** and the **office lease** have no limitation-of-liability clause, which the playbook rates as high risk. To change that rule, edit `knowledge-base/contract_review/limitation-of-liability.md` and run `terraform apply`.

The **logistics** agreement is usually approved.

## 1. Scaling

Upload the contracts 10 times, which creates 10 jobs and 60 tasks:

```bash
for i in $(seq 1 10); do gcloud storage cp contracts.zip gs://$INBOX/load-$i.zip; done
```

**Expect:** on the dashboard, the coordinator scales to 2 instances and the specialist to its maximum of 10. The evaluator needs fewer, because its reviews are quick. All 10 reports are in the outbox after about 15 minutes, and every agent then returns to zero.

## 2. Duplicate events

Pub/Sub can deliver a message more than once. Send the upload event of a finished job again:

```bash
GEN=$(gcloud storage objects describe gs://$INBOX/contracts.zip --format='value(generation)')
gcloud pubsub topics publish agents-intake --message='{}' \
  --attribute="eventType=OBJECT_FINALIZE,bucketId=$INBOX,objectId=contracts.zip,objectGeneration=$GEN"
```

**Expect:** the coordinator logs `tasks published` with `"published": 0`, and no new job or report appears. Uploading the file again is different: that's a new version of the file, so it starts a new job.

## 3. Failures

Add a model that doesn't exist to `terraform.tfvars`, and apply it:

```hcl
model = "does-not-exist"
```

```bash
terraform apply
gcloud storage cp contracts.zip gs://$INBOX/failure-test.zip
```

**Expect:**

- The coordinator logs `task handler failed; nacking for retry` and tries 10 times, waiting longer between attempts.
- The message then moves to the dead-letter topic. The evaluator logs `dead letter handled`, and the job's status in Firestore becomes `failed`, with the reason.

If a specialist or evaluator task fails instead, the job still finishes, and the report lists that contract as needing review.

Remove the `model` line and run `terraform apply` to recover.

## 4. Unsafe uploads

Add this line to `terraform.tfvars`:

```hcl
enable_model_armor = true
```

Then apply it, and upload a document that contains a prompt injection:

```bash
terraform apply
gcloud storage cp samples/prompt-injection-test.md gs://$INBOX/
```

**Expect:** the coordinator logs `document blocked by Model Armor`, and the job's status in Firestore is `blocked`. No agent reads the document. The sample contracts still work as before.

**Screening every model call** is a separate option, `model_armor_inline_screening = true`. It needs a regional `model_location` and a model that's offered in that region, so it doesn't work with the default model. It also applies to every Gemini call in the project, not only to this sample.

## 5. Traces

Open the link from `terraform output traces_url`, and select a span named `specialist task`. The trace shows the agent run, each Gemini call with its token count, and each playbook lookup through the Cloud Storage MCP server. Select **Logs** to see the matching log lines.
