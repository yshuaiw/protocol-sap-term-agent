"""Request scope, document-history zones and unmapped spellings in rename previews; scripted model, no network."""
from types import SimpleNamespace

import pytest

from backend.ai.review import interpret_request, review_plan
from backend.document_history import history_blocks
from backend.revisions import preview

CONCEPT = {'id': 'c1', 'name': 'Data Monitoring Committee', 'category': 'label', 'aliases': ['DMC']}


def block(bid, text, region='body'):
    return {'id': bid, 'text': text, 'region': region, 'page': 1}


def project(protocol, sap=()):
    docs = [{'role': 'Protocol', 'blocks': list(protocol)}, {'role': 'SAP', 'blocks': list(sap)}]
    mentions = []
    for doc in docs:
        for b in doc['blocks']:
            for form in ('Data Monitoring Committee', 'DMC'):
                start = b['text'].find(form)
                if start >= 0 and b['region'] not in ('header', 'footer'):
                    mentions.append({'id': f"m{len(mentions)}", 'block_id': b['id'], 'start': start, 'end': start + len(form),
                                     'text': form, 'context': b['text'], 'concept_id': 'c1', 'candidates': ['c1'],
                                     'status': 'confirmed', 'role': doc['role'], 'page': 1, 'region': b['region']})
    return {'revision': 3, 'concepts': [CONCEPT], 'documents': docs, 'mentions': mentions}


def proposals(plan):
    return [(i['context'][:12], i['text'], i['proposal']) for i in plan['items']]


def test_history_zone_runs_from_its_heading_to_the_next_capital_heading():
    blocks = [block('a', 'VERSION HISTORY ........ 2'), block('b', 'VERSION HISTORY'), block('h', 'Study Code X', 'header'),
              block('c', 'Clarifying the Data Monitoring Committee role', 'table'), block('d', 'Appendix D and E', 'table'),
              block('e', 'Version 3.0 changes', 'table'), block('f', 'PROTOCOL SYNOPSIS'), block('g', 'The DMC meets.')]
    assert history_blocks({'documents': [{'blocks': blocks}]}) == {'b', 'c', 'd', 'e'}
    sap = [block('s1', 'AMENDMENT HISTORY'), block('s2', '1 February 2017 Version 1.0 signed', 'heading'),
           block('s3', '10.1 Version 3.0 was prepared', 'heading'), block('s4', 'Removed the DMC review.'),
           block('s5', '11.1 Appendix tables', 'heading'), block('s6', 'DMC outputs.')]
    assert history_blocks({'documents': [{'blocks': sap}]}) == {'s1', 's2', 's3', 's4'}


def test_scope_history_and_unmapped_spellings_are_preserved():
    p = project([block('p1', 'VERSION HISTORY'), block('p2', 'Clarifying the Data Monitoring Committee role', 'table'),
                 block('p3', 'PROTOCOL SYNOPSIS'), block('p4', 'The Data Monitoring Committee (DMC) meets.')],
                [block('s1', 'The Data Monitoring Committee reviews data.')])
    p['mentions'][-2]['status'] = 'unresolved'  # an unmapped spelling stays unchanged whatever its link status
    mappings = {'Data Monitoring Committee': 'Data Safety Monitoring Board'}
    assert proposals(preview(p, 'c1', mappings)) == [
        ('Clarifying t', 'Data Monitoring Committee', 'preserve'), ('The Data Mon', 'Data Monitoring Committee', 'update'),
        ('The Data Mon', 'DMC', 'preserve'), ('The Data Mon', 'Data Monitoring Committee', 'update')]
    sap_only = preview(p, 'c1', mappings, 'SAP')
    assert [i['proposal'] for i in sap_only['items']] == ['preserve', 'preserve', 'preserve', 'update']
    assert sap_only['scope'] == 'SAP' and 'limits the rename to the SAP' in sap_only['items'][1]['reason']
    with pytest.raises(ValueError, match='Scope'):
        preview(p, 'c1', mappings, 'Appendix')


class Client:
    def __init__(self, answer=None):
        self.answer, self.payloads, self.records = answer, [], []
        self.settings = SimpleNamespace(provider='scripted', provenance=lambda: {'provider': 'scripted'})

    def complete(self, stage, payload, schema):
        self.payloads.append((stage, payload))
        if stage == 'rename_review':
            return {'decisions': [{'mention_id': m['id'], 'decision': 'update', 'reason': 'Same committee.',
                                   'evidence': m['text'], 'semantic_risk': False} for m in payload['mentions']]}
        return self.answer

    def accept(self):
        pass


def test_review_sends_the_request_and_applies_its_document_scope():
    p = project([block('p4', 'The Data Monitoring Committee meets.')], [block('s1', 'The Data Monitoring Committee reviews.')])
    client = Client()
    plan = review_plan(p, 'c1', {'Data Monitoring Committee': 'DSMB'}, client, ' In the SAP, say DSMB. ', 'SAP')
    (stage, payload), = client.payloads
    assert stage == 'rename_review' and payload['request'] == 'In the SAP, say DSMB.' and plan['request'] == payload['request']
    assert [i['proposal'] for i in plan['items']] == ['preserve', 'update']
    review_plan(p, 'c1', {'Data Monitoring Committee': 'DSMB'}, client)
    assert 'request' not in client.payloads[-1][1]  # no request: the payload (and its cache identity) is unchanged


def test_interpretation_keeps_the_document_scope():
    answer = {'concept_id': 'c1', 'reason': 'Rename.', 'semantic_risk': False, 'document_scope': 'SAP',
              'mappings': [{'old': 'DMC', 'new': 'DSMB'}]}
    result = interpret_request({'concepts': [CONCEPT]}, 'In the SAP, rename DMC to DSMB.', Client(answer))
    assert result['status'] == 'proposed' and result['document_scope'] == 'SAP'


@pytest.mark.parametrize('before,text,new,expected', [
    ('If needed, a ', 'PTDV', 'ETDV', 'an ETDV'),
    ('death or an ', 'CV death', 'cardiovascular death', 'a cardiovascular death'),
    ('A ', 'study closure visit', 'End of Study Visit', 'An End of Study Visit'),
    ('at a ', 'DMC', 'DSMB', 'DMC'),            # article already right: span unchanged
    ('Cohort A ', 'PTDV', 'ETDV', 'PTDV'),      # a capital A mid-sentence is a label
    ('an ', 'FAS', 'Union set', 'a Union set'),
    ('a ', 'visit', '8-week visit', 'visit'),   # a number first: sound unclear, left alone
])
def test_a_preceding_article_follows_the_replacement(before, text, new, expected):
    from backend.revisions import with_article
    start, old, replaced = with_article(before + text, len(before), text, new)
    assert replaced == (expected if expected != text else new) and (before + text)[start:] == old


@pytest.mark.parametrize('source,text,new,expected_text,expected_new', [
    ('at visit 2 and 7 only', 'visit 2', 'Randomization Visit', 'visit 2 and 7', 'Randomization Visit and visit 7'),
    ('visit 2, 5, PTDV and SCV', 'visit 2', 'Randomization Visit', 'visit 2, 5', 'Randomization Visit, visit 5'),
    ('Visits 2 and 7', 'Visits 2', 'Randomization Visits', 'Visits 2', 'Randomization Visits'),  # plural head: left alone
    ('visit 2 to 4', 'visit 2', 'Randomization Visit', 'visit 2', 'Randomization Visit'),          # a range
    ('Stage 2 and 30 mg', 'Stage 2', 'Part B', 'Stage 2', 'Part B'),                               # a quantity
])
def test_numbers_listed_after_a_renamed_label_get_its_head_word(source, text, new, expected_text, expected_new):
    from backend.revisions import with_listed_numbers
    start = source.index(text)
    end, old, replaced = with_listed_numbers(source, start + len(text), text, new)
    assert (old, replaced) == (expected_text, expected_new) and source[start:end] == old
