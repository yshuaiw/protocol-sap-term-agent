"""Unresolved preview rows are the reviewer's decision: each can be ticked and applied as a reviewer override."""
import pytest

from backend import main
from backend.revisions import approvable, patch_blocks
from tests.test_workflow import client, confirm, create, plan  # noqa: F401 (fixture)


def apply(client, p, ids):
    return client.post(f"/api/projects/{p['id']}/plans/{p['plans'][-1]['id']}/apply", json={
        'revision': p['revision'], 'approved_ids': ids, 'coverage_acknowledged': True})


def test_unconfirmed_link_approved_by_reviewer_joins_the_concept(client):
    p = create(client)
    cid = next(c['id'] for c in p['concepts'] if c['name'] == 'Arm A')
    p = plan(client, p, cid)
    items = p['plans'][-1]['items']
    assert items and all(i['proposal'] == 'unresolved' for i in items)
    chosen = next(i for i in items if approvable(i))
    r = apply(client, p, [chosen['id']])
    assert r.status_code == 200, r.text
    revised = r.json()
    change = revised['exports'][-1]['verification']['approved_changes']
    assert len(change) == 1 and change[0]['reviewer_override']
    assert change[0]['reason'].startswith('Reviewer approved an unresolved occurrence: ')
    mention = next(m for m in revised['mentions'] if m['id'] == chosen['id'])
    assert mention['text'] == 'Investigational Arm A' and mention['status'] == 'confirmed'
    assert mention['concept_id'] == cid and mention['manual'] and mention['review_origin'] == 'reviewer'
    assert revised['exports'][-1]['verification']['verified']


def test_reviewer_may_approve_a_replaced_number_but_updates_never_carry_one(client):
    p = create(client)
    p, cid = confirm(client, p, 'Visit 1')
    p = plan(client, p, cid, {'Visit 1': 'Visit 2'})
    row = next(i for i in p['plans'][-1]['items'] if i['proposal'] == 'unresolved' and approvable(i))
    assert 'Numeric' in row['reason']
    r = apply(client, p, [row['id']])
    assert r.status_code == 200, r.text
    log = r.json()['exports'][-1]['verification']['approved_changes']
    assert [(c['old'], c['new'], c['reviewer_override']) for c in log] == [('Visit 1', 'Visit 2', True)]


def test_proposed_update_that_replaces_a_number_is_refused_at_apply(client):
    p = create(client)
    p, cid = confirm(client, p, 'Visit 1')
    p = plan(client, p, cid, {'Visit 1': 'Visit 2'})
    stored = main.store.load(p['id'])
    row = next(i for i in stored['plans'][-1]['items'] if i['proposal'] == 'unresolved' and approvable(i))
    row['proposal'] = 'update'  # A forged or corrupted plan must still not change a design value silently.
    stored['plans'][-1]['base_revision'] = stored['revision'] + 1  # Saving the forgery bumps the revision.
    main.store.save(stored, 'test: forge an update that replaces a number')
    p = client.get(f"/api/projects/{p['id']}").json()
    before = p['documents']
    r = apply(client, p, [row['id']])
    assert r.status_code == 400 and 'numerical' in r.text
    assert client.get(f"/api/projects/{p['id']}").json()['documents'] == before


def block_project(editable):
    block = {'id': 'b1', 'text': 'Cmax was measured.', 'editable': editable}
    item = {'id': 'm1', 'block_id': 'b1', 'start': 0, 'end': 4, 'text': 'Cmax', 'new': 'Rmax', 'page': 1,
            'role': 'Protocol', 'region': 'body', 'proposal': 'unresolved', 'reason': 'Model flagged it.',
            'editable': editable}
    return {'revision': 1, 'documents': [{'blocks': [block]}]}, {'applied': False, 'base_revision': 1, 'items': [item]}


def test_unresolved_row_in_a_non_editable_source_stays_locked():
    project, plan_ = block_project(False)
    assert not approvable(plan_['items'][0])
    with pytest.raises(ValueError, match='preserved occurrences stay unchanged'):
        patch_blocks(project, plan_, ['m1'])
    assert project['documents'][0]['blocks'][0]['text'] == 'Cmax was measured.'


@pytest.mark.parametrize('proposal,new,ok', [('unresolved', 'Rmax', True), ('update', 'Rmax', True),
                                             ('preserve', 'Rmax', False), ('unresolved', 'Cmax', False)])
def test_approvable_rows(proposal, new, ok):
    project, plan_ = block_project(True)
    plan_['items'][0].update(proposal=proposal, new=new)
    assert approvable(plan_['items'][0]) is ok
    if ok:
        assert patch_blocks(project, plan_, ['m1'])[0]['reviewer_override'] is (proposal == 'unresolved')
        assert project['documents'][0]['blocks'][0]['text'] == 'Rmax was measured.'
