"""Program phrase rewrites around a renamed form: coordinated phrases and a repeated head word; no network."""
from backend.registry import reindex_after_edits
from backend.revisions import patch_blocks, preview

TEXT = ['Time to CV or renal death and CV/renal death. CV death occurred. CV or non-CV death.',
        'PRIMARY AND SECONDARY VARIABLES. The primary variable is listed.',
        'Patients have an SCV visit. The study closure visit ends it.']


def mention(mid, bid, form, concept, occurrence=0):
    text = TEXT[int(bid[1])]
    start = -1
    for _ in range(occurrence + 1):
        start = text.find(form, start + 1)
    return {'id': mid, 'doc_id': 'd', 'role': 'SAP', 'page': 1, 'region': 'body', 'block_id': bid, 'start': start,
            'end': start + len(form), 'text': form, 'context': text, 'concept_id': concept, 'candidates': [concept],
            'status': 'confirmed', 'manual': False}


def project():
    blocks = [{'id': f'b{i}', 'page': 1, 'region': 'body', 'text': t} for i, t in enumerate(TEXT)]
    concepts = [{'id': cid, 'name': name, 'aliases': aliases, 'category': 'endpoint', 'confirmed': True}
                for cid, name, aliases in [('cv', 'CV death', []), ('pv', 'primary variable', []),
                                           ('scv', 'Study closure visit', ['SCV']), ('crd', 'CV or renal death', []),
                                           ('rd', 'Renal death', [])]]
    mentions = [mention('m1', 'b0', 'CV or renal death', 'crd'), mention('m2', 'b0', 'CV death', 'cv'),
                mention('m3', 'b1', 'primary variable', 'pv'), mention('m4', 'b2', 'SCV', 'scv'),
                mention('m5', 'b2', 'study closure visit', 'scv'), mention('m6', 'b0', 'renal death', 'rd', 1)]
    return {'revision': 1, 'concepts': concepts, 'mentions': mentions,
            'documents': [{'id': 'd', 'role': 'SAP', 'blocks': blocks}]}


def rows(plan):
    return [(i['text'], i['new'], i['proposal']) for i in plan['items']]


def test_a_coordination_sharing_the_head_renames_the_modifier():
    plan = preview(project(), 'cv', {'CV death': 'cardiovascular death'})
    assert rows(plan) == [('CV death', 'cardiovascular death', 'update'), ('CV', 'cardiovascular', 'update'),
                          ('CV', 'cardiovascular', 'update'), ('CV', 'cardiovascular death', 'update')]
    assert [i['phrase_new'] for i in plan['items'][1:]] == ['cardiovascular or renal death', 'cardiovascular/renal death',
                                                             'cardiovascular death or non-CV death']
    assert plan['items'][1]['container_text'] == 'CV or renal death' and plan['items'][2]['nested_in'] is None


def test_a_coordination_sharing_the_modifier_gets_the_new_head_in_the_occurrence_case():
    plan = preview(project(), 'pv', {'primary variable': 'primary endpoint'})
    assert rows(plan) == [('primary variable', 'primary endpoint', 'update'), ('PRIMARY', 'PRIMARY ENDPOINT', 'update')]
    assert plan['items'][1]['phrase_new'] == 'PRIMARY ENDPOINT AND SECONDARY VARIABLES'
    assert [i['proposal'] for i in preview(project(), 'pv', {'primary variable': 'primary endpoint'}, 'Protocol')['items']] == ['preserve', 'preserve']


def test_a_word_repeating_the_new_abbreviations_expansion_is_dropped():
    plan = preview(project(), 'scv', {'SCV': 'EOSV', 'Study closure visit': 'End of Study Visit'})
    assert rows(plan)[0] == ('SCV visit', 'EOSV', 'update')  # the article an stays right
    assert rows(preview(project(), 'scv', {'SCV': 'EOSV'}))[0] == ('SCV', 'EOSV', 'update')  # no expansion mapped


def test_approving_phrase_rows_keeps_containers_and_adds_no_phrase_alias():
    p = project()
    plan = preview(p, 'cv', {'CV death': 'cardiovascular death'})
    ids = [i['id'] for i in plan['items']]
    patch_blocks(p, plan, ids)
    reindex_after_edits(p, plan, ids)
    text = p['documents'][0]['blocks'][0]['text']
    assert text == ('Time to cardiovascular or renal death and cardiovascular/renal death. cardiovascular death occurred.'
                    ' cardiovascular death or non-CV death.')
    renal = next(m for m in p['mentions'] if m['id'] == 'm6')
    assert text[renal['start']:renal['end']] == 'renal death' and renal['concept_id'] == 'rd'
    container = next(m for m in p['mentions'] if m['id'] == 'm1')
    assert (container['concept_id'], text[container['start']:container['end']]) == ('crd', 'cardiovascular or renal death')
    assert not any(' or ' in a or '/' in a for a in next(c for c in p['concepts'] if c['id'] == 'cv')['aliases'])
