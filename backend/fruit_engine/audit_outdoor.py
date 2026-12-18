"""Audit the publisher's Outdoor Tenera split and select a bounded test panel."""
import argparse
import csv
import hashlib
import json
import os
from collections import Counter
from pathlib import Path

from PIL import Image, ImageOps


def signature(image):
    thumbnail = ImageOps.grayscale(image).resize((9, 8), Image.Resampling.LANCZOS)
    pixels = thumbnail.tobytes()
    return sum((pixels[y * 9 + x] > pixels[y * 9 + x + 1]) << (8 * y + x)
               for y in range(8) for x in range(8))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('manifest', type=Path)
    args = parser.parse_args()
    train, selected = [], []
    counts, excluded = Counter(), Counter()
    rows = []
    for split, prefix in [('FFBtrain', 'Train'), ('FFBtest', 'Test')]:
        for path in sorted((args.root / split).rglob('*')):
            if path.suffix.lower() not in {'.jpg', '.png', '.jpeg'}:
                continue
            label = path.parent.name.removeprefix(prefix)
            counts[split + '/' + label] += 1
            with Image.open(path) as image:
                image.load()
                sig = signature(image)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if split == 'FFBtrain':
                train.append((digest, sig))
                continue
            if any(digest == key or (sig ^ prior).bit_count() <= 5 for key, prior in train + selected):
                excluded[label] += 1
                continue
            if label not in {r[2] for r in rows}:
                selected.append((digest, sig))
                rows.append((os.path.relpath(path, args.manifest.parent), 'test', label, 'true'))
    with args.manifest.open('x', newline='', encoding='utf-8') as output:
        writer = csv.writer(output)
        writer.writerow(('file', 'split', 'label', 'verified'))
        writer.writerows(rows)
    print(json.dumps(dict(images=counts, excluded_as_similar=excluded, selected=len(rows))))


if __name__ == '__main__':
    main()
