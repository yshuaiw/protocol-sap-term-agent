"""Focused-mode run hygiene: failed-attempt records, 429 retry bounds, partial explanation results, output budgets.
Scripted transports only; they do not measure provider latency, cost or quality."""
import json

import httpx
import pytest

from backend.ai.client import ModelClient, ModelError
from backend.ai.concurrency import with_retries
from backend.ai.config import Settings
from backend.ai.explanations import supplement
from backend.ai.schemas import Extraction
from tests.test_explanation_sources import block, project


def ok(content):
    return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(content)}}]})


def test_failed_attempts_leave_a_record_and_exhausted_429_is_not_retried_by_the_unit():
    requests = []
    def limited(request):
        requests.append(request)
        return httpx.Response(429, headers={'retry-after': '0'}, json={})
    client = ModelClient(Settings(api_key='fixture-key', retries=2), transport=httpx.MockTransport(limited))
    with pytest.raises(ModelError) as caught:
        with_retries(client, lambda: client.complete('discovery', {'part': 1}, Extraction))
    # One call: the first attempt plus two in-call rate waits; unit retries would have tripled this.
    assert len(requests) == client.http_attempts == 3 and caught.value.retryable is False
    record, = client.records
    assert record['failed'] and record['http_status'] == 429 and record['request_attempts'] == 3
    assert record['usage'] == {} and not record['cached'] and 'fixture-key' not in json.dumps(record)


def test_fatal_stop_keeps_explanation_packets_that_already_finished():
    filler = ' detail' * 600
    p = project([block(i, f'Visit {i} occurs on day {i}.' + filler) for i in range(3)],
                [(f'v{i}', f'Visit {i}', []) for i in range(3)])
    sent = []
    def reply(request):
        targets = json.loads(json.loads(request.content)['messages'][1]['content'])['explanation_targets']
        sent.append(targets[0]['name'])
        if len(sent) == 2:
            return httpx.Response(401, json={})
        return ok({'concepts': [{'concept_id': t['id'], 'claims': [], 'missing_reason': 'Fixture: no definition.'} for t in targets]})
    client = ModelClient(Settings(api_key='fixture-key', chunk_chars=6000), transport=httpx.MockTransport(reply))
    result = supplement(p, client)
    status = {c['id']: c['explanation']['status'] for c in p['concepts']}
    assert len(sent) == 2 and status['v0'] == 'not_found'  # Finished before the credential stop.
    assert status['v1'] == status['v2'] == 'partial' and result['status'] == 'partial'


def test_openai_sends_stage_sized_output_budgets_and_other_providers_keep_the_run_cap():
    bodies = []
    def reply(request):
        bodies.append(json.loads(request.content))
        return ok({'mentions': []})
    for provider in ('openai', 'groq'):
        client = ModelClient(Settings(api_key='fixture-key', provider=provider, model='fixture-model', max_output_tokens=16384),
                             transport=httpx.MockTransport(reply))
        client.complete('discovery', {'part': provider}, Extraction)
    sizes = [b.get('max_completion_tokens', b.get('max_tokens')) for b in bodies]
    assert sizes == [12288, 16384]


def test_discovery_keeps_every_abbreviation_list_entry_with_its_expansion():
    """D25/D27/D28: every abbreviation-list row is a label; abbreviation and expansion are two occurrences."""
    from backend.ai.prompts import TASKS
    task = TASKS['discovery']
    assert 'EVERY entry of an abbreviation list' in task and 'laboratory test, diagnosis' in task and 'expansion' in task
    assert task.index('Abbreviation-list rule') < task.index('Outside abbreviation lists, exclude')
    # v8: the no-skip rule is limited to the list; contents entries and topic headings are not terms by themselves.
    assert 'do not skip any row of the abbreviation list' in task and 'NOT abbreviation lists and NOT definitions' in task
