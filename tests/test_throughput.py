"""Concurrency, isolation, retries and token admission. Scripted transports only; timings are not provider evidence."""
import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.ai import settings_routes
from backend.ai.client import ModelClient, ModelError
from backend.ai.concurrency import run_units
from backend.ai.config import Settings
from backend.ai.request_limits import RequestLimiter
from backend.ai.schemas import Extraction
from backend.ai.settings_store import SETTINGS_FILE, update_local
from backend.ai.workflow import generate_registry
from backend.operations import CURRENT, Cancelled, Operation
from tests.test_provider_settings import selection
from tests.test_request_pacing import Clock


def reply(content):
    return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(content)}}]})


def payload_of(request):
    return json.loads(json.loads(request.content)['messages'][1]['content'])


def fixture_project(blocks=12):
    return {'id': 'fixture', 'concepts': [], 'mentions': [], 'documents': [{'id': 'doc', 'role': 'Protocol', 'blocks': [
        {'id': f'b{i}', 'page': 1, 'region': 'body', 'text': f'Arm {i} receives treatment.'} for i in range(blocks)]}]}


def scripted(fail=lambda chunk: False, delay=0, seen=None):
    """Discovery names every block's arm; linking creates one group per candidate."""
    lock, state = threading.Lock(), {'active': 0, 'peak': 0}
    def respond(request):
        data = payload_of(request)
        with lock:
            state['active'] += 1
            state['peak'] = max(state['peak'], state['active'])
        try:
            time.sleep(delay)
            if 'chunks' in data:
                if seen is not None:
                    seen.append(data['chunks'][0]['block_id'])
                if fail(data['chunks']):
                    return httpx.Response(200, json={'choices': [{'finish_reason': 'length', 'message': {'content': '{'}}]})
                return reply({'mentions': [{'block_id': c['block_id'], 'term_text': c['text'].split(' receives')[0],
                    'context_quote': c['text'], 'canonical_name': c['text'].split(' receives')[0], 'category': 'treatment',
                    'definition': 'Fixture arm.', 'reason': 'Named arm.'} for c in data['chunks']]})
            return reply({'assignments': [{'candidate_id': c['id'], 'group_id': 'new:' + c['id'], 'canonical_name': c['canonical_name'],
                'category': c['category'], 'definition': c['definition'], 'reason': 'Fixture grouping.', 'ambiguous': False}
                for c in data['candidates']]})
        finally:
            with lock:
                state['active'] -= 1
    respond.state = state
    return respond


def client(transport, **settings):
    return ModelClient(Settings(api_key='fixture-key', chunk_units=2, **settings), transport=httpx.MockTransport(transport))


def test_concurrent_discovery_matches_serial_order_and_overlaps_requests():
    serial, parallel = fixture_project(), fixture_project()
    generate_registry(serial, client(scripted()), {})
    transport = scripted(delay=.05)
    generate_registry(parallel, client(transport, concurrency=4), {})
    assert transport.state['peak'] > 1
    assert [m['text'] for m in parallel['mentions']] == [m['text'] for m in serial['mentions']]
    assert [(m['block_id'], m['start'], m['end']) for m in parallel['mentions']] == \
           [(m['block_id'], m['start'], m['end']) for m in serial['mentions']]


@pytest.mark.parametrize('retries', [0, 2])
def test_failed_batch_is_isolated_with_ranges_after_configured_retries(retries):
    seen = []
    p, run = fixture_project(), {}
    generate_registry(p, client(scripted(fail=lambda chunks: chunks[0]['block_id'] == 'b4', seen=seen),
                                concurrency=3, retries=retries), run)
    assert seen.count('b4') == 1 + retries
    assert run['status'] == 'completed_with_gaps' and [u['batch'] for u in run['unprocessed']] == [2]
    assert [r['block_id'] for r in run['unprocessed'][0]['ranges']] == ['b4', 'b5']
    assert 'truncated' in run['unprocessed'][0]['error'] and run['coverage_gaps']
    assert {m['block_id'] for m in p['mentions']} == {f'b{i}' for i in range(12)} - {'b4', 'b5'}


def test_retry_recovers_a_transient_output_failure():
    attempts = []
    def flaky(chunks):
        attempts.append(chunks[0]['block_id'])
        return chunks[0]['block_id'] == 'b0' and attempts.count('b0') == 1
    p, run = fixture_project(4), {}
    generate_registry(p, client(scripted(fail=flaky), retries=1), run)
    assert run['status'] == 'completed' and not run.get('unprocessed') and len(p['mentions']) == 4


def test_fatal_provider_error_stops_the_whole_run():
    calls = []
    def deny(request):
        calls.append(request)
        return httpx.Response(401, json={})
    with pytest.raises(ModelError) as error:
        generate_registry(fixture_project(), client(deny, concurrency=4, retries=3), {})
    assert error.value.fatal and len(calls) <= 4  # No retries and no new batches after an account error.


def test_every_batch_failing_raises_instead_of_reporting_an_empty_register():
    with pytest.raises(ModelError, match='truncated'):
        generate_registry(fixture_project(4), client(scripted(fail=lambda chunks: True), concurrency=2), {})


def test_cancellation_stops_scheduling_and_propagates():
    op, calls = Operation(None, 'test'), []
    def respond(request):
        calls.append(request)
        op.cancel()
        return scripted()(request)
    token = CURRENT.set(op)
    try:
        with pytest.raises(Cancelled):
            generate_registry(fixture_project(), client(respond, concurrency=3), {})
    finally:
        CURRENT.reset(token)
    assert len(calls) <= 3 and not op.cache


def test_run_units_preserves_input_order_with_isolated_errors():
    c = ModelClient(Settings(api_key='k', concurrency=4))
    def work(n):
        time.sleep(.01 * (5 - n))
        if n == 2:
            raise ModelError('isolated')
        return n * 10
    assert run_units(c, range(5), work) == [(0, None), (10, None), (None, 'isolated'), (30, None), (40, None)]


def test_token_window_delays_until_estimated_usage_expires_and_settles_upward():
    clock = Clock()
    gate = RequestLimiter(clock=lambda: clock.now, sleep=clock.sleep)
    first = {}
    assert gate.acquire('openai', 'm', 1000, 10000, 6000, first) == 0
    gate.settle(first, 9000)
    gate.settle(first, 10)  # Never lowered below the reservation.
    assert gate.acquire('openai', 'm', 1000, 10000, 2000) >= 59
    assert gate.acquire('openai', 'other', 1000, 10000, 9000) == 0  # Models stay independent.
    assert gate.acquire('openai', 'big', 1000, 10000, 50000) == 0  # Oversized request admitted into an empty window.


def test_client_reserves_estimated_tokens_and_records_tpm():
    clock = Clock()
    gate = RequestLimiter(clock=lambda: clock.now, sleep=clock.sleep)
    settings = Settings(api_key='k', provider='openai', model='m', max_output_tokens=4000,
                        rate_limits={'openai': {'m': 1000}}, token_limits={'openai': {'m': 6000}})
    c = ModelClient(settings, transport=httpx.MockTransport(lambda r: reply({'mentions': []})), limiter=gate)
    c.complete('discovery', {'chunks': []}, Extraction)
    c.complete('discovery', {'chunks': [1]}, Extraction)
    assert c.records[0]['tpm_limit'] == 6000 and c.records[0]['estimated_tokens'] > 4000
    assert c.records[1]['rate_wait_seconds'] >= 59
    groq = ModelClient(Settings(api_key='k', max_output_tokens=4000, rate_limits={'groq': {'openai/gpt-oss-20b': 1000}},
                                token_limits={'groq': {'openai/gpt-oss-20b': 6000}}),
                       transport=httpx.MockTransport(lambda r: reply({'mentions': []})), limiter=gate)
    groq.complete('discovery', {'chunks': []}, Extraction)
    groq.complete('discovery', {'chunks': [1]}, Extraction)
    assert groq.records[0]['estimated_tokens'] < 4000 and groq.records[1]['rate_wait_seconds'] < 1  # Only RPM spacing.


def test_reasoning_effort_per_stage_cache_identity_and_recovery(tmp_path):
    bodies = []
    def respond(request):
        body = json.loads(request.content)
        bodies.append(body)
        if body.get('reasoning_effort') == 'high':
            return httpx.Response(400, json={'error': {'message': 'Unsupported parameter: reasoning_effort'}})
        return reply({'mentions': []})
    def run(**reasoning):
        c = ModelClient(Settings(api_key='k', provider='openai', model='m', reasoning={'discovery': 'default', **reasoning}),
                        transport=httpx.MockTransport(respond), cache_dir=tmp_path)
        c.complete('discovery', {'x': 1}, Extraction)
        c.accept()
        return c
    run()
    assert 'reasoning_effort' not in bodies[-1]
    run()
    assert len(bodies) == 1  # Model default reproduces the historical cache identity.
    run(discovery='low')
    assert len(bodies) == 2 and bodies[-1]['reasoning_effort'] == 'low'
    recovered = run(discovery='high')
    assert 'reasoning_effort' not in bodies[-1] and recovered.records[-1]['reasoning_recovery']
    groq = ModelClient(Settings(api_key='k', reasoning={'linking': 'medium', 'discovery': 'default'}),
                       transport=httpx.MockTransport(respond))
    groq.complete('discovery', {}, Extraction)
    assert bodies[-1]['reasoning_effort'] == 'low'  # Historical GPT-OSS default is kept.
    other = ModelClient(Settings(api_key='k', provider='deepseek', model='m', reasoning={'discovery': 'low'}),
                        transport=httpx.MockTransport(respond))
    other.complete('discovery', {}, Extraction)
    assert 'reasoning_effort' not in bodies[-1]


def test_throughput_and_tpm_settings_persist_and_validate(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_routes, 'ROOT', tmp_path)
    update_local(tmp_path, selection=selection())
    loaded = Settings.load(tmp_path)
    assert (loaded.concurrency, loaded.retries, loaded.chunk_units, loaded.reasoning['discovery']) == (8, 1, 16, 'low')
    app = TestClient(main.app)
    saved = app.put('/api/ai/throughput', json={'concurrency': 12, 'retries': 0, 'chunk_units': 8, 'chunk_chars': 7000,
                                                'reasoning': {'vision': 'default'}})
    assert saved.status_code == 200, saved.text
    assert saved.json()['throughput']['concurrency'] == 12 and saved.json()['throughput']['reasoning']['vision'] == 'default'
    loaded = Settings.load(tmp_path)
    assert (loaded.concurrency, loaded.retries, loaded.chunk_units, loaded.chunk_chars) == (12, 0, 8, 7000)
    before = (tmp_path / SETTINGS_FILE).read_bytes()
    for bad in ({'concurrency': 0}, {'retries': 9}, {'reasoning': {'vision': 'maximum'}}, {'unknown': 1}, {'chunk_units': True}):
        assert app.put('/api/ai/throughput', json=bad).status_code == 400
    assert (tmp_path / SETTINGS_FILE).read_bytes() == before
    result = app.put('/api/ai/rate-limits', json={'provider': 'openai', 'model': 'm', 'rpm': 900, 'tpm': 1000000})
    assert result.status_code == 200 and Settings.load(tmp_path).request_tpm('openai', 'm') == 1000000
    assert app.put('/api/ai/rate-limits', json={'provider': 'openai', 'model': 'm', 'rpm': 900, 'tpm': 10}).status_code == 400
    app.put('/api/ai/rate-limits', json={'provider': 'openai', 'model': 'm', 'rpm': 900, 'tpm': None})
    assert Settings.load(tmp_path).request_tpm('openai', 'm') is None
    assert app.put('/api/ai/throughput', json={'concurrency': 2}, headers={'origin': 'https://evil.example'}).status_code == 403


def test_paid_account_rpm_above_one_thousand_is_accepted(tmp_path):
    update_local(tmp_path, selection=selection())
    for rpm in (4000, 100000):
        update_local(tmp_path, rate_limit={'provider': 'openai', 'model': 'gpt-6.1-terra', 'rpm': rpm})
        assert Settings.load(tmp_path).request_rpm('openai', 'gpt-6.1-terra') == rpm
    clock = Clock()
    gate = RequestLimiter(clock=lambda: clock.now, sleep=clock.sleep)
    assert gate.acquire('openai', 'gpt-6.1-terra', 4000) == 0
    assert gate.acquire('openai', 'gpt-6.1-terra', 4000) < .1  # 15 ms spacing plus the safety margin.
