"""Same-referent concept merge after linking; scripted model answers, no network."""
from types import SimpleNamespace

from backend.ai.client import ModelError
from backend.ai.merging import candidate_pairs, merge_duplicates


def concept(cid, name, aliases=(), **extra):
    return {'id': cid, 'name': name, 'aliases': list(aliases), 'category': 'endpoint', 'confirmed': True,
            'review_origin': 'model', 'note': '', **extra}


def mention(mid, cid, text='x'):
    return {'id': mid, 'concept_id': cid, 'candidates': [cid], 'text': text, 'context': f'The {text} here.',
            'start': 4, 'end': 4 + len(text), 'status': 'confirmed'}


def project():
    concepts = [concept('esrd', 'ESRD', ['End stage renal disease']),
                concept('reach', 'Reaching end stage renal disease (ESRD)'),
                concept('egfr', 'eGFR'), concept('decline', 'Sustained decline in eGFR of at least 50%'),
                concept('pe', 'Primary endpoint'), concept('pes', 'Primary endpoints'),
                concept('noncv', 'non-CV death'), concept('cv', 'CV death'),
                concept('mine', 'Primary endpoint events', review_origin='reviewer'),
                concept('maybe', 'ESRD event', confirmed=False)]
    mentions = [mention('m1', 'esrd'), mention('m2', 'reach'), mention('m3', 'reach'), mention('m4', 'pe'),
                mention('m5', 'pes')]
    mentions[0]['candidates'] = ['esrd', 'reach']
    return {'concepts': concepts, 'mentions': mentions}


class Client:
    def __init__(self, same, fail=False):
        self.same, self.fail, self.payloads = same, fail, []
        self.settings = SimpleNamespace(concurrency=1, retries=0)

    def complete(self, stage, payload, schema):
        assert stage == 'linking_merge'
        self.payloads.append(payload)
        if self.fail:
            raise ModelError('scripted failure')
        return {'decisions': [{'pair_id': p['pair_id'], 'same': (p['a']['name'], p['b']['name']) in self.same,
                               'reason': 'Scripted.'} for p in p_list(payload)]}

    def accept(self):
        pass

    def last_cached(self):
        return False


def p_list(payload):
    return payload['pairs']


def names(pairs):
    return {(a['name'], b['name']) for a, b in pairs}


def test_candidates_need_surface_overlap_and_skip_reviewer_edited_unconfirmed_and_hyphenated():
    pairs = names(candidate_pairs(project()))
    assert ('ESRD', 'Reaching end stage renal disease (ESRD)') in pairs  # shared parenthetical abbreviation
    assert ('eGFR', 'Sustained decline in eGFR of at least 50%') not in pairs  # four extra words
    assert ('Primary endpoint', 'Primary endpoints') in pairs
    assert not any('non-CV death' in p for p in pairs)  # hyphenated compound
    assert not any('Primary endpoint events' in p or 'ESRD event' in p for p in pairs)


def test_only_pairs_the_model_judges_the_same_are_merged_into_the_larger_concept():
    p = project()
    run = {}
    merge_duplicates(p, Client({('ESRD', 'Reaching end stage renal disease (ESRD)')}), run)
    ids = [c['id'] for c in p['concepts']]
    assert 'esrd' not in ids and {'reach', 'pe', 'pes'} <= set(ids)  # "reach" has more mentions and keeps its name
    reach = next(c for c in p['concepts'] if c['id'] == 'reach')
    assert reach['aliases'] == ['ESRD', 'End stage renal disease'] and 'Merged same-referent' in reach['note']
    assert {m['concept_id'] for m in p['mentions'][:3]} == {'reach'} and p['mentions'][0]['candidates'] == ['reach']
    assert run['merged_concepts'] == [{'into': 'Reaching end stage renal disease (ESRD)', 'merged': ['ESRD'],
                                       'reasons': 'ESRD = Reaching end stage renal disease (ESRD): Scripted.'}]


def test_a_failed_merge_batch_merges_nothing_and_is_listed_as_unprocessed():
    p = project()
    run = {}
    before = [c['id'] for c in p['concepts']]
    merge_duplicates(p, Client(set(), fail=True), run)  # optional stage: generation continues
    assert [c['id'] for c in p['concepts']] == before
    assert run['merged_concepts'] == [] and run['unprocessed'][0]['stage'] == 'linking_merge'
