"""Read the skill's fixed YAML schema and render a derived status view."""
import json
import re
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

MANIFEST_PATH = Path(__file__).resolve().parents[1] / 'workflow.yaml'
# The executable handlers require these stages and evidence dependencies.
ROUTES = {
    'production': ('refine', 'present', 'extend', 'deliver'),
    'page_exploration': ('explore',),
}
_EVIDENCE = {
    'refine': ('page_base', 'apply_selected_design'),
    'present': ('sample_presentation',),
    'extend': ('state_permission', 'page_state'),
    'explore': ('exploration_request', 'exploration_candidate', 'exploration_decision'),
    'deliver': ('delivery_package', 'delivery_review', 'delivery_submission'),
}
_INDEPENDENT_CHECKS = {'refine'}
_ENTRY = re.compile(r'^([a-z][a-z0-9_.]*):[ \t]+(.+)$')
_YAML_ESCAPES = re.compile(r'[\x7f-\x9f\u2028\u2029\ud800-\udfff\ufffe\uffff]')
_ACTION_REASONS = {
    'generate_or_record_sample': '等待当前需求的本页已审基准图。',
    'revise_sample': '本页基准已变更或已被拒绝，等待新版。',
    'refine_selected_design': '用户已选择方向，等待据此完成本页新版基准图。',
    'present_sample': '样板已通过检查，等待实际展示。',
    'await_state_permission': '该状态缺少当前范围和版本的制作许可。',
    'generate_or_record_extensions': '等待从当前基准生成和审核该状态。',
    'resolve_exploration': '需要核对本页探索决定或已变化的基准图。',
    'generate_or_record_exploration': '等待本页通过主审的正式候选图。',
    'present_exploration': '候选已通过审查，等待实际展示。',
    'await_direction_choice': '已展示当前候选，等待用户选择方案或沿用当前成图。',
    'open_revision': '已有正式判退，按 revise 提供的轮次另开修订。',
    'resolve_visual_blocker': '视觉问题未解，补充原因及新策略后再修。',
    'build_delivery': '等待当前版本的交付包。',
    'review_delivery': '交付包已组装，等待逐屏终审。',
    'submit_delivery': '当前交付包已终审，等待实际提交。',
}


@dataclass(frozen=True)
class RouteManifest:
    _routes: dict
    _steps: dict

    @property
    def modes(self):
        return tuple(self._routes)

    def stages(self, mode):
        return {stage: list(evidence) for stage, evidence in self._routes[mode].items()}

    def step_file(self, stage):
        return self._steps[stage]

    def stage_for(self, mode, evidence):
        for stage, names in self._routes[mode].items():
            if evidence in names:
                return stage
        raise ValueError(f'workflow.yaml: {evidence} is unavailable in route.{mode}')


def _read_entries(path):
    entries = {}
    for number, line in enumerate(path.read_text(encoding='utf-8').split('\n'), 1):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        match = _ENTRY.fullmatch(line)
        if match is None:
            raise ValueError(f'workflow.yaml:{number}: expected a top-level key and a JSON-compatible value')
        key, value = match.groups()
        if key in entries:
            raise ValueError(f'workflow.yaml:{number}: duplicate key {key}')
        try:
            entries[key] = json.loads(value)
        except json.JSONDecodeError as error:
            raise ValueError(f'workflow.yaml:{number}: invalid value for {key}') from error
    return entries


def _take(entries, key):
    if key not in entries:
        raise ValueError(f'workflow.yaml: missing {key}')
    return entries.pop(key)


def _names(value, key):
    if not isinstance(value, list) or not value or any(not isinstance(name, str) for name in value):
        raise ValueError(f'workflow.yaml: {key} must be a nonempty list of names')
    if len(value) != len(set(value)):
        raise ValueError(f'workflow.yaml: {key} contains duplicate names')
    return value


def _step(root, stage, name):
    key = f'step.{stage}'
    if not isinstance(name, str) or '\\' in name or ':' in name:
        raise ValueError(f'workflow.yaml: {key} must be a relative Markdown path')
    relative = Path(name)
    if (relative.is_absolute() or relative.parts[:2] != ('references', 'steps') or
            '..' in relative.parts or relative.suffix != '.md'):
        raise ValueError(f'workflow.yaml: {key} must be a Markdown path under references/steps')
    try:
        path = (root / relative).resolve()
    except (OSError, RuntimeError) as error:
        raise ValueError(f'workflow.yaml: {key} cannot be resolved') from error
    if not path.is_relative_to(root / 'references' / 'steps') or not path.is_file():
        raise ValueError(f'workflow.yaml: {key} must resolve to an existing step inside references/steps')
    return path.relative_to(root).as_posix()


def load_route_manifest(path=None):
    path = Path(MANIFEST_PATH if path is None else path).absolute()
    try:
        entries = _read_entries(path)
    except OSError as error:
        raise ValueError(f'workflow.yaml: cannot read {path}') from error
    version = _take(entries, 'schema_version')
    if type(version) is not int or version != 1:
        raise ValueError('workflow.yaml: unsupported schema_version')
    steps = {stage: _step(path.parent.resolve(), stage, _take(entries, f'step.{stage}'))
             for stage in _EVIDENCE}
    if len(steps) != len(set(steps.values())):
        raise ValueError('workflow.yaml: stages must have distinct step files')
    routes = {}
    for mode, supported in ROUTES.items():
        route_key = f'route.{mode}'
        stages = _names(_take(entries, route_key), route_key)
        if tuple(stages) != supported:
            raise ValueError(f'workflow.yaml: {route_key} has missing, unsupported or out-of-order stages')
        route = {}
        for stage in stages:
            key = f'evidence.{stage}'
            names = _names(_take(entries, key), key)
            supported_evidence = _EVIDENCE[stage]
            if unknown := set(names) - set(supported_evidence):
                raise ValueError(f'workflow.yaml: {key} has unsupported evidence {sorted(unknown)}')
            if missing := set(supported_evidence) - set(names):
                raise ValueError(f'workflow.yaml: {key} is missing evidence {sorted(missing)}')
            if stage not in _INDEPENDENT_CHECKS and tuple(names) != supported_evidence:
                raise ValueError(f'workflow.yaml: {key} has out-of-order evidence dependencies')
            route[stage] = tuple(names)
        routes[mode] = route
    if entries:
        raise ValueError(f'workflow.yaml: unknown or unused keys {sorted(entries)}')
    return RouteManifest(routes, steps)


def _yaml_value(value):
    return _YAML_ESCAPES.sub(lambda match: f'\\u{ord(match[0]):04x}',
                             json.dumps(value, ensure_ascii=False))


def _display_name(name):
    if Path(name).is_absolute() or PureWindowsPath(name).is_absolute():
        return '[路径已隐藏]'
    return name


def _pending_reason(action, blocker):
    if action in _ACTION_REASONS:
        return _ACTION_REASONS[action]
    reason = blocker['reason']
    if reason.startswith('Missing file:') or reason.endswith(': missing evidence path'):
        return '缺少证据文件或它引用的材料。'
    if reason.startswith('Empty file:'):
        return '证据文件或它引用的材料为空。'
    return '证据需要补充或修正。'


def render_status_yaml(family, next_result):
    """Project the checked route onto display fields without copying raw evidence."""
    gate = 'recorded' if next_result['gate_recorded'] else 'pending'
    status = {'family': _display_name(family)}
    status.update((key, next_result[key]) for key in ('mode', 'stage', 'status', 'next_action'))
    if 'step_file' in next_result:
        status['step_file'] = next_result['step_file']
    status['gate_level'] = next_result.get('gate_level', gate)
    lines = [f'{key}: {_yaml_value(value)}' for key, value in status.items()]
    blocker = next_result.get('blocker')
    if blocker is None:
        lines.append('pending: null')
    else:
        evidence = blocker.get('evidence')
        why = _pending_reason(next_result['next_action'], blocker)
        lines.extend(['pending:', f'  evidence: {_yaml_value(evidence)}', f'  why: {_yaml_value(why)}'])
    screens = next_result.get('screens', {})
    if screens:
        lines.append('screens:')
        for name, progress in screens.items():
            lines.extend([f'  - id: {_yaml_value(_display_name(name))}',
                          f"    status: {_yaml_value(progress['status'])}"])
            if progress.get('attempts'):
                lines.append('    attempts: ' + _yaml_value(progress['attempts']))
    else:
        lines.append('screens: []')
    return '\n'.join(lines) + '\n'
