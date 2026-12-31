# Run it yourself: a daily Asense report in your own account

`asense_report.py` reads the last 24 hours of hourly summaries (`data` table) for the devices you list and emails a short report: records per device, the time of the last record, temperature range, highest acceleration, tilt change, and a flag for any device that has gone silent. It runs wherever you schedule it. Asense runs nothing for you, and the logs are yours.

Pick one template. All of them read the same settings.

| Template | Folder | Runs on |
|---|---|---|
| GitHub Actions | `github-actions/` | GitHub's runners, free for small jobs |
| cron | `cron/` | any Linux or macOS machine you keep on |
| AWS Lambda (SAM) | `lambda-sam/` | your AWS account, on an EventBridge schedule |
| Docker | `docker/` | any container host or scheduler |

## Settings (environment variables)

| Name | Meaning | Default |
|---|---|---|
| `ASENSE_API_KEY` | your API key | required |
| `ASENSE_DEVICES` | comma-separated device ids | required |
| `REPORT_HOURS` | hours to look back | 24 |
| `SILENT_HOURS` | flag a device with no record for this long | 3 |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY` | mail server; `SMTP_SECURITY` is `starttls`, `ssl` or `none` | port 587, `starttls` |
| `SMTP_USER`, `SMTP_PASSWORD` | mail login, if the server needs one | none |
| `MAIL_FROM`, `MAIL_TO` | sender and recipient (`MAIL_TO` may hold several addresses separated by commas) | required |

Try it first without sending anything:

```bash
pip install "git+https://github.com/semitronica/asense-python.git"
export ASENSE_API_KEY=... ASENSE_DEVICES=ASENSE00000005
python asense_report.py --dry-run
```

`--fail-on-silent` makes the run exit with status 3 when a device is silent, so GitHub, cron mail or a Lambda alarm shows it as a failure.

## Keys

Put the API key and the mail password in the platform's secret store (GitHub secrets, a `chmod 600` env file, AWS Secrets Manager). Never commit them. The job needs read access to your own devices only.

## Tests

`pytest` in the repository root runs the report logic and the Lambda handler against recorded fixtures, with no network. The workflow, the SAM template and the shell script pass `actionlint`, `cfn-lint` and `bash -n`. The two Dockerfiles have not been built in CI yet.
