"""Run a controlled comparison with each machine's local Gemini configuration.

From the repository root, run the smoke test with no image arguments. For a
field comparison, supply the same original files and capture date on both
machines. The two supplied images are sent to the configured Gemini project.

Example:
  python -m backend.compare_gemini run --out prasad.json
  python -m backend.compare_gemini run --top overhead.jpg --fruit bunch.jpg --capture-date 2026-12-14 --runs 2 --out prasad.json
  python -m backend.compare_gemini compare prasad.json akash.json
"""
import argparse
from datetime import date
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import json
from pathlib import Path
from platform import python_version
from subprocess import check_output
from time import perf_counter

from PIL import Image

from backend.app.analysis import Run
from backend.app.engine import AnalysisError
from backend.app.main import create_app
from backend.app.settings import ROOT, Settings
from backend.tree_count.gemini import DEFAULT_MODEL, GeminiFailure
from backend.tree_count.telemetry import TreeTelemetry


def checksum(content):
    return sha256(content).hexdigest()


def code_signature(*folders):
    """Fingerprint tracked source, prompts, and knowledge across Git line endings."""
    digest = sha256()
    names = check_output(["git", "ls-files", "-z", "--", *folders], cwd=ROOT).decode().split("\\0")
    for name in sorted(filter(None, names)):
        path = ROOT / name
        if "tests" in path.parts or path.suffix not in {".py", ".txt", ".md", ".json"}:
            continue
        digest.update(name.encode() + b"\\0" + path.read_bytes().replace(b"\\r\\n", b"\\n") + b"\\0")
    return digest.hexdigest()


def image_data(path, view):
    if path is not None:
        return path.name, path.read_bytes()
    # Fixed PPM bytes avoid encoder differences between systems. Normalize to PNG
    # below using PIL, then hash the actual bytes sent into each analysis path.
    color = (185, 185, 185) if view == "top" else (152, 152, 152)
    image = Image.new("RGB", (192, 192), color)
    stream = BytesIO()
    image.save(stream, format="PNG", compress_level=0)
    return f"synthetic-{view}.png", stream.getvalue()


def capture_tree(provider, name, content):
    start = perf_counter()
    telemetry = TreeTelemetry(lambda _stage: None)
    try:
        with provider.batch() as batch:
            result = batch.analyze("benchmark", {"_id": "overhead", "name": name, "digest": checksum(content)},
                                   content, telemetry=telemetry)
        return {"status": "completed", "reported_model": result.model_version,
                "prompt_version": result.prompt_version, "count": result.total_tree_count,
                "species": result.tree_counts_by_type, "partial": result.partial_tree_count,
                "uncertain": result.uncertain_detection_count, "annotation_generated": bool(result.annotation_jpeg),
                "seconds": round(perf_counter()-start, 2), "requests": telemetry.requests}
    except GeminiFailure as error:
        return {"status": "failed", "message": str(error), "seconds": round(perf_counter()-start, 2),
                "requests": telemetry.requests}


def capture_fruit(engine, name, content, config, capture_date):
    start = perf_counter()
    try:
        config = engine.resolve_config(config)
        result = engine.analyze([engine.validate(content, name)], config, capture_date)
    except (AnalysisError, ValueError) as error:
        return {"status": "failed", "message": str(error), "seconds": round(perf_counter()-start, 2)}
    report = result.get("assessment") or {}
    intelligence = result.get("fruit_intelligence") or {}
    return {
        "status": "failed" if result.get("error") else "completed", "error_kind": result.get("error_kind"),
        "message": result.get("error"), "served_model": result.get("serving_model"),
        "prompt_version": result.get("prompt_version"), "condition": intelligence.get("fruit_condition"),
        "identification": report.get("fruit_identification"), "severity": report.get("severity"),
        "maturity": result.get("validated_maturity"), "harvest_status": result.get("validated_harvest_status"),
        "readiness": result.get("harvest_disposition"), "requires_review": result.get("requires_review"),
        "seconds": round(perf_counter()-start, 2),
        "requests": [{key: request.get(key) for key in
                      ("stage", "requested_model", "serving_model", "seconds", "total_tokens", "retry")}
                     for request in result.get("requests", [])],
    }


def run(args):
    if bool(args.top) != bool(args.fruit):
        raise SystemExit("Supply both --top and --fruit, or omit both for the synthetic smoke test.")
    inputs = {view: image_data(path, view) for view, path in (("top", args.top), ("fruit", args.fruit))}
    settings = Settings()
    app = create_app(settings)
    provider, engine = app.state.tree, app.state.engine
    if not provider or provider.name != "gemini" or provider.configuration_error:
        raise SystemExit("Enable the Gemini tree provider and set your local API key before running.")
    key_settings = engine.settings()
    config = Run(survey_id="benchmark", image_ids=["fruit"], mode="single", model=args.fruit_model,
                 customization="Standard Gemini", verify=args.verify, thinking="low", media="high")
    comparison = {
        "inputs": {view: {"bytes_sha256": checksum(data), "name_sha256": checksum(name.encode())}
                   for view, (name, data) in inputs.items()},
        "capture_date": args.capture_date.isoformat(), "runs": args.runs,
        "tree_model": DEFAULT_MODEL,
        "fruit_settings": config.model_dump(exclude={"survey_id", "image_ids"}),
        "analysis_codes": {"tree": code_signature("backend/tree_count"),
                           "fruit": code_signature("backend/fruit_engine"),
                           "adapter": code_signature("backend/app")},
        "dependencies": {name: version(name) for name in ("google-genai", "Pillow", "opencv-python-headless", "pydantic")},
        "fruit_limits": key_settings.limits(args.fruit_model), "fruit_max_retries": key_settings.retries,
        "fruit_image_limits": [key_settings.max_mb, key_settings.max_megapixels, key_settings.max_side],
    }
    result = {
        "commit": check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "python": python_version(), "tree_key_source": "override" if settings.tree_gemini_api_key else "shared",
        "synthetic": not args.top, "comparison": comparison, "runs": [],
    }
    with args.out.open("x", encoding="utf-8") as output:
        for attempt in range(args.runs):
            tree = capture_tree(provider, *inputs["top"])
            fruit = capture_fruit(engine, *inputs["fruit"], config, args.capture_date)
            result["runs"].append({"tree": tree, "fruit": fruit})
            print(f"Run {attempt+1}: tree {tree['status']}, fruit {fruit['status']}", flush=True)
        json.dump(result, output, indent=2)
        output.write("\\n")
    print(f"Saved comparison report to {args.out}")


def compare(args):
    left, right = [json.loads(path.read_text(encoding="utf-8")) for path in args.reports]
    differences = [key for key in left["comparison"].keys() | right["comparison"].keys()
                   if left["comparison"].get(key) != right["comparison"].get(key)]
    print("Different comparison inputs: " + (", ".join(sorted(differences)) or "none"))
    for path, report in zip(args.reports, (left, right)):
        print(f"{path.name} commit={report['commit'][:12]} tree_key={report['tree_key_source']}")
        for index, record in enumerate(report["runs"], 1):
            tree, fruit = record["tree"], record["fruit"]
            print(f"  {index}. tree={tree['status']} count={tree.get('count')} model={tree.get('reported_model')}; "
                  f"fruit={fruit['status']} model={fruit.get('served_model')} condition={fruit.get('condition')} "
                  f"maturity={fruit.get('maturity')} readiness={fruit.get('readiness')}")
            for outcome in (tree, fruit):
                if outcome["status"] != "completed":
                    print(f"     {outcome.get('message') or outcome.get('error_kind')}")
    return int(bool(differences))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    runner = sub.add_parser("run")
    runner.add_argument("--top", type=Path)
    runner.add_argument("--fruit", type=Path)
    runner.add_argument("--capture-date", type=date.fromisoformat, default=date(2026, 12, 14))
    runner.add_argument("--fruit-model", default=DEFAULT_MODEL)
    runner.add_argument("--runs", type=int, choices=range(1, 6), default=1)
    runner.add_argument("--verify", action="store_true")
    runner.add_argument("--out", type=Path, required=True)
    comparison = sub.add_parser("compare")
    comparison.add_argument("reports", nargs=2, type=Path)
    args = parser.parse_args()
    return run(args) if args.action == "run" else compare(args)


if __name__ == "__main__":
    raise SystemExit(main())
