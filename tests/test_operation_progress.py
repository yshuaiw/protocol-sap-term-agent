"""Live operation progress for unit stages (discovery, vision, explanations). Scripted transports only."""
import json
import threading
from types import SimpleNamespace

import httpx

from backend.ai.client import ModelError
from backend.ai.concurrency import run_units
from backend.ai.explanations import supplement
from backend.ai.workflow import generate_registry
from backend.operations import CURRENT, Operation
from tests.test_explanation_sources import block, project
from tests.test_throughput import client, fixture_project, payload_of, reply, scripted


def within(op, action):
    token = CURRENT.set(op)
    try:
        return action()
    finally:
        CURRENT.reset(token)


def test_labelled_units_publish_completed_failed_cache_hits_and_run_attempts():
    fake = SimpleNamespace(settings=SimpleNamespace(concurrency=2, retries=0), http_attempts=7,
                           last_cached=lambda: True, _pending_cache=None)
    op = Operation(None, 'test')
    op.progress = {'candidates_total': 3}

    def work(item):
        if item == 1:
            raise ModelError('fixture failure')
        return item

    within(op, lambda: run_units(fake, [0, 1, 2], work, label='Explanation packets'))
    assert op.progress == {'units_label': 'Explanation packets', 'units_total': 3, 'units_completed': 2,
                           'units_failed': 1, 'cache_hits': 2, 'http_attempts': 7}
    untouched = Operation(None, 'test')
    within(untouched, lambda: run_units(fake, [0, 2], work))
    assert untouched.progress == {}


def test_discovery_progress_is_live_while_batches_run():
    op, seen, lock = Operation(None, 'test'), [], threading.Lock()
    base = scripted()

    def transport(request):
        if 'chunks' in payload_of(request):
            with lock:
                seen.append(dict(op.progress))
        return base(request)

    within(op, lambda: generate_registry(fixture_project(blocks=8), client(transport), {}))
    assert [s['units_label'] for s in seen] == ['Discovery batches'] * 4
    assert [s['units_completed'] for s in seen] == [0, 1, 2, 3] and {s['units_total'] for s in seen} == {4}
    assert seen[-1]['http_attempts'] == 3  # Run-wide attempts before the fourth request.


def test_explanation_stage_replaces_linking_progress_with_packet_counts():
    p = project([block(i, f'Visit {i} occurs on day {i}.') for i in range(3)],
                [(f'v{i}', f'Visit {i}', []) for i in range(3)])

    def transport(request):
        data = payload_of(request)
        return reply({'concepts': [{'concept_id': t['id'], 'claims': [], 'missing_reason': 'Fixture: no explanation.'}
                                   for t in data['explanation_targets']]})

    op = Operation(None, 'test')
    op.progress = {'candidates_total': 3, 'candidates_completed': 3, 'http_attempts': 800}
    within(op, lambda: supplement(p, client(transport)))
    assert op.progress['units_label'] == 'Explanation packets' and 'candidates_total' not in op.progress
    assert op.progress['units_completed'] == op.progress['units_total'] > 0 and op.progress['units_failed'] == 0
    assert op.progress['http_attempts'] == op.progress['units_total']
    assert json.dumps(op.progress)  # Served as-is by /api/operations.
