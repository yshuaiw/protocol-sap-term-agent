"""Occurrence-based explanation retrieval and isolation. Scripted model outputs only."""
import json

import httpx

from backend.ai.client import ModelClient
from backend.ai.config import Settings
from backend.ai.explanation_sources import source_packets
from backend.ai.explanations import supplement


def block(i, text, region='body'):
    return {'id': f'b{i}', 'text': text, 'page': 1 + i // 10, 'region': region}


def project(blocks, concepts, mentions=()):
    return {'id': 'p', 'documents': [{'id': 'd', 'role': 'Protocol', 'blocks': blocks}],
            'concepts': [{'id': cid, 'name': name, 'aliases': aliases, 'definition': ''} for cid, name, aliases in concepts],
            'mentions': [{'concept_id': cid, 'block_id': bid} for cid, bid in mentions]}


def sent_ids(packets):
    return [[r['block_id'] for r in ranges] for _, ranges in packets]


def test_only_word_bounded_names_aliases_and_mentions_are_retrieved():
    filler = 'This long paragraph discusses unrelated procedures in detail. ' * 5
    blocks = [block(0, filler + 'Adverse events (AE) are reported.'), block(1, filler + 'VALUE of the lab test.'),
              block(2, filler + 'Nothing relevant here.'), block(3, filler + 'Linked by the model only.')]
    p = project(blocks, [('c', 'Adverse event', ['AE'])], mentions=[('c', 'b3')])
    packets, unsourced = source_packets(p, 20000, 16)
    assert sent_ids(packets) == [['b0', 'b3']] and not unsourced


def test_short_blocks_bring_neighbours_for_split_table_cells():
    blocks = [block(0, 'Abbreviation', 'table'), block(1, 'AE', 'table'), block(2, 'Adverse event', 'table'),
              block(3, 'Unrelated long text. ' * 20)]
    packets, _ = source_packets(project(blocks, [('c', 'AE', [])]), 20000, 16)
    assert sent_ids(packets) == [['b0', 'b1', 'b2']]


def test_large_concept_is_paged_alone_with_every_range_and_small_ones_share_requests():
    blocks = [block(i, f'CAB LA dosing paragraph {i}. ' + 'x' * 900) for i in range(30)]
    blocks += [block(30 + i, f'Visit {i} occurs on day {i}. ' + 'y' * 300) for i in range(8)]
    concepts = [('cab', 'CAB LA', [])] + [(f'v{i}', f'Visit {i}', []) for i in range(8)]
    packets, _ = source_packets(project(blocks, concepts), 6000, 16)
    cab = [ranges for targets, ranges in packets if targets[0]['id'] == 'cab']
    assert all(len(targets) == 1 for targets, _ in packets if targets[0]['id'] == 'cab')
    assert sorted(r['block_id'] for ranges in cab for r in ranges) == sorted(f'b{i}' for i in range(30))
    small = [targets for targets, _ in packets if targets[0]['id'] != 'cab']
    assert all(len(t) <= 6 for t in small) and sum(len(t) for t in small) == 8 and len(small) == 2


def test_long_block_is_split_into_overlapping_ranges_not_truncated():
    text = 'Visit 1 ' + 'z' * 15000
    packets, _ = source_packets(project([block(0, text)], [('v', 'Visit 1', [])]), 6000, 16)
    ranges = [r for _, rs in packets for r in rs]
    assert ranges[0]['start'] == 0 and ranges[-1]['end'] == len(text)
    assert all(b['start'] < a['end'] for a, b in zip(ranges, ranges[1:]))


def reply(data):
    return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(data)}}]})


def scripted(fail_names=()):
    calls = []
    def respond(request):
        payload = json.loads(json.loads(request.content)['messages'][1]['content'])
        calls.append(payload)
        if 'explanation_targets' not in payload:
            return reply({'relationship': 'complementary', 'reason': 'Compatible fixture details.'})
        if any(t['name'] in fail_names for t in payload['explanation_targets']):
            return httpx.Response(200, json={'choices': [{'finish_reason': 'length', 'message': {'content': '{'}}]})
        return reply({'concepts': [{'concept_id': t['id'], 'missing_reason': '', 'claims': [
            {'statement': r['text'], 'kind': 'explicit', 'evidence': [{'block_id': r['block_id'], 'quote': r['text'],
             'support': 'States the timing of this visit.'}]} for r in payload['source_ranges'] if t['name'] in r['text']][:8]}  # Schema cap.
            for t in payload['explanation_targets']]})
    respond.calls = calls
    return respond


def test_requests_scale_with_occurrences_and_failures_stay_isolated():
    blocks = [block(i, f'Visit {i % 12} occurs on day {i}. ' + 'Background text. ' * 12) for i in range(240)]
    concepts = [(f'v{i}', f'Visit {i}', []) for i in range(12)] + [('ghost', 'Never named', [])]
    p = project(blocks, concepts)
    transport = scripted(fail_names={'Visit 11'})
    client = ModelClient(Settings(api_key='fixture-key', concurrency=4, chunk_chars=20000, chunk_units=16), httpx.MockTransport(transport))
    summary = supplement(p, client)
    scans = [c for c in transport.calls if 'explanation_targets' in c]
    assert len(scans) < 12 * 240 / 16 / 6 * 3  # Far fewer than concept groups x whole-document chunks.
    by_id = {c['id']: c['explanation'] for c in p['concepts']}
    assert by_id['v11']['status'] == 'partial' and 'truncated' in by_id['v11']['issues'][0]
    assert by_id['v0']['status'] == 'needs_review' and by_id['v0']['scanned'] == by_id['v0']['total'] > 0
    assert by_id['ghost']['status'] == 'not_found' and by_id['ghost']['total'] == 0
    assert summary['status'] == 'partial' and summary['unsourced_concepts'] == 1
    assert all(t['name'] != 'Never named' for c in scans for t in c['explanation_targets'])
    assert any('claims' in c for c in transport.calls)  # Relationship reviews still run for complete concepts.
