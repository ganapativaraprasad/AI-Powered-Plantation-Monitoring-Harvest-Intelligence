"""Regression checks for regional counting, coordinate ownership and retry safety."""
import io
import unittest
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image, ImageDraw

from backend.tree_count.batch import ScanCheckpoints, TreeBatch
from backend.tree_count.gemini import GeminiFailure
from backend.tree_count.pipeline import (ImageScan, ScanRegion, map_region_tree, recovery_regions,
                                         recover_uncovered_trees, scan_regions)
from backend.tree_count.schema import Species
from backend.tree_count.v5 import CrownGeometry
from backend.tree_count.telemetry import TreeTelemetry
from backend.tree_count.tree_counting import TreeCounter
from backend.tree_count.tests.test_v5 import crown, label, response


def local_crown(region, box, center):
    left, top, right, bottom = region.crop
    def y(value):
        return round(1000 * (value - top) / (bottom - top))
    def x(value):
        return round(1000 * (value - left) / (right - left))
    ymin, xmin, ymax, xmax = box
    cy, cx = center
    return crown([y(ymin), x(xmin), y(ymax), x(xmax)], [y(cy), x(cx)])


def sample_image():
    stream = io.BytesIO()
    Image.new("RGB", (1200, 600), "green").save(stream, format="PNG")
    return stream.getvalue()


class RegionalTreeTests(unittest.TestCase):
    def test_regions_partition_the_full_image_with_context(self):
        size = (2048, 1536)
        regions = scan_regions(size)
        self.assertEqual(len(regions), 6)
        self.assertEqual(sum((r.core[2] - r.core[0]) * (r.core[3] - r.core[1]) for r in regions), 2048 * 1536)
        self.assertEqual(regions[0].core[:2], (0, 0))
        self.assertEqual(regions[-1].core[2:], size)
        for region in regions:
            left, top, right, bottom = region.crop
            self.assertTrue(0 <= left <= region.core[0] < region.core[2] <= right <= size[0])
            self.assertTrue(0 <= top <= region.core[1] < region.core[3] <= bottom <= size[1])
        self.assertGreater(regions[0].crop[2], regions[1].crop[0])

    def test_only_owner_retains_centre_on_shared_boundary(self):
        size = (1200, 600)
        left, right = scan_regions(size)
        box, center = [100, 520, 300, 680], [200, 600]
        trees = [CrownGeometry.model_validate(local_crown(region, box, center)).to_tree()
                 for region in (left, right)]
        self.assertIsNone(map_region_tree(trees[0], left, size))
        mapped = map_region_tree(trees[1], right, size)
        self.assertEqual(mapped.crown_center_2d, [333, 500])
        self.assertLess(mapped.box_2d[1], mapped.crown_center_2d[1])
        self.assertGreater(mapped.box_2d[3], mapped.crown_center_2d[1])

    def test_regional_count_merges_seam_duplicates_but_keeps_adjacent_crowns(self):
        left, right = scan_regions((1200, 600))
        seam_box = [100, 500, 300, 700]
        with patch("backend.tree_count.gemini.genai.Client") as client:
            counter = TreeCounter(api_key="fixture")
            self.addCleanup(counter.close)
            generate = client.return_value.models.generate_content
            generate.side_effect = [
                response(crowns=[local_crown(left, [100, 100, 300, 300], [200, 200]),
                                 local_crown(left, seam_box, [200, 599]),
                                 local_crown(left, [100, 550, 300, 730], [200, 640])]),
                response(labels=[label(1, "oil_palm"), label(2, "oil_palm"), label(3, "oil_palm")]),
                response(crowns=[local_crown(right, seam_box, [200, 601]),
                                 local_crown(right, [100, 550, 300, 730], [200, 640]),
                                 local_crown(right, [100, 900, 300, 1100], [200, 1000])]),
                response(labels=[label(1, "oil_palm"), label(2, "oil_palm"), label(3, "coconut")]),
            ]
            prediction, annotation = counter.predict(io.BytesIO(sample_image()), "mixed.png")
        self.assertEqual(prediction["prompt_version"], "v6")
        self.assertEqual(prediction["scan_regions"], 2)
        self.assertEqual(prediction["counts"]["total"], 4)
        self.assertEqual(prediction["counts"]["oil_palm"], 3)
        self.assertEqual(prediction["counts"]["coconut"], 1)
        self.assertEqual(prediction["duplicates_removed"]["trees"], 1)
        self.assertEqual(generate.call_count, 4)
        with Image.open(io.BytesIO(annotation)) as result:
            self.assertEqual(result.size, (1200, 600))

    def test_recovery_only_requests_textured_uncovered_vegetation(self):
        image = Image.new("RGB", (1200, 600), (50, 170, 40))
        self.assertEqual(recovery_regions(image, []), [])
        draw = ImageDraw.Draw(image)
        for x in range(0, 400, 12):
            for y in range(0, 300, 12):
                if (x // 12 + y // 12) % 2:
                    draw.rectangle((x, y, x + 11, y + 11), fill=(5, 25, 5))
        regions = recovery_regions(image, [])
        self.assertTrue(regions)
        self.assertEqual(regions[0].core, (0, 0, 400, 300))
        covered = CrownGeometry.model_validate(crown([0, 0, 500, 334], [250, 167])).to_tree()
        self.assertEqual(recovery_regions(image, [covered]), [])

    def test_recovery_keeps_new_supported_hubs_and_merges_existing_ones(self):
        image = Image.open(io.BytesIO(sample_image()))
        region = ScanRegion((0, 0, 600, 600), (0, 0, 750, 600))
        base = CrownGeometry.model_validate(crown([200, 100, 500, 300], [350, 200])).to_tree()
        base = base.model_copy(update={"species": Species.OIL_PALM})
        same = local_crown(region, [120, 120, 300, 360], [210, 240])
        new = local_crown(region, [320, 200, 500, 400], [410, 300])
        no_center = crown([750, 100, 900, 350], None)
        with (patch("backend.tree_count.pipeline.recovery_regions", return_value=[region]),
              patch("backend.tree_count.gemini.genai.Client") as client):
            counter = TreeCounter(api_key="fixture")
            self.addCleanup(counter.close)
            generate = client.return_value.models.generate_content
            generate.side_effect = [response(crowns=[same, new, no_center]),
                                    response(labels=[label(1, "oil_palm"), label(2, "oil_palm"), label(3, "oil_palm")])]
            kept, duplicates, scanned = recover_uncovered_trees(image, counter, ImageScan(), [(base, 0)], 2048, 2)
        self.assertEqual(scanned, 1)
        self.assertEqual(duplicates, 1)
        self.assertEqual(len(kept), 2)
        self.assertTrue(all(tree.species == Species.OIL_PALM for tree, _ in kept))
        self.assertIn("focused follow-up scan", generate.call_args_list[0].kwargs["contents"][-1])

    def test_region_failure_does_not_save_partial_count_and_retry_reuses_completed_regions(self):
        content = sample_image()
        metadata = {"_id": "image", "grid_id": "grid", "name": "mixed.png", "digest": sha256(content).hexdigest()}
        left, right = scan_regions((1200, 600))
        with patch("backend.tree_count.gemini.genai.Client") as client:
            batch = TreeBatch("fixture", ScanCheckpoints())
            self.addCleanup(batch.close)
            generate = client.return_value.models.generate_content
            generate.side_effect = [
                response(crowns=[local_crown(left, [100, 100, 300, 300], [200, 200])]),
                response(labels=[label(1, "oil_palm")]),
                SimpleNamespace(candidates=[]),
                response(crowns=[local_crown(right, [100, 900, 300, 1100], [200, 1000])]),
                response(labels=[label(1, "coconut")]),
            ]
            with self.assertRaisesRegex(GeminiFailure, "crown detection"):
                batch.predict("survey", metadata, content, actor_id="supervisor")
            self.assertEqual(generate.call_count, 3)
            telemetry = TreeTelemetry(lambda _: None)
            prediction, _ = batch.predict("survey", metadata, content, actor_id="supervisor", telemetry=telemetry)
            self.assertEqual(generate.call_count, 5)
            self.assertEqual(telemetry.resumed_stages, ["crown_detection", "species_classification"])
            self.assertEqual(prediction["counts"]["oil_palm"], 1)
            self.assertEqual(prediction["counts"]["coconut"], 1)
            self.assertEqual(prediction["status"], "ok")
