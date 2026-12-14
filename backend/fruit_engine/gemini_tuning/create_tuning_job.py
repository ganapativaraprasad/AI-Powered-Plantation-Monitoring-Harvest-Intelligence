"""Preview, explicitly submit, or inspect a Google-managed tuning job."""

import argparse
import json
from pathlib import Path

from google import genai
from google.genai import types

BASE = "gemini-3.8-flash"


def client(project, location):
    return genai.Client(enterprise=True, project=project, location=location,
                        http_options=types.HttpOptions(api_version="v1"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--location", choices=["us", "eu"], default="us")
    sub = parser.add_subparsers(dest="command", required=True)
    start = sub.add_parser("create")
    start.add_argument("--train", required=True)
    start.add_argument("--validation", required=True)
    start.add_argument("--name", default="oil-palm-research-classes")
    start.add_argument("--approved-submit", action="store_true", help="Use only after the owner approves paid tuning")
    status = sub.add_parser("status")
    status.add_argument("--job", required=True)
    status.add_argument("--receipt", type=Path)
    args = parser.parse_args()

    if args.command == "create":
        if not all(item.startswith("gs://") and item.endswith(".jsonl") for item in (args.train, args.validation)):
            parser.error("Supply Cloud Storage JSONL URIs.")
        plan = {"project": args.project, "location": args.location, "base_model": BASE,
                "training": args.train, "validation": args.validation, "name": args.name}
        print(json.dumps(plan, indent=2))
        if not args.approved_submit:
            print("Preview only. No cloud resources contacted.")
            return
        with client(args.project, args.location) as api:
            job = api.tunings.tune(
                base_model=BASE, training_dataset=types.TuningDataset(gcs_uri=args.train),
                config=types.CreateTuningJobConfig(
                    validation_dataset=types.TuningValidationDataset(gcs_uri=args.validation),
                    tuned_model_display_name=args.name,
                ),
            )
        print(job.name)
        return

    with client(args.project, args.location) as api:
        job = api.tunings.get(name=args.job)
    state = str(job.state.value) if job.state else "unavailable"
    print(f"{job.name}: {state}")
    endpoint = job.tuned_model.endpoint if job.tuned_model else None
    base = (job.base_model or "").rsplit("/", 1)[-1]
    if args.receipt and state == "JOB_STATE_SUCCEEDED" and base == BASE and endpoint:
        with args.receipt.open("x", encoding="utf-8") as output:
            json.dump({"job": job.name, "state": state, "base_model": base, "endpoint": endpoint}, output, indent=2)
        print(f"Verified endpoint receipt: {args.receipt}")


if __name__ == "__main__":
    main()
