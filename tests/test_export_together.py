"""Apply renames without exporting, then export every applied change together; rules mode, no network."""
from tests.test_workflow import client, confirm, create, plan  # noqa: F401  (client is a fixture)


def apply(client, p, ids, **extra):
    return client.post(f"/api/projects/{p['id']}/plans/{p['plans'][-1]['id']}/apply",
                       json={'revision': p['revision'], 'approved_ids': ids, **extra})


def updates(p):
    return [i['id'] for i in p['plans'][-1]['items'] if i['proposal'] == 'update']


def test_two_renames_applied_separately_are_exported_together(client):
    p = create(client)
    p, arm = confirm(client, p)
    p = plan(client, p, arm)
    before = p
    r = apply(client, p, updates(p), export=False)  # no coverage acknowledgement needed to apply
    assert r.status_code == 200, r.text
    p = r.json()
    assert p['exports'] == [] and len(p['change_log']) == len(updates(before))
    p, fas = confirm(client, p, 'Full analysis set', ['FAS'])
    p = plan(client, p, fas, {'Full analysis set': 'Main analysis set'})
    p = apply(client, p, updates(p), export=False).json()
    assert len({c['plan_id'] for c in p['change_log']}) == 2 and p['exports'] == []
    refused = client.post(f"/api/projects/{p['id']}/exports", json={'revision': p['revision']})
    assert refused.status_code == 400 and 'Acknowledge' in refused.text
    r = client.post(f"/api/projects/{p['id']}/exports", json={'revision': p['revision'], 'coverage_acknowledged': True})
    assert r.status_code == 200, r.text
    export = r.json()['exports'][-1]
    assert export['plans'] == 2 and export['verification']['verified']
    assert len(export['verification']['approved_changes']) == len(p['change_log'])
    changed = {c['block_id'] for c in p['change_log']}
    assert set(export['before_blocks']) == changed and all('Arm A' in t or 'Full analysis set' in t
                                                          for t in export['before_blocks'].values())


def test_export_needs_an_applied_change(client):
    p = create(client)
    r = client.post(f"/api/projects/{p['id']}/exports", json={'revision': p['revision'], 'coverage_acknowledged': True})
    assert r.status_code == 400 and 'Apply at least one' in r.text
