# Operating the service

What the owner of a running deployment checks and does. Setting it up is in
[deploying.md](deploying.md). Commands use the names fixed in
`infra/main.tf`.

## Who does what

The owner approves each release, holds `infra/terraform.tfvars` and the
Terraform state, and receives the budget emails. Reviewers
in accounts payable work the review queue: they correct, approve or reject each flagged document.

## Health

`GET /health` answers 200 when the app is up and its database responds, and 503 when the database
doesn't. The startup probe, Docker and the deploy workflow use it.

## What to look at

- **The review queue:** documents waiting for a person, each with its reasons.
- **Logs:** one JSON object per line, naming documents by ID: flagged with reasons, posted, or failed.
- **The `extracted_documents` table:** status, reasons, latency and cost of each document.
  `erp_entries` holds what was posted.

Follow the app's logs live:

```sh
az containerapp logs show --name ca-ledgerextract-azure-docai --resource-group rg-ledgerextract-azure-docai \
  --container app --follow
```

Or list the last day's warnings and errors, in the Log Analytics workspace `log-ledgerextract-azure-docai` (30 days are
kept):

```kusto
ContainerAppConsoleLogs_CL
| where TimeGenerated > ago(1d) and ContainerAppName_s == "ca-ledgerextract-azure-docai"
| extend entry = parse_json(Log_s)
| where tostring(entry.level) in ("WARNING", "ERROR")
| project TimeGenerated, level = tostring(entry.level), message = tostring(entry.message)
```

## Alerts

Both go to `budget_contact_emails`:

- **Failures:** every 15 minutes, Azure searches the last 30 minutes of logs for a failed extraction, a failed ERP post or an error.
  It sends one email when it finds any, then another when they stop. Failures in between send no
  further emails.
- **Budget:** at 50% and 100% of the monthly amount.

To see what set off the failure alert, run its search:

```kusto
ContainerAppConsoleLogs_CL
| where TimeGenerated > ago(1d) and ContainerAppName_s == "ca-ledgerextract-azure-docai"
| where Log_s contains '"level": "ERROR"'
    or Log_s contains '"message": "provider error'
    or Log_s contains '"message": "extraction failed'
    or Log_s contains '"message": "ERP post failed'
| project TimeGenerated, Log_s
```

The alert reads the app's own log. It can't see an app that doesn't start, or requests that never
reach it.

## When something is wrong

| Sign | Likely cause | What to do |
|---|---|---|
| `/health` answers 503 | The database container is down or still starting | Read its log: the command above with `--container postgres` |
| The first request takes long | The app was asleep and is starting | Wait; it sleeps when idle to save cost |
| Data has disappeared | The app restarted or went to sleep | Expected, see "Limits to know" |
| "extraction failed, sending to review" in the log | OCR or the model is down, or a key is wrong | The documents wait in the queue; check the keys (below) |
| "ERP post failed" in the log | The accounting system refused or timed out | Nothing was posted; approve the document again |
| Far more documents than usual need review | A supplier changed its layout, or scans got worse | Compare the reasons in the queue |

## Pause automation (kill switch)

Set `AUTOMATION_PAUSED=true` to stop automated actions within about a minute, without building or deploying a new image.

- **What stops:** new documents are not read, extracted or posted to the ERP; text and file submissions get HTTP 503 and the sender keeps the document.
- **What keeps working:** reading documents, purchase orders and ERP entries, and human review or rejection of documents already waiting.

In Azure, change the setting on the running app (this starts a new revision of the same image):

```bash
az containerapp update --name <app-name> --resource-group <resource-group> \
  --set-env-vars AUTOMATION_PAUSED=true
```

Also set `automation_paused = true` in your `terraform.tfvars`, so the next `terraform apply` keeps it paused. Set both back to `false` to resume. `GET /health` reports `"automation": "paused"` while the switch is on.

## Rolling back

Every release has an image tagged with its commit. Point the app at the last good one:

```sh
az containerapp update --name ca-ledgerextract-azure-docai --resource-group rg-ledgerextract-azure-docai \
  --container-name app --image ghcr.io/<github-owner>/ledgerextract-azure-docai:sha-<first 7 characters of the commit>
```

This starts a new replica with an empty database, which the older image sets up itself, so there
are no migrations to undo. Save any data you need first.

## Changing keys

A running app keeps its old secrets until it is restarted. After any change below:

```sh
az containerapp revision list --name ca-ledgerextract-azure-docai --resource-group rg-ledgerextract-azure-docai \
  --query "[].name" --output tsv
az containerapp revision restart --name ca-ledgerextract-azure-docai --resource-group rg-ledgerextract-azure-docai \
  --revision <name>
```

A restart also empties the database.

| Key | How |
|---|---|
| API key | Run `terraform -chdir=infra apply -replace=random_password.api_key`, then restart. Read the new key with `terraform -chdir=infra output -raw api_key`. |
| Azure OpenAI | Regenerate the key on the Azure OpenAI resource, set `azure_openai_api_key` in `terraform.tfvars`, apply, restart. |
| Azure Document Intelligence | The same, with `azure_docintel_api_key`. |
| Database passwords | `terraform -chdir=infra apply -replace=random_password.db_admin` `-replace=random_password.db_app`, then restart: the new, empty database is created with the new password. |

GitHub signs in to Azure without a stored password, so there is no deployment key to change.

## Limits to know

- **The database is temporary.** Postgres runs beside the app, and its data is lost at every
  restart, release and idle spell. Move to Azure Database for PostgreSQL before keeping data that
  matters: it also brings automatic backups, which this setup doesn't have.
- **One replica.** A second one would have its own, separate database. How much load one replica
  takes has not been tested.
- **Original files aren't stored,** so a reviewer sees the scan only in the tab that uploaded it.
