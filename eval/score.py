#!/usr/bin/env python3
"""Score evidence-backed paired run manifests; this does not run verification."""

import argparse
import json
import math
from pathlib import Path
import sys


METRICS = ('wall_seconds', 'verification_wait_seconds', 'attempts', 'tokens',
           'invalid_intermediate_states', 'proof_escapes')
COUNTERS = frozenset(METRICS[2:])


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load(path):
    with open(path, encoding='utf-8') as file:
        return json.load(file, parse_constant=lambda value: (_ for _ in ()).throw(
            ValueError(f'invalid JSON number: {value}')))


def catalog_tasks(catalog):
    require(isinstance(catalog, dict) and isinstance(catalog.get('tasks'), list),
            'catalog must contain a task list')
    result = {}
    for task in catalog['tasks']:
        require(isinstance(task, dict), 'invalid catalog task')
        task_id, prompt = task.get('id'), task.get('prompt')
        require(isinstance(task_id, str) and bool(task_id) and
                isinstance(prompt, str) and bool(prompt) and task_id not in result,
                'invalid or duplicate catalog task')
        result[task_id] = prompt
    require(bool(result), 'empty task catalog')
    return result


def validate(run, mode, expected):
    require(isinstance(run, dict) and run.get('mode') == mode, f'expected {mode} run')
    for key in ('model', 'repository'):
        require(isinstance(run.get(key), str) and bool(run[key]), f'{mode}: invalid {key}')
    require(isinstance(run.get('budget'), dict) and bool(run['budget']), f'{mode}: invalid budget')
    for key in ('wall_seconds_per_task', 'tokens_per_task'):
        if key in run['budget']:
            value = run['budget'][key]
            require(type(value) in (int, float) and math.isfinite(value) and value > 0,
                    f'{mode}: invalid budget {key}')
    require(isinstance(run.get('tasks'), list), f'{mode}: missing tasks')
    tasks = {}
    for task in run['tasks']:
        require(isinstance(task, dict), f'{mode}: invalid task')
        task_id = task.get('id')
        require(isinstance(task_id, str) and task_id in expected and task_id not in tasks,
                f'{mode}: unknown or duplicate task {task_id!r}')
        require(task.get('prompt') == expected[task_id], f'{mode}: prompt mismatch for {task_id}')
        for key in METRICS:
            value = task.get(key)
            require(type(value) in (int, float) and math.isfinite(value) and value >= 0 and
                    (key not in COUNTERS or type(value) is int), f'{mode}/{task_id}: invalid {key}')
        require(task['verification_wait_seconds'] <= task['wall_seconds'],
                f'{mode}/{task_id}: verification wait exceeds wall time')
        for key in ('completed', 'contains_admit', 'checks_passed', 'contract_reviewed',
                    'contract_approved'):
            require(type(task.get(key)) is bool, f'{mode}/{task_id}: invalid {key}')
        verification = task.get('verification')
        require(isinstance(verification, dict), f'{mode}/{task_id}: missing verification')
        require(verification.get('method') in ('direct_fstar', 'norma_clean_crosschecked'),
                f'{mode}/{task_id}: invalid verification method')
        for key in ('strict', 'clean', 'independent'):
            require(type(verification.get(key)) is bool, f'{mode}/{task_id}: invalid {key}')
        exits = ['exit_code']
        if verification['method'] == 'norma_clean_crosschecked':
            exits.append('direct_exit_code')
        for key in exits:
            require(type(verification.get(key)) is int and verification[key] >= 0,
                    f'{mode}/{task_id}: invalid {key}')
        tasks[task_id] = task
    require(set(tasks) == set(expected), f'{mode}: tasks do not match catalog')
    return tasks


def score(tasks, budget):
    totals = {key: sum(task[key] for task in tasks.values()) for key in METRICS}
    totals.update(reported_completed=0, completed=0, successes=0, task_count=len(tasks))
    results = []
    for task_id, task in tasks.items():
        verification = task['verification']
        success = (task['completed'] and task['checks_passed'] and task['contract_reviewed'] and
                   task['contract_approved'] and task['attempts'] >= 4 and
                   not task['contains_admit'] and task['proof_escapes'] == 0 and
                   verification['method'] == 'norma_clean_crosschecked' and
                   verification['strict'] and verification['clean'] and verification['independent'] and
                   verification['exit_code'] == 0 and verification['direct_exit_code'] == 0 and
                   task['wall_seconds'] <= budget.get('wall_seconds_per_task', float('inf')) and
                   task['tokens'] <= budget.get('tokens_per_task', float('inf')))
        totals['reported_completed'] += task['completed']
        totals['completed'] += success
        totals['successes'] += success
        results.append({'id': task_id, 'success': success,
                        **{key: task[key] for key in METRICS},
                        'reported_completed': task['completed'], 'completed': success})
    return {'totals': totals, 'tasks': results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tasks', default=Path(__file__).with_name('tasks.json'))
    parser.add_argument('fresh')
    parser.add_argument('persistent')
    args = parser.parse_args()
    try:
        catalog = load(args.tasks)
        expected = catalog_tasks(catalog)
        fresh, persistent = load(args.fresh), load(args.persistent)
        fresh_tasks = validate(fresh, 'fresh', expected)
        persistent_tasks = validate(persistent, 'persistent', expected)
        for key in ('model', 'repository'):
            require(fresh[key] == persistent[key], f'pair mismatch: {key}')
        budget = json.dumps(fresh['budget'], sort_keys=True)
        require(budget == json.dumps(persistent['budget'], sort_keys=True), 'pair mismatch: budget')
        for task in catalog['tasks']:
            if 'paired_modes' in task:
                require(isinstance(task['paired_modes'], dict) and
                        budget == json.dumps(task['paired_modes'].get('budget'), sort_keys=True),
                        f"catalog budget mismatch for {task['id']}")
        print(json.dumps({'fresh': score(fresh_tasks, fresh['budget']),
                          'persistent': score(persistent_tasks, persistent['budget'])}, indent=2))
    except (OSError, ValueError, TypeError, OverflowError) as error:
        print(f'evaluation manifest error: {error}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
