"""Naming-request outcomes and the numeric guard; scripted model answers, no network or measured quality."""
import pytest

from backend.ai import routes
from backend.ai.review import InterpretationFailed, interpret_request
from backend.revisions import changed_numbers
from tests.test_ai_offline import app, import_pair  # noqa: F401  (pytest fixture)
from tests.test_interpretation_payload import Recorder

CONCEPTS = [{'id': 'dlt', 'name': 'Dose-Limiting Toxicity', 'category': 'label', 'aliases': ['DLT']}]


def interpret(answer):
    return interpret_request({'concepts': CONCEPTS}, 'request', Recorder(answer))


def test_a_flagged_design_change_without_mappings_is_an_outcome_not_an_error():
    result = interpret({'concept_id': '', 'mappings': [], 'reason': 'Changes the observation window.', 'semantic_risk': True})
    assert result['status'] == 'flagged' and result['mappings'] == []


def test_a_plural_of_a_registered_form_is_kept():
    result = interpret({'concept_id': 'dlt', 'reason': 'Rename.', 'semantic_risk': False, 'mappings': [{'old': 'DLTs', 'new': 'DLE'}]})
    assert result['status'] == 'proposed' and result['mappings'] == [{'old': 'DLTs', 'new': 'DLE'}]


def test_unregistered_old_forms_are_left_out_and_listed():
    result = interpret({'concept_id': 'dlt', 'reason': 'Rename.', 'semantic_risk': False,
                        'mappings': [{'old': 'DLT', 'new': 'DLE'}, {'old': 'Dose-Limiting Event', 'new': 'Dose-Limiting Toxicity Event'}]})
    assert result['status'] == 'proposed' and result['mappings'] == [{'old': 'DLT', 'new': 'DLE'}]
    assert result['dropped_mappings'] == [{'old': 'Dose-Limiting Event', 'new': 'Dose-Limiting Toxicity Event'}]
    with pytest.raises(InterpretationFailed, match='Dose-Limiting Event'):
        interpret({'concept_id': 'dlt', 'reason': 'Rename.', 'semantic_risk': False, 'mappings': [{'old': 'Dose-Limiting Event', 'new': 'Dose-Limiting Toxicity Event'}]})
    with pytest.raises(InterpretationFailed, match='No such committee'):
        interpret({'concept_id': '', 'mappings': [], 'reason': 'No such committee is registered.', 'semantic_risk': False})


def test_a_failed_interpretation_is_saved_with_its_reason(app, monkeypatch):  # noqa: F811
    p = import_pair(app)
    p = app.post(f'/api/projects/{p["id"]}/ai/generate', json={'revision': p['revision']}).json()

    def fail(project, text, client):
        raise InterpretationFailed('Every proposed old form is unregistered for the concept: Arms A')
    monkeypatch.setattr(routes, 'interpret_request', fail)
    response = app.post(f'/api/projects/{p["id"]}/ai/interpret', json={'revision': p['revision'], 'text': 'Rename Arms A.'})
    assert response.status_code == 400 and 'Arms A' in response.json()['detail']
    saved = app.get(f'/api/projects/{p["id"]}').json()
    assert saved['last_interpretation']['status'] == 'failed' and 'Arms A' in saved['last_interpretation']['reason']
    assert saved['ai_runs'][-1]['status'] == 'failed' and saved['ai_runs'][-1]['request'] == 'Rename Arms A.'


@pytest.mark.parametrize('old,new,blocked', [
    ('Visit 2', 'Randomization Visit', False), ('Neo-RCC', 'PNV-101', False), ('Stage 1', 'Part A', False),
    ('Visit 1', 'Visit 2', True), ('5 mg', '2.5 mg', True), ('Visit 3', 'Week 3 visit', False),
    # removing the label number while the other numbers stay is still a relabel
    ('Visit 1, enrolment (day -14 ±7)', 'Enrollment Visit, enrolment (day -14 ±7)', False),
    ('visit 2 (day 0)', 'Randomization Visit (day 0)', False),
    ('Visit 1 (day 0)', 'Visit 2 (day 0)', True), ('Visit 2 (day 0)', 'Randomization Visit (day 1)', True)])
def test_only_a_number_replaced_by_a_different_one_is_blocked(old, new, blocked):
    assert changed_numbers(old, new) is blocked
