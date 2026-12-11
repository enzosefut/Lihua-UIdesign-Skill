"""A PRD image stays a requirement source, including across copies and later amendments."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import prototype_sources
import test_workflow
import workflow
from shared import digest, read_json, write_json


class RequirementImagesTest(unittest.TestCase):
    def setUp(self):
        self.case = test_workflow.WorkflowTests('test_source_current_context_and_stale_acceptance')
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.task = self.case.task
        self.prd = self.case.root / 'product.png'
        self.prd.write_bytes(b'PRD image revision 1')
        self.plan = {'pages': [{'id': 'course', 'base': 'S1', 'screens': ['S1']},
                               {'id': 'home', 'base': 'S2', 'screens': ['S2']}],
                     'screens': {'S1': {'copy': ['提交']}, 'S2': {'copy': []}}}

    @staticmethod
    def ref(path):
        return {'path': str(path.resolve()), 'sha256': digest(path)}

    def test_requirement_image_cannot_also_be_the_design_source(self):
        plan = deepcopy(self.plan)
        plan['prd'] = str(self.prd)
        renamed = self.case.root / '另存为.png'
        renamed.write_bytes(self.prd.read_bytes())
        plan['screens']['S1'].update(source=str(renamed), source_kind='approved_design')
        with self.assertRaisesRegex(ValueError, '原型'):
            self.case.init(manifest=plan)
        self.assertFalse((self.task / 'workflow.json').exists())

    def test_registry_keeps_earlier_revisions_and_is_scoped_to_task(self):
        self.plan['prototype_images']=[str(self.prd)]
        self.case.init(manifest=self.plan)
        old = self.case.root / 'old.png'
        old.write_bytes(self.prd.read_bytes())
        self.prd.write_bytes(b'PRD image revision 2')
        self.case.amend(self.plan)
        records=read_json(self.task / 'workflow.json')['prototype_images']
        self.assertEqual({r['sha256'] for r in records}, {digest(self.prd), digest(old)})
        self.prd.unlink()
        self.assertEqual(records, prototype_sources.register(self.task, records, [str(self.prd)]))
        with self.assertRaisesRegex(ValueError, '原型'):
            prototype_sources.check_inputs(self.task,[self.ref(old)])

    def test_late_discovery_removes_only_affected_work_and_recovers_without_old_parent(self):
        self.case.init(manifest=self.plan)
        bad = self.case.accept('base','course','S1','course-old')
        clean = self.case.accept('base','home','S2','home-clean')
        board = self.case.root / 'board.png'
        board.write_bytes(b'composed image')
        write_json(self.task/'runs/course-old/run.json',
                   {'id':'course-old', 'image':bad['image'], 'sha256':bad['sha256'],
                    'inputs':[{**self.ref(board),'sources':[self.ref(self.prd)]}]})
        write_json(self.task/'runs/home-clean/run.json',
                   {'id':'home-clean', 'image':clean['image'], 'sha256':clean['sha256'],'inputs':[]})
        downstream = self.case.root / 'different-output.png'
        downstream.write_bytes(b'derived from the course image')
        write_json(self.task/'runs/derived/run.json',
                   {'id':'derived','image':str(downstream),'sha256':digest(downstream),
                    'inputs':[self.ref(Path(bad['image']))]})
        self.plan['prototype_images']=[str(self.prd)]
        self.case.amend(self.plan)
        state=read_json(self.task/'workflow.json')
        self.assertEqual({'course-old','derived'},set(state['prototype_excluded_runs']))
        self.assertEqual({'S2':'home-clean'},state['current'])
        self.assertTrue(Path(bad['image']).is_file())
        self.assertEqual(workflow.current_images(self.task)[0]['image'],clean['image'])
        ctx=workflow.authorize(self.task,'base','course','S1')
        self.assertIsNone(ctx['base'])
        self.assertIsNone(ctx['source'])
        renamed=self.case.root/'renamed-output.png'
        renamed.write_bytes(downstream.read_bytes())
        with self.assertRaisesRegex(ValueError,'原型'):
            prototype_sources.check_inputs(self.task,[self.ref(renamed)])
        prototype_sources.check_inputs(self.task,[self.ref(Path(clean['image']))])

    def test_explicit_external_page_origin_reaches_authorized_edit_context(self):
        self.plan['screens']['S1'].update(source=str(self.prd),source_kind='prototype')
        with self.assertRaises(ValueError):
            self.case.init(manifest=self.plan)
        real=self.case.root/'source.png'
        real.write_bytes(b'independent existing product screenshot')
        self.plan['screens']['S1'].update(source=str(real),source_kind='app_screenshot')
        self.plan['prototype_images']=[str(self.prd)]
        self.case.init(manifest=self.plan)
        self.assertEqual('app_screenshot',workflow.authorize(self.task,'base','course','S1')['source_kind'])


if __name__=='__main__':
    unittest.main()
