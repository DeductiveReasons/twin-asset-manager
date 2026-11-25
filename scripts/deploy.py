"""Deploys the asset manager to AWS: applies the Terraform in infra/, builds the page and publishes it.

    aws login --profile cdp
    python scripts/deploy.py --profile cdp            everything
    python scripts/deploy.py --profile cdp --ui       only the page (after changing something in ui/)
    python scripts/deploy.py --profile cdp --plan     what Terraform would change, and stop

Terraform can't read `aws login` sessions, so the profile's credentials are handed to it through the environment."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "infra" / "build"


def sh(cmd, **kw):
    subprocess.check_call(cmd, shell=isinstance(cmd, str), **kw)


def credentials(profile):
    env = dict(os.environ)
    if profile:
        got = json.loads(subprocess.check_output(["aws", "configure", "export-credentials", "--profile", profile, "--format", "process"], text=True))
        env.update(AWS_ACCESS_KEY_ID=got["AccessKeyId"], AWS_SECRET_ACCESS_KEY=got["SecretAccessKey"], AWS_SESSION_TOKEN=got.get("SessionToken", ""))
        env.pop("AWS_PROFILE", None)
    return env


def outputs(env):
    raw = subprocess.check_output(["terraform", f"-chdir={ROOT / 'infra'}", "output", "-json"], text=True, env=env)
    return {k: v["value"] for k, v in json.loads(raw).items()}


def publish(env):
    o = outputs(env)
    sh("npm install --no-audit --no-fund", cwd=ROOT / "ui")
    sh("npm run build", cwd=ROOT / "ui")
    dist = ROOT / "ui" / "dist"
    (dist / "config.json").write_text(json.dumps({"auth": "cognito", "cognito_domain": o["cognito_domain"], "client_id": o["cognito_client_id"]}))
    aws = ["aws", "--region", o["region"]]
    sh(aws + ["s3", "sync", str(dist), f"s3://{o['ui_bucket']}", "--delete", "--cache-control", "public,max-age=31536000,immutable",
              "--exclude", "index.html", "--exclude", "config.json"], env=env)
    for name in ("index.html", "config.json"):
        sh(aws + ["s3", "cp", str(dist / name), f"s3://{o['ui_bucket']}/{name}", "--cache-control", "no-cache"], env=env)
    sh(aws + ["cloudfront", "create-invalidation", "--distribution-id", o["distribution_id"], "--paths", "/index.html", "/config.json"], env=env, stdout=subprocess.DEVNULL)
    (dist / "config.json").unlink()  # the local server has no sign-in
    print(f"Published: {o['site_url']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", default="", help="the AWS CLI profile (default: credentials from the environment)")
    ap.add_argument("--ui", action="store_true", help="only build and publish the page")
    ap.add_argument("--plan", action="store_true", help="show what Terraform would change, and stop")
    args = ap.parse_args()
    env = credentials(args.profile)
    if not args.ui:
        BUILD.mkdir(parents=True, exist_ok=True)
        tf = ["terraform", f"-chdir={ROOT / 'infra'}"]
        sh(tf + ["init", "-input=false"], env=env)
        if args.plan:
            sh(tf + ["plan", "-input=false"], env=env)
            return
        sh(tf + ["apply", "-input=false", "-auto-approve"], env=env)
    publish(env)


if __name__ == "__main__":
    main()
