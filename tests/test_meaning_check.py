"""AI meaning check of an export: one unusable quotation never discards the other findings; scripted model, no network."""
import json

import httpx
import pytest

from backend.ai import routes
from backend.ai.review import quoted_span
from tests.test_ai_offline import ScriptedGroq, app, fake_client, import_pair  # noqa: F401  (pytest fixture)


class AuditScript(ScriptedGroq):
    """Answers the meaning check with the given quotations, all on the first changed paragraph."""
    def __init__(self, quotes):
        super().__init__()
        self.quotes, self.asked = quotes, 0

    def __call__(self, request):
        payload = json.loads(json.loads(request.content)['messages'][1]['content'])
        if 'changes' not in payload:
            return super().__call__(request)
        self.asked += 1
        change = payload['changes'][0]
        found = [{'block_id': 'unknown' if q is None else change['block_id'], 'concern': 'Fixture concern.',
                  'evidence': change['after'] if q in (None, 'exact') else q} for q in self.quotes]
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(
            {'findings': found, 'note': 'Fixture.'})}}], 'usage': {'total_tokens': 1}})


@pytest.fixture
def exported(app):  # noqa: F811
    p = import_pair(app)
    p = app.post(f"/api/projects/{p['id']}/ai/generate", json={'revision': p['revision']}).json()
    p = app.post(f"/api/projects/{p['id']}/plans", json={'revision': p['revision'], 'concept_id': p['concepts'][0]['id'],
                 'mappings': {'Arm A': 'Investigational Arm A'}, 'mode': 'rules'}).json()
    plan = p['plans'][-1]
    return app, app.post(f"/api/projects/{p['id']}/plans/{plan['id']}/apply", json={'revision': p['revision'],
        'approved_ids': [i['id'] for i in plan['items'] if i['proposal'] == 'update'], 'coverage_acknowledged': True}).json()


def check(app, p):  # noqa: F811
    r = app.post(f"/api/projects/{p['id']}/ai/audit", json={'revision': p['revision'], 'export_id': p['exports'][-1]['id']})
    assert r.status_code == 200, r.text
    return r.json()


def test_an_unusable_finding_is_left_out_and_the_others_stand(exported, monkeypatch, tmp_path):
    app, p = exported  # noqa: F811
    script = AuditScript(['exact', 'words that are not there', None])
    monkeypatch.setattr(routes, 'new_client', lambda pid=None: fake_client(script, cache_dir=tmp_path / 'cache'))
    p = check(app, p)
    audit, asked = p['semantic_audits'][-1], script.asked
    assert audit['findings'] and audit['left_out'] == 2 * len(audit['findings'])
    assert audit['export_id'] == p['exports'][-1]['id'] and audit['paragraphs'] == len(p['exports'][-1]['after_blocks'])
    script.quotes = ['exact']
    p = check(app, p)  # the unusable answer was not cached: the model is asked again
    assert script.asked == 2 * asked and p['semantic_audits'][-1]['left_out'] == 0
    check(app, p)
    assert script.asked == 2 * asked  # a usable answer is


@pytest.mark.parametrize('quote,found', [
    ('Stage 1 and Part B', 'Stage 1 and Part B'), ('“Stage 1 and Part B”', 'Stage 1 and Part B'),
    ('Part B follow', 'Part B\nfollow'), ('part b', None), ('Stage 1 or Part B', None), ('“”', None), ('Stage 1 ... Part B', None)])
def test_only_spacing_and_outer_quotation_marks_may_differ(quote, found):
    assert quoted_span(quote, 'Stage 1 and Part B\nfollow.') == found
