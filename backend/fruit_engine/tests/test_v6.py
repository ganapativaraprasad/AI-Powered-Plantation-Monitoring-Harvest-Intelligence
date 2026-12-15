"""Targeted regressions for supplied V5 evidence errors and local region analysis."""

from datetime import datetime, timezone
from types import SimpleNamespace
from threading import Event
from unittest import TestCase
from unittest.mock import patch
import json

from analysis_pipeline import Result, Target, Task, analyze
from config import AnalysisOptions, Settings
from gemini_service import RequestLog
from region_service import distinct_bunch_boxes
from image_service import validate_upload
from schemas import FruitRegion
from test_workflow import image_bytes, make_report


class V6Tests(TestCase):
    def setUp(self):
        self.settings = Settings()
        self.photo = validate_upload(image_bytes(), "fixture.jpg", self.settings)
        self.options = AnalysisOptions("gemini-3.5-flash-lite", "Accuracy-focused", "high", "high")

    def test_contract_and_conflicting_maturity(self):
        from analysis_pipeline import SCHEMA
        self.assertTrue({"development_stage", "fruit_visibility", "health_evidence",
                         "ripening_condition", "recommended_inspection"} <= set(SCHEMA["required"]))
        result = self.outcome(make_report(self.photo, maturity_stage="ripe"))
        result.verification = make_report(self.photo, maturity_stage="unripe")
        self.assertEqual(result.maturity_summary, "unknown")

    def test_standard_verification_is_selective(self):
        from analysis_pipeline import needs_verification
        from dataclasses import replace
        options = replace(self.options, profile="Standard", verify=True)
        report = make_report(self.photo, harvest_readiness="unknown", harvest_status="unknown",
                             severity="none", visible_fruit_health="apparently healthy", inspection_regions=[],
                             conflicting_observations=[], disease_evidence=[], pest_damage_evidence=[],
                             physical_damage_evidence=[])
        report.evidence_by_image[0].cavity_status = "none_visible"
        self.assertFalse(needs_verification(report, [], options, False))
        report.harvest_readiness = "ready"
        self.assertTrue(needs_verification(report, [], options, False))
        report.harvest_readiness = "unknown"
        report.severity = "moderate"
        self.assertTrue(needs_verification(report, [], options, False))
        self.assertFalse(needs_verification(report, [], options, True))
        self.assertTrue(needs_verification(report, [], replace(options, profile="Deep Analysis"), True))

    def test_generated_bunch_filename_is_ascii(self):
        from region_service import isolate_bunch
        crop = isolate_bunch(self.photo, (0, 0, 80, 80), self.settings)
        self.assertRegex(crop.filename, r"^bunch-[a-f0-9]{10}[.]jpg$")

    def outcome(self, report, flags=()):
        return Result(self.photo.image_id, self.photo.filename, (self.photo.image_id,),
                      datetime.now(timezone.utc).isoformat(), self.options, assessment=report, flags=list(flags))

    def test_t2_severed_cut_remains_harvested_despite_incorrect_connection_tag(self):
        raw = make_report(self.photo, harvest_status='already_harvested', harvest_readiness='not_applicable',
                          maturity_stage='ripe', harvest_status_evidence=['E1','E4'])
        evidence = raw.evidence_by_image[0].observations
        evidence[0].observation = 'Severed stalk confirms bunch was harvested.'
        evidence.append(evidence[0].model_copy(update={'evidence_id':'E4','feature':'severed_stalk',
                              'observation':'A cleanly cut woody cross-section is visible.'}))
        result = self.outcome(raw, ['Harvest status conflicts with its cited stalk evidence.', 'Maturity needs evidence beyond colour.'])
        self.assertEqual(result.validated_harvest_status, 'already_harvested')
        self.assertEqual(result.harvest_disposition, 'not_applicable')
        self.assertEqual(result.fruit_intelligence.harvest_time.status, 'not_applicable')
        self.assertEqual(result.postharvest_quality, 'standard_grading')
        self.assertTrue(result.requires_review)

    def test_occlusion_is_not_attachment_and_fungal_damage_is_not_overripe(self):
        report = make_report(self.photo, maturity_stage='overripe', severity='severe',
                             fungal_symptoms='White thread-like growth')
        report.evidence_by_image[0].observations[0].observation = 'Stalk connection obscured by fronds.'
        result = self.outcome(report)
        self.assertEqual(result.validated_harvest_status, 'unknown')
        self.assertEqual(result.maturity_summary, 'unknown')

    def test_cavity_suspicion_does_not_become_natural_detachment(self):
        report = make_report(self.photo, natural_fruit_detachment='visible', natural_detachment_evidence=['E3'])
        row = report.evidence_by_image[0]
        row.cavity_status = 'uncertain'
        row.observations[-1].feature = 'attached_fruitlet_cavity'
        row.observations[-1].observation = 'Part of the fruitlet remains around the cavity.'
        result = self.outcome(report)
        self.assertIn('tissue loss', result.cavity_summary)
        self.assertEqual(result.validated_detachment, 'unknown')

    @patch('analysis_pipeline.generate')
    @patch('analysis_pipeline.new_client')
    def test_regions_generate_separate_result_cards_and_keep_parent_identity(self, client, generate):
        boxes = [FruitRegion(source_id=self.photo.image_id, box_2d=(50, 50, 400, 400)),
                 FruitRegion(source_id=self.photo.image_id, box_2d=(520, 520, 910, 910))]
        self.assertEqual(len(distinct_bunch_boxes(boxes, self.photo)), 2)
        self.assertEqual(distinct_bunch_boxes([boxes[0], boxes[0]], self.photo), [])
        def fake(_client, prompt, _media, _schema, stage, options, _settings, _stop, logs, **_kwargs):
            identity = json.loads(prompt.splitlines()[0].removeprefix('Report identity: '))
            photo = SimpleNamespace(**identity)
            report = make_report(photo, **({'subject_type':'multiple_bunches','bunch_regions':boxes}
                                           if photo.image_id == self.photo.image_id else {}))
            log = RequestLog(stage, options.model, options.model, 'now', 1, raw_json=report.model_dump_json())
            logs.append(log)
            return log
        generate.side_effect = fake
        result = analyze(Task(Target((self.photo,)), self.options),self.settings,Event())
        self.assertEqual(result.maturity_summary, 'unknown')
        self.assertEqual(len(result.individual_bunches), 2)
        self.assertTrue(all(child.source_region['parent_image_id']==self.photo.image_id for child in result.individual_bunches))
        self.assertEqual(len(result.as_record()['individual_bunches']), 2)

    def test_sawit_flat_import_uses_original_group_partition_and_license(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from gemini_tuning.import_sawitmvc import import_sawit

        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ('json','labels','images'):
                (root / name).mkdir()
            (root/'split_manifest.csv').write_text('tree_id,new_split\nG1,train\nG2,test\n',encoding='utf-8')
            for group, split in (('G1','train'),('G2','test')):
                name = group + '.jpg'
                (root/'images'/name).write_bytes(image_bytes())
                (root/'labels'/(group+'.txt')).write_text('3 0.5 0.5 0.5 0.5\n',encoding='utf-8')
                gt = {'tree_id':group,'split':split,'images':{'side_1':{'filename':name}},'bunches':[
                    {'class':'B4','bunch_id':1,'appearances':[{'side':'side_1','box_index':0}]}]}
                (root/'json'/(group+'.json')).write_text(json.dumps(gt),encoding='utf-8')
            output = root/'prepared'
            result = import_sawit(root,output,2)
            self.assertEqual({(item['split'],item['group_id'],item['label']) for item in result},
                             {('train','G1','B4'),('test','G2','B4')})
            self.assertTrue(all(not row['use_permitted'] for row in result))
            self.assertEqual(len(json.loads((output/'reference_manifest.json').read_text())),1)

    @patch('analysis_pipeline.generate')
    @patch('analysis_pipeline.new_client')
    def test_verification_records_the_selected_model_closeup_and_exact_reference_ids(self, client, generate):
        from dataclasses import replace
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from research_service import GROUNDED

        calls = []
        def reply(_client, prompt, media, _schema, stage, options, _settings, _stop, logs, **kwargs):
            calls.append((options.model, [part.source_id for part in media], kwargs['system_instruction']))
            report = make_report(self.photo, requires_expert_review=True,
                                 inspection_regions=[FruitRegion(source_id=self.photo.image_id,box_2d=(100,100,500,500))])
            log = RequestLog(stage, options.model, options.model, 'now', 1, raw_json=report.model_dump_json())
            logs.append(log)
            return log
        generate.side_effect = reply
        with TemporaryDirectory() as tmp:
            file = Path(tmp)/'training.jpg'
            file.write_bytes(image_bytes(color='green'))
            metadata = {'label':'Damaged','split':'train','verified':True,'license':'CC BY 4.0','use_permitted':True}
            opts = replace(self.options, verify=True, verification_model='gemini-3.6-flash', customization=GROUNDED)
            result = analyze(Task(Target((self.photo,)), opts, reference_catalog=((metadata,file),)), self.settings, Event())
            self.assertIsNone(result.error)
            self.assertEqual([log.requested_model for log in result.requests], ['gemini-3.5-flash-lite','gemini-3.6-flash'])
            self.assertIn(self.photo.image_id+'-F1', calls[1][1])
            self.assertIn('Run a new inspection', calls[1][2])
            self.assertEqual([log.reference_ids for log in result.requests], [['REF-1'],['REF-V1']])
            self.assertEqual(result.reference_images_supplied,1)
