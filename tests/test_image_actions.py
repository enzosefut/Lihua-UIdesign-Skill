"""Exercise the per-run contracts without invoking ImageGen or library searches."""

from contextlib import redirect_stdout
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
import json
import os
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zlib import compress, crc32


SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
try:
    spec = spec_from_file_location('test_image_actions_impl', SCRIPTS / 'image_actions.py')
    render = module_from_spec(spec)
    with patch.dict(sys.modules, {'lookup': SimpleNamespace(), 'workflow': SimpleNamespace()}):
        spec.loader.exec_module(render)
    from shared import digest, read_json, write_json
finally:
    sys.path.remove(str(SCRIPTS))


def _chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', crc32(kind + data))


def _image(path, hue, size=(2, 3)):
    width, height = size
    header = struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)
    row = b'\0' + bytes([hue, 85, 122, 255]) * width
    data = _chunk(b'IHDR', header) + _chunk(b'IDAT', compress(row * height)) + _chunk(b'IEND', b'')
    path.write_bytes(render.PNG_SIGNATURE + data)
    return path


class RenderTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.task = Path(folder.name).resolve()
        self.state = self.task / 'workflow.json'
        write_json(self.state, {'runs': {}})
        self.context = {
            'base': None, 'direction': None, 'source': None,
            'copy': ['选择练习方向', '开始练习', '开始练习'],
            'protected': ['状态栏与底部安全区'], 'brief': None,
        }
        self.design = {
            'task': '从练习方向中选择一项。', 'layout': '先读标题，再看两项方向，最后看底部操作。',
            'typography': '方向标题和说明左对齐，主按钮文字使用组件库的文字样式。',
            'primary_action': '点底部按钮开始已选练习。', 'preserve': ['状态栏与底部安全区'],
            'changes': ['两个方向采用对齐的标题和说明'],
        }
        self.gallery = _image(self.task / 'gallery.png', 15)
        self.component = _image(self.task / 'component.png', 50)
        self.searches = []
        self.accepted = []
        self.results = 0
        self._patch(patch.object(render, 'workflow', SimpleNamespace(
            authorize=self._authorize, accept=self._accept)))
        self._patch(patch.object(render, 'lookup', SimpleNamespace(validate=self._lookup)))

    def _patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def _lookup(self, task, run_id):
        self.searches.append(run_id)
        directory = task / 'runs' / run_id
        run = read_json(directory / 'run.json')
        selected = {}
        for key, name in render.LOOKUPS.items():
            receipt = read_json(directory / name)
            self.assertEqual(receipt['run'], {key: run[key] for key in ('id', 'kind', 'page', 'screen')})
            selected[key] = [item['path'] for item in receipt['selected']]
        return selected

    def _authorize(self, task, kind, page, screen):
        self.assertIn(kind, ('base', 'state', 'candidate', 'preview'))
        return deepcopy(self.context)

    def _accept(self, task, kind, page, screen, run_id, path, image_hash, context):
        self.assertIn(kind, ('base', 'state', 'candidate', 'preview'))
        state = read_json(self.state)
        entry = {'kind': kind, 'page': page, 'screen': screen, 'image': path,
                 'sha256': image_hash, 'context': context}
        if run_id in state['runs']:
            self.assertEqual(state['runs'][run_id], entry)
            return entry
        state['runs'][run_id] = entry
        write_json(self.state, state)
        self.accepted.append(run_id)
        return entry

    def _receipts(self, run):
        directory = self.task / 'runs' / run['id']
        journal = read_json(directory / 'run.json')
        identity = {key: journal[key] for key in ('id', 'kind', 'page', 'screen')}
        for key, path in [('gallery', self.gallery), ('design_system', self.component)]:
            item = {'id': key, 'reason': f'本屏沿用 {key}', 'path': str(path), 'sha256': digest(path)}
            if key == 'design_system':
                item.update(family='底部主按钮', variant={'status': 'enable'}, logical_size=[343, 44],
                            text_slots=[{'style': {'fontSize': 16}}])
            write_json(directory / render.LOOKUPS[key], {'run': identity, 'selected': [item]})

    def _started(self, kind='base', screen='S01', *, revise=None):
        run = self._prepared(kind, screen, revise=revise)
        return render.start(self.task, run['id'], self.design)

    def _prepared(self, kind='base', screen='S01', *, revise=None):
        run = render.open_run(self.task, kind, 'P01', screen, revise=revise)
        if kind != 'preview':
            self._receipts(run)
        return run

    def _register_prototypes(self, *paths):
        workflow = read_json(self.state)
        workflow['prototype_images'] = [{'path': str(path), 'sha256': digest(path)} for path in paths]
        write_json(self.state, workflow)

    @staticmethod
    def _extra(path, source_kind, **fields):
        return {'path': str(path), 'source_kind': source_kind, 'source': '素材包里的原图',
                'reason': '供本屏参考', **fields}

    def _prepared_legacy_candidate(self):
        self.context['base'] = str(_image(self.task / 'presented-base.png', 73))
        run = render.open_run(self.task, 'candidate', 'P01', 'S01')
        journal = self.task / 'runs' / run['id'] / 'run.json'
        write_json(journal, {**run, 'kind': 'a'})
        self._receipts(run)
        return run, journal

    def _call(self, run, size=(2, 3)):
        self.results += 1
        output = _image(self.task / f'output-{self.results}.png', self.results, size)
        return {
            'tool': 'image_gen', 'actor': run['actor'],
            'call_reference': {'chat': 'example-chat', 'call_id': f'call_{self.results}'},
            'prompt': run['imagegen_args']['prompt'],
            'inputs': [{key: item[key] for key in ('path', 'sha256')} for item in run['inputs']],
            'output': {'path': str(output), 'size': list(size), 'sha256': digest(output)},
        }

    @staticmethod
    def _report(run, issue=None):
        def checks(fields):
            return {field: {'pass': True, 'observation': f'实看原图核对 {field}'} for field in fields}

        report = {
            'reviewer': 'main', 'call_reference': run['call']['call_reference'],
            'image_sha256': run['sha256'], 'checks': checks(render.CHECKS),
            'changes': checks(run['design']['changes']),
            'protected': checks(run['design']['preserve']), 'issues': [],
        }
        if issue:
            report['checks']['readability'] = {'pass': False, 'observation': issue}
            report['issues'] = [issue]
        return report

    def test_first_base_uses_both_queries_and_freezes_the_prompt_and_review(self):
        run = self._started()
        self.assertEqual(self.searches, [run['id']])
        self.assertEqual(set(run['lookup_receipts']), {'design_system', 'gallery'})
        self.assertEqual(run['imagegen_args']['referenced_image_paths'], [str(self.gallery), str(self.component)])
        prompt = run['imagegen_args']['prompt']
        self.assertIn(self.design['layout'], prompt)
        self.assertIn(self.design['typography'], prompt)
        self.assertIn('选择练习方向\n开始练习\n开始练习', prompt)
        self.assertIn('"fontSize": 16', prompt)
        call = self._call(run)
        finished = render.finish(self.task, run['id'], call)
        self.assertEqual(Path(finished['image']).read_bytes(), Path(call['output']['path']).read_bytes())
        report = self._report(finished)
        accepted = render.review(self.task, run['id'], report)
        self.assertEqual(accepted['status'], 'accepted')
        self.assertEqual(render.finish(self.task, run['id'], call), accepted)
        self.assertEqual(render.review(self.task, run['id'], report), accepted)
        self.assertEqual(self.accepted, [run['id']])

    def test_readded_scope_does_not_resume_the_old_prepared_run(self):
        original = render.open_run(self.task, "base", "P01", "S01")
        self.context["scope_revision"] = 2
        current = render.open_run(self.task, "base", "P01", "S01")
        self.assertNotEqual(original["id"], current["id"])
        with self.assertRaisesRegex(ValueError, "retired scope"):
            render.start(self.task, original["id"], self.design)

    def test_state_repair_keeps_its_base_first_and_requeries(self):
        self.context['base'] = str(_image(self.task / 'confirmed-base.png', 75))
        first = self._started('state', 'S02')
        original = render.finish(self.task, first['id'], self._call(first))
        issue = '按钮文案被截断，最右侧的「习」缺失。'
        rejected = render.review(self.task, first['id'], self._report(original, issue))
        self.assertEqual(rejected['status'], 'rejected')
        with self.assertRaisesRegex(ValueError, '--revise'):
            render.open_run(self.task, 'state', 'P01', 'S02')
        revised = self._started('state', 'S02', revise=first['id'])
        self.assertNotEqual(first['id'], revised['id'])
        self.assertEqual(self.searches, [first['id'], revised['id']])
        self.assertEqual(revised['actor'], 'worker')
        self.assertEqual(revised['imagegen_args']['referenced_image_paths'],
                         [self.context['base'], original['image'], str(self.gallery), str(self.component)])
        self.assertIn(issue, revised['imagegen_args']['prompt'])
        self.assertIn('页面基准图为底稿制作本页状态图', revised['imagegen_args']['prompt'])
        self.assertNotRegex(revised['imagegen_args']['prompt'], r'\b[AB]\b')
        call = self._call(revised)
        with self.assertRaisesRegex(ValueError, 'must be worker'):
            render.finish(self.task, revised['id'], {**call, 'actor': 'main'})
        render.finish(self.task, revised['id'], call)

    def test_candidate_uses_the_displayed_base_and_selected_candidate_guides_new_base(self):
        self.context['source'] = str(_image(self.task / 'existing.png', 17))
        self.context['brief'] = '已有页面正文区域可改，导航不动。'
        self.context['base'] = str(_image(self.task / 'presented-base.png', 73))
        formal = self._started('candidate')
        self.assertEqual(formal['imagegen_args']['referenced_image_paths'],
                         [self.context['base'], str(self.gallery), str(self.component)])
        self.assertIn('正式整屏候选方案图', formal['imagegen_args']['prompt'])
        self.assertIn('以已展示的页面基准图为起点', formal['imagegen_args']['prompt'])
        self.assertNotRegex(formal['imagegen_args']['prompt'], r'\b[AB]\b')
        original = render.finish(self.task, formal['id'], self._call(formal))
        accepted = render.review(self.task, formal['id'], self._report(original))
        self.assertEqual(accepted['kind'], 'candidate')
        self.assertEqual(read_json(self.state)['runs'][formal['id']]['kind'], 'candidate')
        repair = self._started('candidate', revise=accepted['id'])
        self.assertEqual(repair['actor'], 'main')
        self.context['direction'] = original['image']
        base = self._started()
        self.assertEqual(base['imagegen_args']['referenced_image_paths'],
                         [original['image'], self.context['base'], str(self.gallery), str(self.component)])
        self.assertEqual(self.searches, [formal['id'], repair['id'], base['id']])
        self.assertIn(self.context['brief'], base['imagegen_args']['prompt'])
        self.assertIn('按用户选定的方案制作页面基准图', base['imagegen_args']['prompt'])
        self.assertNotRegex(base['imagegen_args']['prompt'], r'\b[AB]\b')

    def test_base_uses_the_existing_edit_source(self):
        self.context['source'] = str(_image(self.task / 'existing.png', 17))
        self.design['source_kind'] = 'app_screenshot'
        run = self._started()
        self.assertEqual(run['inputs'][0]['role'], 'edit_target')
        self.assertEqual(run['inputs'][0]['source_kind'], 'app_screenshot')
        self.assertEqual(run['imagegen_args']['referenced_image_paths'],
                         [self.context['source'], str(self.gallery), str(self.component)])

    def test_external_edit_source_requires_concrete_kind_and_known_prior_run_does_not(self):
        self.context['source'] = str(_image(self.task / 'existing.png', 17))
        planned = self._prepared()
        with self.assertRaisesRegex(ValueError, 'external edit source needs source_kind'):
            render.start(self.task, planned['id'], self.design)
        with self.assertRaisesRegex(ValueError, 'external edit source needs source_kind'):
            render.start(self.task, planned['id'], {**self.design, 'source_kind': 'business_asset'})
        self.context['source_kind'] = 'approved_design'
        with self.assertRaisesRegex(ValueError, 'conflicts'):
            render.start(self.task, planned['id'], {**self.design, 'source_kind': 'app_screenshot'})
        run = render.start(self.task, planned['id'], self.design)
        self.assertEqual(run['inputs'][0]['source_kind'], 'approved_design')
        original = render.finish(self.task, run['id'], self._call(run))
        accepted = render.review(self.task, run['id'], self._report(original))
        self.context.update(source=accepted['image'], source_run=run['id'], source_kind=None)
        followup = self._started()
        self.assertEqual(followup['inputs'][0]['path'], accepted['image'])

    def test_extra_input_kinds_and_mapped_board_keep_only_intended_attachments(self):
        extras = []
        for index, kind in enumerate(render.IMAGE_SOURCE_KINDS, 80):
            asset = _image(self.task / f'asset-{index}.png', index)
            extras.append(self._extra(asset, kind))
        member = _image(self.task / 'catalog-asset.png', 88)
        board = _image(self.task / 'board.png', 89)
        extras.append(self._extra(board, 'reference_board', sources=[
            {'path': str(member), 'source_kind': 'business_asset', 'source': '课程素材原件'},
        ]))
        planned = self._prepared()
        run = render.start(self.task, planned['id'], {**self.design, 'extra_inputs': extras})
        self.assertEqual(run['imagegen_args']['referenced_image_paths'],
                         [str(self.gallery), str(self.component), *(x['path'] for x in extras)])
        self.assertEqual([item['source_kind'] for item in run['inputs'][2:]],
                         list(render.EXTRA_SOURCE_KINDS))
        self.assertEqual(run['inputs'][-1]['sources'][0]['sha256'], digest(member))
        finished = render.finish(self.task, run['id'], self._call(run))
        self.assertEqual(render.review(self.task, run['id'], self._report(finished))['status'], 'accepted')

    def test_extra_sources_reject_untyped_unmapped_and_nested_inputs(self):
        path = _image(self.task / 'attached.png', 84)
        planned = self._prepared()
        arbitrary = self._extra(path, 'business_asset')
        del arbitrary['source_kind']
        invalid = [
            (arbitrary, 'source_kind'),
            (self._extra(path, 'prototype'), 'source_kind'),
            (self._extra(path, 'reference_board'), 'non-empty sources'),
            (self._extra(path, 'reference_board', sources=[]), 'non-empty sources'),
            (self._extra(path, 'reference_board', sources=[{'path': str(self.gallery)}]), 'source_kind'),
            (self._extra(path, 'reference_board', sources=[
                {'path': str(self.gallery), 'source_kind': 'reference_board', 'sources': []}]), 'individual image'),
            (self._extra(path, 'design_system', sources=[{'path': str(self.gallery)}]), 'Only a reference_board'),
        ]
        for extra, message in invalid:
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, message):
                render.start(self.task, planned['id'], {**self.design, 'extra_inputs': [extra]})

    def test_prototype_hash_and_known_derivative_block_extra_inputs_and_board_members(self):
        prototype = _image(self.task / 'prototype.png', 81)
        derivative = _image(self.task / 'region.png', 82)
        self._register_prototypes(prototype, derivative)
        copy = self.task / 'renamed.png'
        copy.write_bytes(prototype.read_bytes())
        board = _image(self.task / 'presentation.png', 83)
        planned = self._prepared()
        for path in (prototype, derivative, copy):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, '需求原型'):
                extra = self._extra(path, 'app_screenshot')
                render.start(self.task, planned['id'], {**self.design, 'extra_inputs': [extra]})
            with self.subTest(member=path), self.assertRaisesRegex(ValueError, '需求原型'):
                extra = self._extra(board, 'reference_board', sources=[
                    {'path': str(path), 'source_kind': 'approved_design'},
                ])
                render.start(self.task, planned['id'], {**self.design, 'extra_inputs': [extra]})

    def test_registered_prototypes_block_lookups_edit_targets_bases_and_candidates(self):
        prototype = _image(self.task / 'input.png', 81)
        for asset in (self.gallery, self.component):
            self._register_prototypes(asset)
            with self.subTest(lookup=asset), self.assertRaisesRegex(ValueError, '需求原型'):
                self._started('candidate')
        self._register_prototypes(prototype)
        self.context.update(source=str(prototype), source_kind='app_screenshot')
        with self.assertRaisesRegex(ValueError, '需求原型'):
            self._started()
        self.context.update(source=None, base=str(prototype))
        for kind in ('state', 'candidate'):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, '需求原型'):
                self._started(kind, 'S02')
        self.context.update(base=None, direction=str(prototype))
        with self.assertRaisesRegex(ValueError, '需求原型'):
            self._started('base', 'S03')

    def test_registry_checks_previous_image_in_a_revision(self):
        started = self._started()
        finished = render.finish(self.task, started['id'], self._call(started))
        rejected = render.review(self.task, started['id'], self._report(finished, '按钮文案截断'))
        self._register_prototypes(self.gallery)
        self.gallery = _image(self.task / 'replacement.png', 180)
        with self.assertRaisesRegex(ValueError, f'需求原型.*{rejected["image"]}'):
            self._started(revise=started['id'])

    def test_open_help_lists_only_current_kinds_but_legacy_argument_still_opens_candidate(self):
        with patch.object(sys, 'argv', ['image_actions.py', 'open', '--help']):
            with redirect_stdout(StringIO()) as output, self.assertRaises(SystemExit) as exit_status:
                render.main()
        self.assertEqual(exit_status.exception.code, 0)
        self.assertIn('{base,state,candidate,preview}', output.getvalue())
        self.assertNotRegex(output.getvalue(), r'[{,]a[,}]')

        with patch.object(sys, 'argv', ['image_actions.py', 'open', str(self.task), 'a', 'P01', 'S01']):
            with redirect_stdout(StringIO()) as output:
                render.main()
        run = json.loads(output.getvalue())
        self.assertEqual(run['kind'], 'candidate')
        self.assertEqual(read_json(self.task / 'runs' / run['id'] / 'run.json'), run)

    def test_prepared_legacy_candidate_validates_unchanged_lookup_identities(self):
        planned, journal = self._prepared_legacy_candidate()
        hashes = {key: digest(journal.parent / name) for key, name in render.LOOKUPS.items()}

        started = render.start(self.task, planned['id'], self.design)
        self.assertEqual(started['kind'], 'candidate')
        self.assertEqual(started['lookup_receipts'], hashes)
        self.assertIn('候选方案图', started['imagegen_args']['prompt'])
        self.assertNotRegex(started['imagegen_args']['prompt'], r'\b[AB]\b')
        self.assertEqual(started['imagegen_args']['referenced_image_paths'],
                         [self.context['base'], str(self.gallery), str(self.component)])
        self.assertEqual(read_json(journal)['kind'], 'a')
        self.assertEqual({key: digest(journal.parent / name) for key, name in render.LOOKUPS.items()}, hashes)
        self.assertEqual(self._lookup(self.task, planned['id'])['gallery'], [str(self.gallery)])

    def test_started_legacy_candidate_keeps_prompt_and_receipt_through_review_and_revision(self):
        planned, journal = self._prepared_legacy_candidate()
        run = render.start(self.task, planned['id'], self.design)
        legacy_reason = '这是用户正在评阅的 B 结果。沿用本页任务和范围外内容，探索已授权范围内的布局。'
        prompt = run['imagegen_args']['prompt'].replace(run['inputs'][0]['reason'], legacy_reason)
        run['inputs'][0]['reason'] = legacy_reason
        run['imagegen_args']['prompt'] = prompt.replace('正式整屏候选方案图', '正式整屏 UI 效果图')
        run['kind'] = 'a'
        write_json(journal, run)
        call = self._call(run)

        with self.assertRaisesRegex(ValueError, 'prompt differs'):
            render.finish(self.task, run['id'], {**call, 'prompt': '新提示词'})
        finished = render.finish(self.task, run['id'], call)
        self.assertEqual(finished['kind'], 'candidate')
        accepted = render.review(self.task, run['id'], self._report(finished))
        self.assertEqual(accepted['context'], run['context'])
        self.assertEqual(accepted['imagegen_args'], run['imagegen_args'])
        self.assertEqual(accepted['inputs'], run['inputs'])
        self.assertEqual(accepted['lookup_receipts'], run['lookup_receipts'])
        self.assertEqual(accepted['call'], call)
        self.assertEqual(accepted['sha256'], call['output']['sha256'])

        archived = read_json(journal)
        self.assertEqual(archived, {**accepted, 'kind': 'a'})
        archived_bytes = journal.read_bytes()
        render.verify_run(self.task, archived)
        self.assertEqual(render.finish(self.task, archived['id'], call), accepted)
        self.assertEqual(render.review(self.task, archived['id'], archived['review']), accepted)
        revised = self._started('candidate', revise=archived['id'])
        self.assertIn(archived['image'], revised['imagegen_args']['referenced_image_paths'])
        self.assertNotRegex(revised['imagegen_args']['prompt'], r'\b[AB]\b')
        self.assertEqual(journal.read_bytes(), archived_bytes)
        _image(Path(archived['image']), 200)
        with self.assertRaisesRegex(ValueError, 'selected PNG is missing or changed'):
            render.verify_run(self.task, archived)

    def test_preview_is_text_only_and_exact_copies_are_excluded(self):
        preview = self._started('preview', 'D01')
        self.assertNotIn('referenced_image_paths', preview['imagegen_args'])
        self.assertEqual(self.searches, [])
        self.assertEqual(preview['lookup_receipts'], {})
        original = render.finish(self.task, preview['id'], self._call(preview))
        copy = self.task / 'renamed-preview.png'
        copy.write_bytes(Path(original['image']).read_bytes())
        planned = render.open_run(self.task, 'candidate', 'P01', 'S01')
        self._receipts(planned)
        design = {**self.design, 'extra_inputs': [
            self._extra(copy, 'approved_design')]}
        with self.assertRaisesRegex(ValueError, 'exact copy'):
            render.start(self.task, planned['id'], design)
        with self.assertRaisesRegex(ValueError, 'text only'):
            next_preview = render.open_run(self.task, 'preview', 'P01', 'D02')
            render.start(self.task, next_preview['id'], design)

    def test_rejects_invalid_call_input_and_png_then_finishes_same_registered_call(self):
        run = self._started()
        call = self._call(run)
        with self.assertRaisesRegex(ValueError, 'prompt'):
            render.finish(self.task, run['id'], {**call, 'prompt': 'A different prompt'})
        with self.assertRaisesRegex(ValueError, 'order'):
            render.finish(self.task, run['id'], {**call, 'inputs': call['inputs'][::-1]})
        output = Path(call['output']['path'])
        original = output.read_bytes()
        output.write_bytes(original[:-2])
        with self.assertRaisesRegex(ValueError, 'PNG'):
            render.finish(self.task, run['id'], call)
        output.write_bytes(original)
        modified = {**call, 'output': {**call['output'], 'size': [3, 2]}}
        with self.assertRaisesRegex(ValueError, 'size'):
            render.finish(self.task, run['id'], modified)
        finished = render.finish(self.task, run['id'], call)
        wrong = {**self._report(finished), 'image_sha256': 'wrong'}
        with self.assertRaisesRegex(ValueError, 'bind'):
            render.review(self.task, run['id'], wrong)
        with self.assertRaisesRegex(ValueError, 'already used'):
            other = self._started('candidate')
            render.finish(self.task, other['id'], {**self._call(other), 'call_reference': call['call_reference']})

    def test_actual_call_rejects_auto_attachments_and_unplanned_paths(self):
        for kind in ('base', 'preview'):
            with self.subTest(kind=kind):
                run = self._started(kind)
                call = self._call(run)
                expected_paths = run['imagegen_args'].get('referenced_image_paths', [])
                with self.assertRaisesRegex(ValueError, 'num_last_images_to_include'):
                    render.finish(self.task, run['id'], {**call, 'num_last_images_to_include': None})
                with self.assertRaisesRegex(ValueError, 'num_last_images_to_include'):
                    render.finish(self.task, run['id'], {**call, 'arguments': {'num_last_images_to_include': 1}})
                with self.assertRaisesRegex(ValueError, 'paths or order'):
                    render.finish(self.task, run['id'], {**call, 'arguments': {
                        'referenced_image_paths': [*expected_paths, '/some-implicit-input.png'],
                    }})
                self.assertEqual(render.finish(self.task, run['id'], {**call, 'arguments': {
                    'referenced_image_paths': expected_paths,
                }})['status'], 'finished')

    def test_board_members_are_frozen_and_late_registry_updates_block_finish_and_review(self):
        member = _image(self.task / 'catalog-asset.png', 88)
        board = _image(self.task / 'board.png', 89)
        extra = self._extra(board, 'reference_board', sources=[
            {'path': str(member), 'source_kind': 'business_asset'},
        ])
        planned = self._prepared()
        run = render.start(self.task, planned['id'], {**self.design, 'extra_inputs': [extra]})
        call = self._call(run)
        self._register_prototypes(member)
        with self.assertRaisesRegex(ValueError, '需求原型'):
            render.finish(self.task, run['id'], call)
        self._register_prototypes()
        contents = member.read_bytes()
        _image(member, 112)
        with self.assertRaisesRegex(ValueError, 'Input changed'):
            render.finish(self.task, run['id'], call)
        member.write_bytes(contents)
        finished = render.finish(self.task, run['id'], call)
        accepted = render.review(self.task, run['id'], self._report(finished))
        self._register_prototypes(member)
        with self.assertRaisesRegex(ValueError, '需求原型'):
            render.finish(self.task, run['id'], call)
        with self.assertRaisesRegex(ValueError, '需求原型'):
            render.review(self.task, run['id'], accepted['review'])

    def test_acceptable_old_extra_input_receipt_can_still_be_read(self):
        asset = _image(self.task / 'asset.png', 200)
        planned = self._prepared()
        run = render.start(self.task, planned['id'], {**self.design, 'extra_inputs': [
            self._extra(asset, 'business_asset'),
        ]})
        finished = render.finish(self.task, run['id'], self._call(run))
        accepted = render.review(self.task, run['id'], self._report(finished))
        del accepted['inputs'][-1]['source_kind']
        del accepted['design']['extra_inputs'][-1]['source_kind']
        journal = self.task / 'runs' / run['id'] / 'run.json'
        write_json(journal, accepted)
        before = journal.read_bytes()
        render.verify_run(self.task, read_json(journal))
        self.assertEqual(journal.read_bytes(), before)

    def test_old_started_run_with_unclassified_attachment_needs_a_new_plan(self):
        asset = _image(self.task / 'asset.png', 200)
        planned = self._prepared()
        run = render.start(self.task, planned['id'], {**self.design, 'extra_inputs': [
            self._extra(asset, 'business_asset'),
        ]})
        del run['inputs'][-1]['source_kind']
        journal = self.task / 'runs' / run['id'] / 'run.json'
        write_json(journal, run)
        with self.assertRaisesRegex(ValueError, 'prepared extra input lacks a supported source_kind'):
            render.finish(self.task, run['id'], self._call(run))
        self.assertEqual(render.abandon(self.task, run['id'], '按已核实来源重开。')['status'], 'abandoned')
        self.assertEqual(self._started()['status'], 'started')

    def test_independent_calls_can_return_identical_pngs_at_the_same_temporary_path(self):
        first = self._started('candidate')
        call = {**self._call(first), 'tool': 'image_gen.imagegen'}
        first = render.finish(self.task, first['id'], call)
        second = self._started('candidate')
        result = {
            **call, 'tool': 'imagegen-cli',
            'call_reference': {'chat': 'example-chat', 'call_id': 'distinct-cli-call'},
            'cli_approval': '用户选择用 CLI，原消息 example-chat#choose-cli',
        }
        second = render.finish(self.task, second['id'], result)
        self.assertEqual(first['sha256'], second['sha256'])
        self.assertNotEqual(first['image'], second['image'])
        self.assertEqual(first['call']['tool'], 'image_gen.imagegen')
        self.assertEqual(second['call']['tool'], 'imagegen-cli')

    def test_finish_can_resume_from_the_archived_original_if_the_tool_temp_file_disappears(self):
        run = self._started()
        call = self._call(run)
        with patch.object(render, '_save', side_effect=OSError('interrupted after copying the raw PNG')):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                render.finish(self.task, run['id'], call)
        Path(call['output']['path']).unlink()
        finished = render.finish(self.task, run['id'], call)
        self.assertEqual(finished['status'], 'finished')
        self.assertEqual(finished['sha256'], call['output']['sha256'])

    def test_changed_input_or_context_blocks_acceptance(self):
        run = self._started()
        call = self._call(run)
        original = self.component.read_bytes()
        _image(self.component, 160)
        with self.assertRaisesRegex(ValueError, 'Input changed'):
            render.finish(self.task, run['id'], call)
        self.component.write_bytes(original)
        finished = render.finish(self.task, run['id'], call)
        self.context['copy'].append('改过的文案')
        with self.assertRaisesRegex(ValueError, 'changed since start'):
            render.review(self.task, run['id'], self._report(finished))
        self.assertEqual(self.accepted, [])
        render.abandon(self.task, run['id'], '清单已变更，请按新范围制作。')

    def test_edit_to_frozen_lookup_receipt_blocks_finish(self):
        run = self._started()
        gallery = self.task / 'runs' / run['id'] / 'gallery.json'
        record = read_json(gallery)
        record['selected'][0]['reason'] = '事后改写参考用途'
        write_json(gallery, record)
        with self.assertRaisesRegex(ValueError, 'recorded query was changed'):
            render.finish(self.task, run['id'], self._call(run))

    def test_hard_pixel_size_requires_correction(self):
        self.design['required_size'] = [2, 4]
        run = self._started()
        finished = render.finish(self.task, run['id'], self._call(run))
        with self.assertRaisesRegex(ValueError, 'Record concrete problems'):
            render.review(self.task, run['id'], self._report(finished))
        report = self._report(finished, '原图是 2×3，尺寸要求是 2×4。')
        self.assertEqual(render.review(self.task, run['id'], report)['status'], 'rejected')

    def test_authorized_processing_keeps_raw_and_binds_review_and_states_to_selected_png(self):
        self.design['required_size'] = [4, 6]
        run = self._started()
        call = self._call(run)
        finished = render.finish(self.task, run['id'], call)
        raw = Path(finished['image'])
        raw_review = self._report(finished, '原图是 2×3，尺寸要求是 4×6。')
        render.review(self.task, run['id'], raw_review)
        processed_file = _image(self.task / 'resized.png', 1, size=(4, 6))
        receipt = {
            'source': str(raw.relative_to(self.task)), 'output': processed_file.name,
            'operations': '等比放大 2 倍，2×3 → 4×6。',
            'tool_reference': '实际尺寸转换调用 export#8',
            'scope_basis': '聊天 example-chat#allow-resize，用户允许不足时等比放大。',
        }
        with self.assertRaisesRegex(ValueError, 'user scope basis'):
            render.process(self.task, run['id'], {key: value for key, value in receipt.items() if key != 'scope_basis'})
        with self.assertRaisesRegex(ValueError, 'separate PNG'):
            render.process(self.task, run['id'], {**receipt, 'output': receipt['source']})
        processed = render.process(self.task, run['id'], receipt)
        self.assertEqual(processed['status'], 'finished')
        self.assertEqual(processed['size'], [4, 6])
        self.assertEqual(processed['processing']['source_size'], [2, 3])
        self.assertEqual(processed['processing_history'][0]['review'], raw_review)
        self.assertEqual(processed['call'], call)
        self.assertEqual(digest(raw), call['output']['sha256'])
        self.assertEqual(Path(processed['image']).read_bytes(), processed_file.read_bytes())
        with self.assertRaisesRegex(ValueError, 'selected PNG'):
            render.review(self.task, run['id'], raw_review)
        accepted = render.review(self.task, run['id'], self._report(processed))
        self.assertEqual(accepted['status'], 'accepted')
        self.assertEqual(read_json(self.state)['runs'][run['id']]['image'], processed['image'])
        processed_file.unlink()
        self.assertEqual(render.process(self.task, run['id'], receipt), accepted)
        self.assertEqual(render.finish(self.task, run['id'], call), accepted)
        self.context['base'] = accepted['image']
        state = self._started('state', 'S02')
        self.assertEqual(state['imagegen_args']['referenced_image_paths'][0], accepted['image'])
        render.verify_run(self.task, accepted)
        _image(raw, 200)
        with self.assertRaisesRegex(ValueError, 'original PNG behind the processed result'):
            render.verify_run(self.task, accepted)

    def test_processing_does_not_register_a_known_prototype_as_resized_output(self):
        prototype = _image(self.task / 'prototype.png', 91, size=(4, 6))
        renamed = self.task / 'processed.png'
        renamed.write_bytes(prototype.read_bytes())
        self._register_prototypes(prototype)
        run = self._started()
        finished = render.finish(self.task, run['id'], self._call(run))
        receipt = {'source': finished['image'], 'output': str(renamed), 'operations': '放大至四乘六',
                   'tool_reference': 'example#resize', 'scope_basis': '允许等比放大 example#approval'}
        with self.assertRaisesRegex(ValueError, '需求原型'):
            render.process(self.task, run['id'], receipt)
        _image(renamed, 92, size=(4, 6))
        processed = render.process(self.task, run['id'], receipt)
        self.assertEqual(processed['size'], [4, 6])
        self._register_prototypes(renamed)
        with self.assertRaisesRegex(ValueError, '需求原型'):
            render.process(self.task, run['id'], receipt)

    def test_recovers_a_review_after_workflow_commit_and_keeps_history(self):
        run = self._started()
        with self.assertRaisesRegex(ValueError, 'already has an open run'):
            render.open_run(self.task, 'base', 'P01', 'S01')
        finished = render.finish(self.task, run['id'], self._call(run))
        report = self._report(finished)

        def interrupted(*args):
            self._accept(*args)
            raise OSError('interrupted after workflow commit')

        with patch.object(render.workflow, 'accept', interrupted):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                render.review(self.task, run['id'], report)
        with self.assertRaisesRegex(ValueError, 'already accepted'):
            render.abandon(self.task, run['id'], '旧进程已结束')
        self.context['base'] = finished['image']
        self.assertEqual(render.review(self.task, run['id'], report)['status'], 'accepted')
        self.assertEqual(self.accepted, [run['id']])

    def test_review_interrupted_after_workflow_commit_can_be_abandoned_if_later_excluded(self):
        run = self._started()
        finished = render.finish(self.task, run['id'], self._call(run))
        report = self._report(finished)

        def interrupted(*args):
            self._accept(*args)
            raise OSError('interrupted after workflow commit')

        with patch.object(render.workflow, 'accept', interrupted):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                render.review(self.task, run['id'], report)
        self._register_prototypes(self.gallery)
        state = read_json(self.state)
        state['prototype_excluded_runs'] = [run['id']]
        write_json(self.state, state)
        with self.assertRaisesRegex(ValueError, '需求原型'):
            render.review(self.task, run['id'], report)
        abandoned = render.abandon(self.task, run['id'], '原图输入已登记为原型。')
        self.assertEqual(abandoned['status'], 'abandoned')
        self.assertEqual(abandoned['review'], report)
        self.gallery = _image(self.task / 'replacement.png', 180)
        self.assertEqual(self._started()['status'], 'started')

    def test_review_requires_main_when_thread_identity_is_available(self):
        write_json(self.state, {'runs': {}, 'approval_binding': {'chat_id': 'old-chat'}, 'active_chat': 'main-chat'})
        run = self._started()
        finished = render.finish(self.task, run['id'], self._call(run))
        with patch.dict(os.environ, {'CODEX_THREAD_ID': 'worker-chat'}):
            with self.assertRaisesRegex(ValueError, 'main agent'):
                render.review(self.task, run['id'], self._report(finished))
        with patch.dict(os.environ, {'CODEX_THREAD_ID': 'main-chat'}):
            self.assertEqual(render.review(self.task, run['id'], self._report(finished))['status'], 'accepted')


if __name__ == '__main__':
    unittest.main()
