"""An answer in an unusable format is asked for once more; other failures are not. Scripted model, no network."""
import json

import httpx
import pytest

from backend import main
from backend.ai import routes
from backend.ai.client import ModelError
from backend.ai.config import Settings
from backend.ai.review import interpret_request
from tests.test_ai_offline import GroqClient, ScriptedGroq, app, import_pair  # noqa: F401  (pytest fixture)

WRONG_FORMAT, INCOMPLETE = '{"wrong": 1}', '{"decisions": []}'


class Bad(ScriptedGroq):
    """Gives the listed answers first (text, or an HTTP status), then the normal ones."""
    def __init__(self, key, *answers):
        super().__init__()
        self.key, self.answers, self.asked = key, list(answers), 0

    def __call__(self, request):
        payload = json.loads(json.loads(request.content)['messages'][1]['content'])
        if self.key not in payload:
            return super().__call__(request)
        self.asked += 1
        if not self.answers:
            return super().__call__(request)
        answer = self.answers.pop(0)
        if isinstance(answer, int):
            return httpx.Response(answer, json={'error': {}})
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': answer}}],
                                         'usage': {'total_tokens': 1}})


def client(script, retries=2):
    return GroqClient(Settings(api_key='offline-fixture-key', pdf_mode='text', retries=retries),
                      transport=httpx.MockTransport(script))


@pytest.fixture
def previewed(app, monkeypatch):  # noqa: F811
    p = import_pair(app)
    p = app.post(f'/api/projects/{p["id"]}/ai/generate', json={'revision': p['revision']}).json()

    def run(script, **settings):
        monkeypatch.setattr(main, 'new_client', lambda pid=None: client(script, **settings))
        response = app.post(f'/api/projects/{p["id"]}/plans', json={'revision': p['revision'],
                            'concept_id': p['concepts'][0]['id'], 'mappings': {'Arm A': 'Investigational Arm A'}})
        return response, app.get(f'/api/projects/{p["id"]}').json()
    return run


@pytest.mark.parametrize('answer', [WRONG_FORMAT, 'not JSON', INCOMPLETE])
def test_one_unusable_answer_does_not_fail_the_preview(previewed, answer):
    script = Bad('mappings', answer)
    response, project = previewed(script)
    assert response.status_code == 200, response.text
    plan = project['plans'][-1]
    assert script.asked == 2 and {i['model_decision'] for i in plan['items']} == {'update'}
    assert len(plan['model_calls']) == 2  # both HTTP attempts stay on record


@pytest.mark.parametrize('answers, settings, asked', [
    ([WRONG_FORMAT] * 3, {}, 2), ([INCOMPLETE] * 3, {}, 2), ([WRONG_FORMAT], {'retries': 0}, 1), ([400], {}, 1), ([401], {}, 1)])
def test_a_preview_still_fails_when_asking_again_does_not_apply_or_help(previewed, answers, settings, asked):
    script = Bad('mappings', *answers)
    response, project = previewed(script, **settings)
    assert response.status_code == 400 and script.asked == asked and not project['plans']
    assert project['ai_runs'][-1]['status'] == 'failed' and len(project['ai_runs'][-1]['calls']) == asked


def test_interpretation_and_meaning_check_ask_again_once(app, monkeypatch):  # noqa: F811
    p = import_pair(app)
    p = app.post(f'/api/projects/{p["id"]}/ai/generate', json={'revision': p['revision']}).json()
    script = Bad('request', *[WRONG_FORMAT] * 3)
    with pytest.raises(ModelError, match='schema validation'):
        interpret_request(p, 'Rename Arm A to Investigational Arm A.', client(script))
    assert script.asked == 2
    p = app.post(f"/api/projects/{p['id']}/plans", json={'revision': p['revision'], 'concept_id': p['concepts'][0]['id'],
                 'mappings': {'Arm A': 'Investigational Arm A'}, 'mode': 'rules'}).json()
    plan = p['plans'][-1]
    p = app.post(f"/api/projects/{p['id']}/plans/{plan['id']}/apply", json={'revision': p['revision'], 'coverage_acknowledged': True,
                 'approved_ids': [i['id'] for i in plan['items'] if i['proposal'] == 'update']}).json()
    script = Bad('changes', WRONG_FORMAT, '{"findings": [], "note": "Fixture."}')
    monkeypatch.setattr(routes, 'new_client', lambda pid=None: client(script))
    r = app.post(f"/api/projects/{p['id']}/ai/audit", json={'revision': p['revision'], 'export_id': p['exports'][-1]['id']})
    assert r.status_code == 200, r.text
    assert script.asked == 2
