"""Document-only explanation proposals. Exact anchors establish location, never semantic truth."""
import hashlib
import json
from typing import Literal

from pydantic import Field

from .client import ModelError
from .schemas import Strict
from .concurrency import run_units
from .explanation_sources import source_packets
from ..operations import check


class Citation(Strict):
    block_id: str
    quote: str = Field(min_length=1, max_length=1800)
    support: str = Field(min_length=1, max_length=600, description='Explain which specific assertion this quotation supports, beyond mere occurrence of the term.')


class Claim(Strict):
    statement: str = Field(min_length=1, max_length=1500)
    kind: Literal['explicit', 'synthesis']
    evidence: list[Citation] = Field(min_length=1, max_length=8)


class ExplanationItem(Strict):
    concept_id: str
    claims: list[Claim] = Field(max_length=8)
    missing_reason: str = Field(max_length=600)


class ExplanationScan(Strict):
    concepts: list[ExplanationItem] = Field(max_length=6)


class Relationship(Strict):
    relationship: Literal['complementary', 'conflict', 'uncertain']
    reason: str = Field(min_length=1, max_length=1200)


def anchored_claim(item, units, documents, forms):
    lookup = {b['id']: (d, b) for d in documents for b in d['blocks']}
    allowed = {}
    for unit in units:
        allowed.setdefault(unit['block_id'], []).append((unit['start'], unit['end']))
    evidence = []
    for citation in item['evidence']:
        bid, quote = citation['block_id'], citation['quote']
        if bid not in allowed or quote.strip().casefold() in {f.strip().casefold() for f in forms}:
            raise ModelError('Explanation evidence is outside the submitted range or only repeats the term.')
        doc, block = lookup[bid]
        anchors = set()
        for start, end in allowed[bid]:
            pos = block['text'].find(quote, start, end)
            while pos >= 0:
                anchors.add((pos, pos + len(quote)))
                pos = block['text'].find(quote, pos + 1, end)
        if len(anchors) != 1:
            raise ModelError('Explanation quotation must uniquely match its submitted source range.')
        start, end = next(iter(anchors))
        evidence.append({**citation, 'doc_id': doc['id'], 'role': doc['role'], 'page': block['page'],
                         'region': block['region'], 'start': start, 'end': end,
                         'text_version': 'working_after_edits' if block.get('original_text', block['text']) != block['text'] else 'source_text',
                         'evidence_kind': block.get('evidence_kind', 'native_text')})
    digest = hashlib.sha256(json.dumps([item['statement'], item['kind'], evidence], sort_keys=True).encode()).hexdigest()[:32]
    return {**item, 'id': digest, 'evidence': evidence, 'review': 'pending', 'review_note': ''}


def evidence_current(claim, documents):
    blocks = {(d['id'], b['id']): b['text'] for d in documents for b in d['blocks']}
    return bool(claim.get('evidence')) and all(
        blocks.get((e['doc_id'], e['block_id']), '')[e['start']:e['end']] == e['quote']
        for e in claim['evidence'])


def supplement(project, client, concept_ids=None):
    """Read every range that names each selected concept (or its linked mentions); preserve partial evidence on failure.

    concept_ids=None explains every concept; otherwise only the selected ones change."""
    budget = min(max(6000, client.settings.chunk_chars), 40000)
    selected = [c for c in project['concepts'] if concept_ids is None or c['id'] in set(concept_ids)]
    packets, unsourced = source_packets({**project, 'concepts': selected}, budget, client.settings.chunk_units)
    state = {c['id']: {'claims': [], 'issues': [], 'missing_reasons': [], 'scanned': 0, 'total': 0} for c in selected}
    for concepts, _ in packets:
        for c in concepts:
            state[c['id']]['total'] += 1
    for cid in unsourced:
        state[cid]['missing_reasons'].append('No occurrence of the name or any alias was found in the selected text.')

    def scan(packet):
        concepts, ranges = packet
        refs = {f'T{i + 1}': c for i, c in enumerate(concepts)}
        payload = {'explanation_targets': [{'id': ref, 'name': c['name'], 'aliases': c['aliases']} for ref, c in refs.items()],
                   'source_ranges': ranges}
        response = client.complete('explanation_scan', payload, ExplanationScan)
        ids = [row['concept_id'] for row in response['concepts']]
        if len(ids) != len(set(ids)) or set(ids) != set(refs):
            raise ModelError('Explanation scan omitted, duplicated or invented concept references.')
        rows = []
        for row in response['concepts']:
            concept = refs[row['concept_id']]
            claims, issues = [], []
            for claim in row['claims']:
                try:
                    claims.append(anchored_claim(claim, ranges, project['documents'], [concept['name'], *concept['aliases']]))
                except ModelError as exc:
                    issues.append(str(exc))
            rows.append((concept['id'], claims, issues, row['missing_reason']))
        if not any(issues for _, _, issues, _ in rows):
            client.accept()  # A response with any unanchored claim is never cached.
        return rows

    all_complete = True
    try:
        outcomes = run_units(client, packets, scan, label='Explanation packets')
    except ModelError as exc:  # Fatal (credentials/quota/budget) or every packet failed: nothing further is sent.
        all_complete = False
        # Packets that finished before the stop keep their validated results; the rest report the stop reason.
        partial = getattr(exc, 'partial_outcomes', None) or [None] * len(packets)
        outcomes = [o or (None, str(exc)) for o in partial]
    for (rows, error), (concepts, _) in zip(outcomes, packets):
        if error:
            all_complete = False
            for c in concepts:
                state[c['id']]['issues'].append(error)
            continue
        for cid, claims, issues, missing in rows:
            target = state[cid]
            target['scanned'] += 1
            target['issues'].extend(issues)
            if not claims and missing not in target['missing_reasons']:
                target['missing_reasons'].append(missing)
            for claim in claims:
                if claim['id'] not in {c['id'] for c in target['claims']}:
                    target['claims'].append(claim)

    reviews = []
    for concept in selected:
        check()
        result = state[concept['id']]
        complete = result['scanned'] == result['total'] and not result['issues']
        if not complete:
            for old in concept.get('explanation', {}).get('claims', []):
                if evidence_current(old, project['documents']) and old['id'] not in {c['id'] for c in result['claims']}:
                    result['claims'].append({**old, 'previous_retained': True})
        result['relationship'] = 'not_assessed'
        result['reason'] = 'Model suggestions require assertion-by-assertion human evidence review.'
        if len(result['claims']) > 1:
            payload = {'concept': concept['name'], 'claims': result['claims']}
            if not complete:
                result['issues'].append('Relationship review not attempted after an incomplete evidence scan; claims retained separately.')
            elif len(json.dumps(payload, ensure_ascii=False)) > 50000:
                result['issues'].append('Too much sourced evidence for one relationship review; claims retained separately.')
            else:
                reviews.append((concept, payload))
        result['complete'] = complete

    def relate(item):
        relationship = client.complete('explanation_relation', item[1], Relationship)
        client.accept()
        return relationship

    try:
        related = run_units(client, reviews, relate, label='Relationship reviews') if reviews else []
    except ModelError as exc:
        all_complete = False
        partial = getattr(exc, 'partial_outcomes', None) or [None] * len(reviews)
        related = [o or (None, str(exc)) for o in partial]
    for (concept, _), (relationship, error) in zip(reviews, related):
        result = state[concept['id']]
        if error:
            result['issues'].append(error)
            result['complete'] = False
            all_complete = False
        else:
            result.update(relationship)

    for concept in selected:
        result = state[concept['id']]
        complete = result.pop('complete')
        result['status'] = ('conflict' if result['relationship'] == 'conflict' else
                            'needs_review' if result['claims'] else 'not_found') if complete else 'partial'
        concept['explanation'] = result
    counts = {key: sum(c['explanation']['status'] == key for c in selected)
              for key in ('needs_review', 'conflict', 'not_found', 'partial')}
    return {'status': 'completed' if all_complete and not counts['partial'] else 'partial', 'counts': counts,
            'requests_planned': len(packets), 'unsourced_concepts': len(unsourced),
            'notice': 'Explanations read every selected range that names a concept or alias (plus neighbours of short blocks). '
                      'Exact quotations prove source location only. Meaning, synthesis and conflicts require human review.'}
