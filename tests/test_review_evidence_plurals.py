"""Ungrounded review decisions, saved preview failures and registered plural forms; scripted model, no network."""
import json

import httpx

from backend import main
from backend.revisions import preview
from tests.test_ai_offline import ScriptedGroq, app, fake_client, import_pair  # noqa: F401  (pytest fixture)


class ReviewScript(ScriptedGroq):
    """Rename review answers: the first decision quotes invented evidence, or no decisions at all."""
    def __init__(self, empty=False):
        super().__init__()
        self.empty = empty

    def __call__(self, request):
        payload = json.loads(json.loads(request.content)['messages'][1]['content'])
        if not ('mappings' in payload and 'mentions' in payload):
            return super().__call__(request)
        decisions = [] if self.empty else [{'mention_id': m['id'], 'decision': 'update', 'reason': 'Fixture advice.',
                                             'evidence': 'invented quote' if i == 0 else m['text'], 'semantic_risk': False}
                                            for i, m in enumerate(payload['mentions'])]
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps({'decisions': decisions})}}],
                                         'usage': {'prompt_tokens': 10, 'completion_tokens': 5, 'total_tokens': 15}})


def generated(app, monkeypatch, script):  # noqa: F811
    p = import_pair(app)
    p = app.post(f'/api/projects/{p["id"]}/ai/generate', json={'revision': p['revision']}).json()
    monkeypatch.setattr(main, 'new_client', lambda pid=None: fake_client(script))
    return p


def test_an_ungrounded_decision_leaves_only_its_occurrence_unresolved(app, monkeypatch):  # noqa: F811
    p = generated(app, monkeypatch, ReviewScript())
    response = app.post(f'/api/projects/{p["id"]}/plans', json={'revision': p['revision'],
                        'concept_id': p['concepts'][0]['id'], 'mappings': {'Arm A': 'Investigational Arm A'}})
    assert response.status_code == 200, response.text
    items = response.json()['plans'][-1]['items']
    first, rest = items[0], items[1:]
    assert first['proposal'] == 'unresolved' and first['evidence_missing'] and 'not in this occurrence' in first['reason']
    assert rest and {i['proposal'] for i in rest} == {'update'}


def test_a_failed_ai_preview_is_saved_with_its_reason(app, monkeypatch):  # noqa: F811
    p = generated(app, monkeypatch, ReviewScript(empty=True))
    response = app.post(f'/api/projects/{p["id"]}/plans', json={'revision': p['revision'],
                        'concept_id': p['concepts'][0]['id'], 'mappings': {'Arm A': 'Investigational Arm A'}})
    assert response.status_code == 400
    run = app.get(f'/api/projects/{p["id"]}').json()['ai_runs'][-1]
    assert run['stage'] == 'rename_review' and run['status'] == 'failed' and 'exactly one decision' in run['error']
    assert run['mappings'] == {'Arm A': 'Investigational Arm A'} and run['calls']


def plural_project(text, spans, aliases):
    return {'revision': 1, 'concepts': [{'id': 'c', 'name': aliases[0], 'aliases': aliases[1:]}],
            'documents': [{'blocks': [{'id': 'b', 'text': text}]}],
            'mentions': [{'id': f'm{i}', 'block_id': 'b', 'concept_id': 'c', 'candidates': ['c'], 'status': 'confirmed',
                          'start': text.index(t), 'end': text.index(t) + len(t), 'text': t, 'context': text, 'page': 1,
                          'role': 'protocol', 'region': 'body'} for i, t in enumerate(spans)]}


def test_a_registered_plural_form_follows_its_singular_mapping():
    text = 'One CV death occurred; CV deaths are adjudicated. Other therapies and statuses apply.'
    project = plural_project(text, ['CV death', 'CV deaths'], ['CV death', 'CV deaths'])
    items = preview(project, 'c', {'CV death': 'cardiovascular death'})['items']
    assert [(i['text'], i['new'], i['plural'], i['mapped']) for i in items] == [
        ('CV death', 'cardiovascular death', False, 'cardiovascular death'),
        ('CV deaths', 'cardiovascular deaths', True, 'cardiovascular death')]
    # an explicit plural mapping still wins
    items = preview(project, 'c', {'CV death': 'cardiovascular death', 'CV deaths': 'CV mortality'})['items']
    assert items[1]['new'] == 'CV mortality'
    project = plural_project(text, ['therapies', 'statuses'], ['therapy', 'therapies', 'statuses'])
    items = preview(project, 'c', {'therapy': 'treatment'})['items']
    assert [i['new'] for i in items] == ['treatments', 'statuses']
