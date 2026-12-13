#!/usr/bin/env python3
"""Maintainer tool: rebuild hooks/aws_read_operations.json, the AWS CLI operations Groundwork treats as read-only.

Source: AWS's Service Reference (https://servicereference.us-east-1.amazonaws.com/), read over the network by this
script only; hooks read the committed file and never use the network. An operation is listed when AWS maps it to an
SDK method and every action that authorizes it is neither `IsWrite` nor `IsPermissionManagement`. Anything else is
left out, and the gate asks for what is not listed.

Usage: refresh_aws_operations.py [--check] [SERVICE...]
  SERVICE   Service Reference names (IAM prefixes) that replace the committed list
  --check   print what would change and exit 1 when the file is out of date; write nothing
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

BASE = "https://servicereference.us-east-1.amazonaws.com/"
TARGET = Path(__file__).resolve().parent.parent / "hooks" / "aws_read_operations.json"
CLI_NAMES = {"config": "configservice", "codedeploy": "deploy", "s3": "s3api"}  # SDK client name -> CLI command
ENCRYPTION = "kms"  # an operation may also need key access; that alone does not make it a change
SERVICES = """access-analyzer account acm acm-pca airflow apigateway application-autoscaling athena autoscaling backup
batch budgets ce cloudformation cloudfront cloudtrail cloudwatch codebuild codecommit codedeploy codepipeline
cognito-idp compute-optimizer config cost-optimization-hub cur datasync directconnect dms ds dynamodb ebs ec2
ecr ecs eks elasticache elasticbeanstalk elasticfilesystem elasticloadbalancing elasticmapreduce es events firehose fms
fsx globalaccelerator glue guardduty health iam identitystore imagebuilder inspector2 kafka kinesis kms lambda
license-manager logs macie2 mq network-firewall networkmanager oam organizations osis pipes ram rds redshift
resource-explorer-2 resource-groups route53 route53domains route53resolver s3 savingsplans scheduler secretsmanager
securityhub servicecatalog servicediscovery servicequotas ses shield sns sqs ssm sso states sts support synthetics tag
transfer trustedadvisor vpc-lattice wafv2 workspaces xray""".split()


def fetch(path: str):
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        return json.load(r)


def read_only(op: dict, service: str, actions: dict) -> bool:
    """True when the actions that authorize `op` are known and change nothing. `actions`: {(service, name): bool}.
    When the service has an action of the operation's own name, that action says what the operation does, and another
    service's action (passing a role, viewing billing) is only a precondition."""
    needed = [(a["Service"], a["Name"]) for a in op.get("AuthorizedActions", [])]
    needed = [n for n in needed if n[0] != ENCRYPTION or service == ENCRYPTION]
    own = [n for n in needed if n[0] == service]
    if (service, op["Name"]) in own:
        needed = own
    return bool(own) and all(actions.get(n) is True for n in needed)


def build(services: list[str], get=fetch) -> dict:
    docs = {s: get(f"v1/{s}/{s}.json") for s in services}
    others = {a["Service"] for d in docs.values() for o in d.get("Operations", []) for a in o.get("AuthorizedActions", [])}
    published = {x["service"] for x in get("")}
    known = {**docs, **{s: get(f"v1/{s}/{s}.json") for s in sorted((others & published) - set(docs))}}
    actions = {}
    for s, doc in known.items():
        for a in doc.get("Actions", []):
            p = (a.get("Annotations") or {}).get("Properties") or {}
            # a property that is missing is unknown, never read-only
            actions[(s, a["Name"])] = p.get("IsWrite") is False and p.get("IsPermissionManagement") is False
    reads: dict[str, set] = {}
    for s, doc in docs.items():
        for op in doc.get("Operations", []):
            if not read_only(op, s, actions):
                continue
            for sdk in op.get("SDK", []):
                if sdk.get("Package") == "Boto3":
                    name = CLI_NAMES.get(sdk["Name"], sdk["Name"])
                    reads.setdefault(name, set()).add(sdk["Method"].replace("_", "-"))
    return {"source": BASE, "services": sorted(services), "read": {k: sorted(v) for k, v in sorted(reads.items())}}


def main(argv: list[str]) -> int:
    check = "--check" in argv
    services = [a for a in argv if not a.startswith("-")]
    current = json.loads(TARGET.read_text()) if TARGET.is_file() else {}
    data = build(services or current.get("services") or SERVICES)
    if check:
        old = {(s, o) for s, ops in current.get("read", {}).items() for o in ops}
        new = {(s, o) for s, ops in data["read"].items() for o in ops}
        for sign, items in (("+", new - old), ("-", old - new)):
            for s, o in sorted(items):
                print(f"{sign} {s} {o}")
        return 1 if old != new else 0
    TARGET.write_text(json.dumps(data, indent=0) + "\n")
    print(f"{TARGET}: {sum(map(len, data['read'].values()))} read-only operations in {len(data['read'])} services")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
