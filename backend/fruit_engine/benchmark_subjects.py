"""Run a bounded, filename-blind development pilot. Manifest paths are relative to the CSV."""
import argparse
import csv
import json
from dataclasses import replace
from pathlib import Path
from threading import Event

from analysis_pipeline import Task, Target, analyze
from config import AnalysisOptions, Settings
from image_service import validate_upload
from research_service import GROUNDED


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--limit', type=int, choices=range(1, 11), default=5)
    parser.add_argument('--model')
    parser.add_argument('--profile', choices=['Standard','Accuracy-focused','Deep Analysis'], default='Accuracy-focused')
    parser.add_argument('--thinking', choices=['low','medium','high'], default='high')
    parser.add_argument('--verify', action='store_true')
    parser.add_argument('--split', choices=['validation', 'test'], default='validation')
    parser.add_argument('--field', choices=['outdoor_classification', 'research_classification', 'ordinal_classification'], default='outdoor_classification')
    args = parser.parse_args()
    settings = replace(Settings.load(), retries=0)
    options = AnalysisOptions(args.model or settings.model, args.profile, args.thinking, 'high',
                              customization=GROUNDED, verify=args.verify, split_bunches=False)
    with args.manifest.open(encoding='utf-8-sig') as source:
        rows = list(csv.DictReader(source))
    samples = [r for r in rows if r['verified'].lower() == 'true' and r['split'] == args.split]
    seen = set()
    with args.output.open('x', encoding='utf-8') as out:
        for row in samples[:args.limit]:
            path = args.manifest.parent / row['file']
            image = validate_upload(path.read_bytes(), 'target' + path.suffix.lower(), settings)
            if image.digest in seen:
                continue
            seen.add(image.digest)
            result = analyze(Task(Target((image,)), options, evaluation_task=args.field),
                             settings, Event())
            report = result.assessment
            entry = dict(digest=image.digest, label=row['label'], model=options.model,
                         prompt=result.prompt_version, profile=args.profile, thinking=args.thinking, calls=len(result.requests), error=result.error_kind, seconds=result.seconds,
                         prediction=getattr(report, args.field) if report else None,
                         identity=report.fruit_identification if report else None,
                         subject=report.subject_type if report else None,
                         flags=result.flags, tokens=sum((r.total_tokens or 0) for r in result.requests))
            print(json.dumps(entry), file=out, flush=True)
            print(row['label'], entry['prediction'], entry['error'], flush=True)
            if result.error and not report:
                print('API or pipeline failure. Inspect the environment before spending more quota.', flush=True)
                break


if __name__ == '__main__':
    main()
