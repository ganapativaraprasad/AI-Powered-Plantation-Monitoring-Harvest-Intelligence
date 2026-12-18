"""Summarize a benchmark JSONL file. Errors count against end-to-end accuracy."""
import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import mean


def summarize(rows):
    positive = [r for r in rows if r['label'] != 'unrelated']
    negative = [r for r in rows if r['label'] == 'unrelated']
    matrix = {}
    metrics = {}
    for label in sorted({r['label'] for r in positive}):
        counts = Counter((r['prediction'] or 'request_failed') for r in positive if r['label'] == label)
        matrix[label] = dict(counts)
        tp = counts[label]
        predicted = sum(r['prediction'] == label for r in positive)
        recall = tp / sum(counts.values())
        precision = tp / predicted if predicted else 0.0
        metrics[label] = dict(support=sum(counts.values()), precision=precision, recall=recall,
                              f1=2*precision*recall/(precision+recall) if tp else 0.0)
    completed = [r for r in rows if not r['error']]
    neg_completed = [r for r in negative if not r['error']]
    pos_completed = [r for r in positive if not r['error']]
    def identifies_fruit(row):
        return row['identity'] == 'oil palm' and row['subject'] not in {'unknown','unrelated'}
    return dict(attempts=len(rows), completed=len(completed),
                schema_valid_completions=len(completed), errors=dict(Counter(r['error'] for r in rows if r['error'])),
                accuracy=mean(r['label']==r['prediction'] for r in positive) if positive else None,
                macro_f1=mean(c['f1'] for c in metrics.values()) if metrics else None,
                confusion_matrix=matrix, per_class=metrics,
                identification_false_positive_rate=mean(identifies_fruit(r) for r in neg_completed) if neg_completed else None,
                identification_false_negative_rate=mean(not identifies_fruit(r) for r in pos_completed) if pos_completed else None,
                mean_seconds=mean(r['seconds'] for r in rows) if rows else None,
                reported_tokens=sum(r['tokens'] for r in rows))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='+', type=Path)
    args = parser.parse_args()
    for path in args.files:
        rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]
        print(json.dumps({path.name: summarize(rows)}, indent=2))
