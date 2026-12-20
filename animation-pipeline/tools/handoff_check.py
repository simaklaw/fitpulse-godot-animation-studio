"""T7.40: read-only handoff checker for the FitPulse hand-rig work.

Stdlib only. Never executes commands from data files, never installs
anything, never writes outside an explicit --write-index target.
Exit codes: 0 verified, 1 regression/invalid, 2 required input missing.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATE_PATH = ROOT / 'docs/handoff/handoff_state.json'
SOURCE = ROOT / 'characters/meshy/meshy_rigged.glb'
EXPECTED_SHA = '4523b5f9f568148f5f14b14d293d9b23130dd046f0a0263b2bb3d5fc52b71aab'
STATUSES = {'pending', 'running', 'verified', 'blocked', 'rejected'}
REQUIRED_STAGE_KEYS = {'id', 'title', 'status', 'dependencies', 'evidence', 'limits', 'next_action'}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def git_value(root: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def load_state(path: Path = STATE_PATH) -> dict:
    return json.loads(path.read_text(encoding='utf-8'))


def validate_state(state: dict, root: Path = ROOT) -> list[str]:
    """Return a list of problems; empty means the handoff state is sound."""
    errors: list[str] = []
    if state.get('schema') != 1:
        errors.append('schema must be 1')
    if state.get('source_glb_sha256') != EXPECTED_SHA:
        errors.append('source_glb_sha256 drifted from the pinned production hash')
    stages = state.get('stages')
    if not isinstance(stages, list) or not stages:
        return errors + ['stages must be a non-empty list']
    ids = [s.get('id') for s in stages if isinstance(s, dict)]
    if len(ids) != len(set(ids)):
        errors.append('duplicate stage ids')
    known = set(ids)
    for stage in stages:
        if not isinstance(stage, dict):
            errors.append('stage is not an object')
            continue
        sid = stage.get('id', '?')
        missing = REQUIRED_STAGE_KEYS - set(stage)
        if missing:
            errors.append(f'{sid}: missing keys {sorted(missing)}')
            continue
        if stage['status'] not in STATUSES:
            errors.append(f"{sid}: unknown status {stage['status']!r}")
        for dep in stage['dependencies']:
            if dep not in known:
                errors.append(f'{sid}: unknown dependency {dep!r}')
            if dep == sid:
                errors.append(f'{sid}: self dependency')
        if stage['status'] == 'verified':
            if not stage['evidence']:
                errors.append(f'{sid}: verified without evidence')
            for rel in stage['evidence']:
                if '://' in rel:
                    continue
                if not (root / rel).exists():
                    errors.append(f'{sid}: evidence file missing: {rel}')
        if stage['status'] in ('blocked', 'rejected') and not stage.get('limits'):
            errors.append(f'{sid}: blocked/rejected without limits explanation')
    # Cycle detection over the dependency graph.
    graph = {s['id']: list(s['dependencies']) for s in stages if isinstance(s, dict) and 'id' in s}
    visiting, done = set(), set()

    def visit(node: str) -> bool:
        if node in done:
            return False
        if node in visiting:
            return True
        visiting.add(node)
        cycle = any(visit(child) for child in graph.get(node, []) if child in graph)
        visiting.discard(node)
        done.add(node)
        return cycle

    if any(visit(node) for node in graph):
        errors.append('dependency cycle detected')
    return errors


def next_stage(state: dict) -> dict | None:
    verified = {s['id'] for s in state['stages'] if s['status'] == 'verified'}
    for stage in state['stages']:
        if stage['status'] in ('pending', 'running') and set(stage['dependencies']) <= verified:
            return stage
    return None


def capture_scenes(root: Path = ROOT) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for clip in ('001', '004', '016', '044'):
        found[clip] = sorted(p.name for p in (root / 'assets sport').glob(f'AS_*_{clip}_*.scn'))
    return found


def preflight(root: Path = ROOT, state_path: Path = STATE_PATH) -> tuple[int, dict]:
    report: dict = {'root': str(root), 'checks': {}, 'errors': []}
    head = git_value(root, 'rev-parse', 'HEAD')
    branch = git_value(root, 'rev-parse', '--abbrev-ref', 'HEAD')
    report['checks']['git'] = {'head': head, 'branch': branch}
    if head is None:
        report['errors'].append('not a git checkout')
    if not SOURCE.exists():
        report['errors'].append(f'missing source GLB: {SOURCE}')
        return 2, report
    actual = sha256_file(SOURCE)
    report['checks']['source_glb'] = {'sha256': actual, 'pinned': actual == EXPECTED_SHA}
    if actual != EXPECTED_SHA:
        report['errors'].append('production GLB changed; refusing to proceed')
        return 1, report
    scenes = capture_scenes(root)
    report['checks']['capture_scenes'] = scenes
    missing = [clip for clip, names in scenes.items() if not names]
    if missing:
        report['errors'].append(f'missing capture scenes: {missing}')
        return 2, report
    doubled = [clip for clip, names in scenes.items() if len(names) > 1]
    if doubled:
        report['errors'].append(f'ambiguous capture scenes: {doubled}')
        return 1, report
    report['checks']['python'] = sys.version.split()[0]
    node = subprocess.run(['node', '--version'], capture_output=True, text=True, timeout=30)
    report['checks']['node'] = node.stdout.strip() if node.returncode == 0 else None
    if node.returncode != 0:
        report['errors'].append('node unavailable (needed for Zstd capture reader)')
        return 2, report
    zstd = subprocess.run(
        ['node', '-e', 'process.exit(typeof require("node:zlib").zstdDecompressSync==="function"?0:3)'],
        capture_output=True, text=True, timeout=30)
    report['checks']['node_zstd'] = zstd.returncode == 0
    if zstd.returncode != 0:
        report['errors'].append('node lacks zstdDecompressSync (need Node >= 22.15)')
        return 2, report
    try:
        state = load_state(state_path)
    except (OSError, json.JSONDecodeError) as exc:
        report['errors'].append(f'handoff state unreadable: {exc}')
        return 1, report
    problems = validate_state(state, root)
    report['checks']['state_errors'] = problems
    base = state.get('base_commit')
    report['checks']['base_commit'] = base
    # Advisory only: CI checkouts are shallow, so the ancestor object may be
    # absent even though the branch genuinely descends from it. Presence is
    # reported, never required; the pinned GLB hash above is the hard gate.
    report['checks']['base_commit_present'] = (
        None if not base else git_value(root, 'cat-file', '-t', base) == 'commit')
    if problems:
        report['errors'].extend(problems)
        return 1, report
    nxt = next_stage(state)
    report['next'] = None if nxt is None else {'id': nxt['id'], 'title': nxt['title'], 'next_action': nxt['next_action']}
    return 0, report


def module_index(tools_dir: Path) -> dict:
    """Tiny stdlib map of modules: docstring head, imports, public defs."""
    index: dict[str, dict] = {}
    for path in sorted(tools_dir.glob('*.py')):
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except (SyntaxError, UnicodeDecodeError):
            continue
        imports, defs = [], []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports += [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.append(node.module)
            elif isinstance(node, (ast.FunctionDef, ast.ClassDef)) and not node.name.startswith('_'):
                defs.append(node.name)
        doc = (ast.get_docstring(tree) or '').splitlines()
        index[path.name] = {
            'summary': doc[0] if doc else '',
            'imports': sorted({i.split('.')[0] for i in imports}),
            'defs': sorted(set(defs)),
        }
    return index


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('preflight', 'next', 'index'))
    parser.add_argument('--json', action='store_true', help='machine-readable output')
    args = parser.parse_args(argv)
    if args.command == 'index':
        data = module_index(ROOT / 'animation-pipeline/tools')
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True))
        else:
            for name, info in data.items():
                print(f"{name}: {info['summary']}")
                print(f"  imports: {', '.join(info['imports'])}")
                print(f"  defs: {', '.join(info['defs'][:14])}")
        return 0
    code, report = preflight()
    if args.command == 'next':
        nxt = report.get('next')
        if args.json:
            print(json.dumps({'exit': code, 'next': nxt, 'errors': report['errors']}, ensure_ascii=False, indent=1))
        elif nxt:
            print(f"Следующий этап: {nxt['id']} — {nxt['title']}")
            print(f"Действие: {nxt['next_action']}")
        else:
            print('Нет доступного следующего этапа (всё проверено или заблокировано).')
            for error in report['errors']:
                print(f'Ошибка: {error}')
        return code
    if args.json:
        print(json.dumps({'exit': code, **report}, ensure_ascii=False, indent=1))
    else:
        checks = report['checks']
        print(f"Корень: {report['root']}")
        print(f"Git: {checks['git']['branch']} @ {str(checks['git']['head'])[:12]}")
        print(f"Production GLB: {'не изменён' if checks['source_glb']['pinned'] else 'ИЗМЕНЁН'}")
        print(f"Сцены захвата: {checks['capture_scenes']}")
        print(f"Python {checks['python']}, Node {checks['node']}, Zstd: {checks['node_zstd']}")
        for error in report['errors']:
            print(f'Ошибка: {error}')
        if report.get('next'):
            print(f"Следующий этап: {report['next']['id']} — {report['next']['title']}")
    return code


if __name__ == '__main__':
    raise SystemExit(main())
