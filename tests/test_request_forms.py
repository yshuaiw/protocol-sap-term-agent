"""Old forms a naming request names but the register lacks; scripted interpretation answers, no network."""
import pytest

from backend.ai.review import InterpretationFailed, interpret_request

TEXT = ['Withdrawal of informed consent ends follow-up.', 'AEs of interest are recorded. Treatment continues.',
        'After withdrawal of consent no data are collected.']


class Client:
    def __init__(self, answer):
        self.answer = answer

    def complete(self, stage, payload, schema):
        return self.answer

    def accept(self):
        pass


def project():
    blocks = [{'id': f'b{i}', 'page': 1, 'region': 'body', 'text': t} for i, t in enumerate(TEXT)]
    return {'revision': 1, 'mentions': [], 'documents': [{'id': 'd', 'role': 'Protocol', 'blocks': blocks}],
            'concepts': [{'id': 'woc', 'name': 'Withdrawal of consent', 'category': 'label', 'aliases': ['WoC'],
                          'confirmed': True},
                         {'id': 'ae', 'name': 'Adverse event', 'category': 'label', 'aliases': ['AE', 'Treatment'],
                          'confirmed': True}]}


def answer(concept_id, *pairs, category='label'):
    return {'concept_id': concept_id, 'reason': 'Rename.', 'semantic_risk': False, 'new_concept_category': category,
            'mappings': [{'old': o, 'new': n} for o, n in pairs]}


def test_a_named_unregistered_form_found_in_the_documents_joins_the_chosen_concept():
    p = project()
    result = interpret_request(p, 'Say withdrawal of consent instead of withdrawal of informed consent.',
                               Client(answer('woc', ('withdrawal of informed consent', 'withdrawal of consent'))))
    assert result['status'] == 'proposed' and result['concept_id'] == 'woc'
    assert result['mappings'] == [{'old': 'withdrawal of informed consent', 'new': 'withdrawal of consent'}]
    assert result['registered_forms'] == [{'form': 'withdrawal of informed consent', 'concept_id': 'woc',
                                           'new_concept': False, 'occurrences': 1}]
    assert 'withdrawal of informed consent' in p['concepts'][0]['aliases']
    linked = [m for m in p['mentions'] if m['text'] == 'Withdrawal of informed consent']
    assert len(linked) == 1 and linked[0]['concept_id'] == 'woc' and linked[0]['status'] == 'confirmed'


def test_a_named_term_without_a_concept_becomes_a_new_confirmed_concept():
    p = project()
    result = interpret_request(p, 'Rename AEs of interest to adverse events of special interest (AESI).',
                               Client(answer('', ('AEs of interest', 'adverse events of special interest'), category='endpoint')))
    new = p['concepts'][-1]
    assert result['concept_id'] == new['id'] and result['registered_forms'][0]['new_concept']
    assert (new['name'], new['category'], new['confirmed'], new['review_origin']) == ('AEs of interest', 'endpoint', True, 'request')
    assert [m['text'] for m in p['mentions'] if m['concept_id'] == new['id']] == ['AEs of interest']


@pytest.mark.parametrize('request_text,pairs,reason', [
    ('Rename the committee to the board.', [('Data Monitoring Committee', 'Board')], 'not in the request'),
    ('Rename quality of life to HRQoL.', [('quality of life', 'HRQoL')], 'not in the documents'),
])
def test_a_form_the_request_does_not_name_or_the_documents_lack_is_not_registered(request_text, pairs, reason):
    p = project()
    before = [dict(c, aliases=list(c['aliases'])) for c in p['concepts']]
    with pytest.raises(InterpretationFailed):
        interpret_request(p, request_text, Client(answer('', *pairs)))
    assert p['concepts'] == before and p['mentions'] == [], reason


def test_a_form_of_another_concept_or_a_generic_word_is_left_out():
    p = project()
    result = interpret_request(p, 'Rename WoC and withdrawal of informed consent and treatment to WC.',
                               Client(answer('woc', ('WoC', 'WC'), ('Treatment', 'WC'), ('withdrawal of informed consent', 'WC'))))
    assert [m['old'] for m in result['mappings']] == ['WoC', 'withdrawal of informed consent']
    assert result['dropped_mappings'] == [{'old': 'Treatment', 'new': 'WC'}]  # registered for another concept
    assert 'Treatment' not in p['concepts'][0]['aliases']


def test_a_generic_single_word_is_not_registered_as_an_alias():
    p = project()
    with pytest.raises(InterpretationFailed, match='unregistered'):
        interpret_request(p, 'Rename follow-up data to records.', Client(answer('woc', ('data', 'records'))))
    assert p['concepts'][0]['aliases'] == ['WoC']


def test_case_variants_of_one_old_form_share_the_first_mapping():
    result = interpret_request(project(), 'Rename WoC to WC.', Client(answer('woc', ('WoC', 'WC'), ('woc', 'wc'))))
    assert result['mappings'] == [{'old': 'WoC', 'new': 'WC'}]
