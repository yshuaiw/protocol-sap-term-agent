"""The study's own title follows a rename; other titles and proper names do not. Prompt contract, no network."""
from backend.ai.prompts import TASKS


def test_review_prompt_separates_the_own_title_from_other_proper_names():
    task = TASKS['rename_review']
    assert 'titles of other studies, cited publications or other documents' in task
    assert 'trial names and codes, trade or registered names' in task
    assert "The title of the study these documents describe" in task and 'update the term there as in the text' in task
    assert 'study, document or publication titles' not in task  # the 2.0 rule before 2026-12-21


def test_review_prompt_asks_for_no_risk_flag_on_preserved_occurrences():
    assert 'A preserve decision replaces nothing, so its semantic_risk is always false.' in TASKS['rename_review']


def test_review_prompt_judges_companion_documents_from_the_text():
    task = TASKS['rename_review']
    assert 'A companion document written for this study (a charter, manual, plan or form)' in task
    assert 'Judge whose document it is from the supplied text only.' in task
    assert 'When the text does not show whose document it is, decide unresolved.' in task
