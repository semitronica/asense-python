"""AWS Lambda entry point for asense_report.py.

Secrets are read from one AWS Secrets Manager secret (a JSON object with
ASENSE_API_KEY and, if your mail server needs a login, SMTP_USER and
SMTP_PASSWORD). Everything else comes from the function's environment.
"""

import json
import os

import asense_report


def load_secret(secret_arn, client=None):
    if client is None:
        import boto3  # included in the Lambda runtime image
        client = boto3.client("secretsmanager")
    return json.loads(client.get_secret_value(SecretId=secret_arn)["SecretString"])


def lambda_handler(event, context, secrets_client=None):
    env = dict(os.environ)
    arn = env.get("SECRET_ARN")
    if arn:
        env.update({k: str(v) for k, v in load_secret(arn, secrets_client).items()})
    # With "fail on silent" the run ends in an error, so Lambda's Errors metric
    # (and any alarm on it) shows a silent device.
    code = asense_report.run(env, fail_on_silent=env.get("FAIL_ON_SILENT", "true") == "true")
    if code:
        raise RuntimeError(f"asense report finished with status {code}")
    return {"status": "ok"}
