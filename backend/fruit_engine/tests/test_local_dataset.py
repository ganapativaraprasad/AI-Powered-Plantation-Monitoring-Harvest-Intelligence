"""Regression checks for the local preprocessed dataset import."""

import tempfile
import unittest
from pathlib import Path

from PIL import Image

from gemini_tuning.import_yolo import FOLDERS, label_box, scan


class LocalDatasetTests(unittest.TestCase):
    def test_coordinates_and_invalid_rows(self):
        category, box = label_box("4 0.5 0.5 0.4 0.2", (100, 200), 5)
        self.assertEqual(category, 4)
        for actual, expected in zip(box, (30, 80, 40, 40)):
            self.assertAlmostEqual(actual, expected)
        for line in ("9 0.5 0.5 0.4 0.2", "0 nan 0.5 0.4 0.2", "0 0.2 0.2 0.8 0.8", "0 0.5 0.5 0 0.2"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                label_box(line, (100, 200), 5)

    def test_supplied_class_order_and_separate_object_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data.yaml").write_text("nc: 5\nnames: ['Abnormal', 'Flower', 'Ripe', 'Underripe', 'Unripe']\n")
            for folder in FOLDERS.values():
                photos = root / folder / "images"
                labels = root / folder / "labels"
                photos.mkdir(parents=True)
                labels.mkdir()
                Image.new("RGB", (90, 80), "red").save(photos / "example.jpg")
                (labels / "example.txt").write_text(
                    "0 0.3 0.3 0.2 0.2\n0 0.7 0.7 0.2 0.2\n4 0.5 0.5 0.5 0.5\n"
                )
                (labels / "orphan.txt").write_text("")
            data, roots, index = scan(root)
            self.assertEqual(len(data["train"]["annotations"]), 3)
            self.assertEqual(roots["validation"].parent.name, "valid")
            self.assertEqual(index["overview"]["train"]["box_counts"]["Abnormal"], 2)
            self.assertEqual(index["overview"]["train"]["images_by_class"]["Abnormal"], 1)
            self.assertEqual(index["overview"]["train"]["problems"]["orphan_label_file"], 1)
            self.assertEqual(len(index["gallery"]), 3)


if __name__ == "__main__":
    unittest.main()
