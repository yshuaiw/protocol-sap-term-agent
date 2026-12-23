"""Abbreviation/full-name spellings inside longer names, and singular replacements of a plural request; no network."""
from backend.ai.spelled_forms import add_spelled_forms
from backend.mapping_forms import abbreviation_position, corrected, singular_replacements

TEXT = ['Adverse events of interest', 'adverse events (AEs) of interest are listed. An AE of interest is serious.',
        'An adverse event of interest-based rule. Non-adverse events of interest.']


def mention(mid, bid, text, cid):
    start = TEXT[int(bid[1])].index(text)
    return {'id': mid, 'doc_id': 'd', 'role': 'SAP', 'page': 1, 'region': 'body', 'block_id': bid, 'start': start,
            'end': start + len(text), 'text': text, 'context': TEXT[int(bid[1])], 'concept_id': cid,
            'candidates': [cid], 'status': 'confirmed', 'manual': False, 'review_origin': 'model',
            'model_link_status': 'supported'}


def project(extra=()):
    blocks = [{'id': f'b{i}', 'page': 1, 'region': 'body', 'text': t} for i, t in enumerate(TEXT)]
    concept = lambda cid, name, *aliases: {'id': cid, 'name': name, 'aliases': list(aliases), 'category': 'label', 'confirmed': True}
    return {'documents': [{'id': 'd', 'role': 'SAP', 'blocks': blocks}],
            'concepts': [concept('ae', 'adverse event', 'AE'), concept('aoi', 'AE of interest'), *[concept(*e) for e in extra]],
            'mentions': [mention('m1', 'b0', 'Adverse event', 'ae'), mention('m2', 'b1', 'AE of interest', 'aoi')]}


def test_spellings_the_documents_use_are_linked_and_model_mentions_stay():
    p = project()
    before = [dict(m) for m in p['mentions']]
    added = add_spelled_forms(p)
    assert {a['form'] for a in added} == {'adverse events of interest', 'adverse events (AEs) of interest'}
    assert all(a['concept_id'] == 'aoi' and a['from'] == 'AE of interest' for a in added)
    linked = {(m['block_id'], m['text'], m['status']) for m in p['mentions'] if m['concept_id'] == 'aoi'}
    assert linked == {('b0', 'Adverse events of interest', 'confirmed'), ('b1', 'AE of interest', 'confirmed'),
                      ('b1', 'adverse events (AEs) of interest', 'confirmed')}  # no hyphenated compounds in b2
    kept = {m['id']: m for m in p['mentions']}
    assert all((kept[m['id']]['start'], kept[m['id']]['concept_id']) == (m['start'], m['concept_id']) for m in before)


def test_shared_abbreviations_and_registered_spellings_are_left_alone():
    assert add_spelled_forms(project([('other', 'aggregate exposure', 'AE')])) == []
    p = project([('own', 'Adverse events of interest')])
    assert [a['form'] for a in add_spelled_forms(p)] == ['adverse events (AEs) of interest']


def news(request, *pairs):
    return [m['new'] for m in singular_replacements([{'old': o, 'new': n} for o, n in pairs], request)]


def test_a_singular_old_form_gets_the_singular_of_a_plural_target():
    new = 'adverse events of special interest'
    request = f'Rename AEs of interest to {new} (AESI).'
    assert news(request, ('AE of interest', new), ('AEs of interest', new)) == ['adverse event of special interest', new]
    assert news(request, ('AE of interest', new)) == ['adverse event of special interest']
    assert news(request, ('Adverse event of interest', new), ('adverse events of interest', new))[0] == 'adverse event of special interest'
    assert news('Rename irAEs to irToxicities.', ('irAE', 'irToxicities')) == ['irToxicity']


def test_mappings_without_a_clear_singular_stay():
    assert news('Rename AE to safety events.', ('AE', 'safety events')) == ['safety events']  # the request says so
    assert news('Rename arms to analyses.', ('arm', 'analyses')) == ['analyses']
    assert news('Rename AEs to events of arms.', ('AE', 'events of arms')) == ['events of arms']
    assert news('Rename Visit 1 to Enrollment Visit.', ('Visit 1', 'Enrollment Visit')) == ['Enrollment Visit']


def placed(request, *pairs, fix=abbreviation_position):
    return [m['new'] for m in fix([{'old': o, 'new': n} for o, n in pairs], request)]


def test_the_new_abbreviation_stands_after_the_whole_name():
    request = 'Rename AEs of interest to adverse events of special interest (AESI).'
    assert placed(request, ('adverse events (AEs) of interest', 'adverse events (AESIs) of special interest'),
                  ('adverse event (AE) of interest', 'adverse event (AESI) of special interest'), fix=corrected) == [
        'adverse events of special interest (AESI)', 'adverse event of special interest (AESI)']
    assert placed('Rename PTDV to ETDV (Early Visit).', ('premature visit (PTDV)', 'ETDV (Early Visit)')) == ['Early Visit (ETDV)']


def test_text_after_the_name_and_an_abbreviation_first_order_stay():
    request = 'Rename the study closure visit to End of Study Visit (EOSV).'
    assert placed(request, ('Study closure visit (SCV) day 0', 'End of Study Visit (EOSV) day 0')) == ['End of Study Visit (EOSV) day 0']
    assert placed('Use DSMB (Data Board).', ('DMC (Data Committee)', 'DSMB (Data Board)')) == ['DSMB (Data Board)']
