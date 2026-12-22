# Operating the service

What the owner of a running deployment checks and does. Setting it up is in the
[README](../README.md#deploy-to-azure). Commands use the names fixed in
`infra/main.tf`.

## Who does what

The owner approves each release, holds the bootstrap API key, `infra/terraform.tfvars` and the
Terraform state, and receives the
budget emails. The person using the AI assistant approves every return and cancellation.

## Health

`GET /health` answers 200 when the app is up and its database responds, and 503 when the database
doesn't. The startup probe, Docker and the deploy workflow use it.

## What to look at

- **Logs:** one JSON object per line. Every tool call writes a `tool call` line with its request ID,
  caller, tool, latency and outcome.
- **The `audit_log` table:** who called which tool, with what arguments and result. The app can add
  rows but not change them. An error shown to a client carries the request ID to look up here.

Follow the app's logs live:

```sh
az containerapp logs show --name ca-storeops-mcp --resource-group rg-storeops-mcp \
  --container app --follow
```

Or list the last day's warnings and errors, in the Log Analytics workspace `log-storeops-mcp` (30 days are
kept):

```kusto
ContainerAppConsoleLogs_CL
| where TimeGenerated > ago(1d) and ContainerAppName_s == "ca-storeops-mcp"
| extend entry = parse_json(Log_s)
| where tostring(entry.level) in ("WARNING", "ERROR")
| project TimeGenerated, level = tostring(entry.level), message = tostring(entry.message)
```

## Alerts

Both go to `budget_contact_emails`:

- **Failures:** every 15 minutes, Azure searches the last 30 minutes of logs for a tool that broke or another error.
  It sends one email when it finds any, then another when they stop. Failures in between send no
  further emails.
- **Budget:** at 50% and 100% of the monthly amount.

To see what set off the failure alert, run its search:

```kusto
ContainerAppConsoleLogs_CL
| where TimeGenerated > ago(1d) and ContainerAppName_s == "ca-storeops-mcp"
| where Log_s contains '"level": "ERROR"'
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
| A client gets 401 | The key is missing, wrong or revoked | Check the client's configuration, then the key (below) |
| A client gets 429 | It passed the limit for its key | Raise `RATE_LIMIT_PER_MINUTE` only if the traffic is genuine |
| "tool failed" in the log | An unexpected error inside a tool | Find the stack trace by its request ID |

## Pause automation (kill switch)

Set `AUTOMATION_PAUSED=true` to stop automated actions within about a minute, without building or deploying a new image.

- **What stops:** every write tool (order notes, return and cancel previews, and confirmations) refuses with "changes are paused", and the refusal is written to the audit log.
- **What keeps working:** all read tools (customers, orders, stock), API-key checks and the health check.

In Azure, change the setting on the running app (this starts a new revision of the same image):

```bash
az containerapp update --name <app-name> --resource-group <resource-group> \
  --set-env-vars AUTOMATION_PAUSED=true
```

Also set `automation_paused = true` in your `terraform.tfvars`, so the next `terraform apply` keeps it paused. Set both back to `false` to resume. `GET /health` reports `"automation": "paused"` while the switch is on.

## Rolling back

Every release has an image tagged with its commit. Point the app at the last good one:

```sh
az containerapp update --name ca-storeops-mcp --resource-group rg-storeops-mcp \
  --container-name app --image ghcr.io/<github-owner>/storeops-mcp:sha-<first 7 characters of the commit>
```

This starts a new replica with an empty database, which the older image sets up itself, so there
are no migrations to undo. Save any data you need first.

## Changing keys

A running app keeps its old secrets until it is restarted. After any change below:

```sh
az containerapp revision list --name ca-storeops-mcp --resource-group rg-storeops-mcp \
  --query "[].name" --output tsv
az containerapp revision restart --name ca-storeops-mcp --resource-group rg-storeops-mcp \
  --revision <name>
```

A restart also empties the database.

| Key | How |
|---|---|
| Bootstrap API key | Set a new `bootstrap_api_key`, apply, restart, then update the clients and the GitHub secret `STOREOPS_API_KEY`. The old one stops working, because the new database only knows the new key. |
| Database passwords | `terraform -chdir=infra apply -replace=random_password.db_admin` `-replace=random_password.db_read` `-replace=random_password.db_write`, then restart: the new, empty database is created with the new password. |

GitHub signs in to Azure without a stored password, so there is no deployment key to change.

## Limits to know

- **The database is temporary.** Postgres runs beside the app, and its data is lost at every
  restart, release and idle spell. Move to Azure Database for PostgreSQL before keeping data that
  matters: it also brings automatic backups, which this setup doesn't have.
- **One replica.** A second one would have its own, separate database. How much load one replica
  takes has not been tested.
- **The rate limit is per replica** and kept in memory, so it starts again at each restart.
