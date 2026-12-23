import re

from .client import ModelError, UnusableAnswer
from .concurrency import ask_again_once
from .schemas import Decisions, Interpretation, SemanticAudit
from .workflow import batches
from ..mapping_forms import corrected
from ..revisions import preview, registered, requested_spelling
from .request_forms import register_request_forms


def review_decisions(client, payload, batch):
    result = client.complete('rename_review', payload, Decisions)
    rows = {d['mention_id']: d for d in result['decisions']}
    if len(rows) != len(result['decisions']) or set(rows) != {m['id'] for m in batch}:
        raise UnusableAnswer('Rename review must return exactly one decision for every occurrence.')
    return rows


def review_plan(project, concept_id, mappings, client, request='', scope='both'):
    """AI rename preview. request: the reviewer's naming request, so the model can apply the scope it states."""
    plan = preview(project, concept_id, mappings, scope)
    if not plan['items']:
        raise ModelError('No indexed occurrences are available for AI review. Check the register before generating a plan.')
    concept = next(c for c in project['concepts'] if c['id'] == concept_id)
    for batch in batches(plan['items']):
        payload = {'concept': concept, 'mappings': mappings, 'mentions': batch}
        if request.strip():
            payload['request'] = request.strip()
        rows = ask_again_once(client, lambda: review_decisions(client, payload, batch))
        for item in batch:
            decision = rows[item['id']]
            item.update(model_decision=decision['decision'], model_reason=decision['reason'],
                        model_evidence=decision['evidence'], semantic_risk=decision['semantic_risk'])
            # Model advice may only narrow the deterministic/human permissions, never expand them.
            if decision['evidence'] not in item['context']:
                # One ungrounded decision leaves only its occurrence for the reviewer; the rest of the plan stands.
                item.update(evidence_missing=True, proposal='unresolved',
                            reason='Model review quoted evidence that is not in this occurrence; review separately.')
            elif decision['semantic_risk']:
                item.update(proposal='unresolved', reason='Model flagged a possible meaning/design change: ' + decision['reason'])
            elif item['proposal'] == 'update':
                item.update(proposal=decision['decision'], reason=decision['reason'])
            if item.get('evidence_kind') == 'visual_transcription' and not item.get('manual'):
                item.update(proposal='unresolved', reason='Verify this visual transcription individually against its source before approval.')
        client.accept()
    plan['request'] = request.strip()
    plan['engine'] = client.settings.provider + '-ai-v1'
    plan['configuration'] = client.settings.provenance()
    plan['model_calls'] = list(client.records)
    return plan


def request_index(concepts):
    """What interpretation needs to choose a concept and its registered forms; provenance fields stay local.

    The full records (evidence, definition source, notes) exceeded the payload limit for a 241-concept register.
    """
    return [{'id': c['id'], 'name': c['name'], 'category': c['category'], 'aliases': c['aliases'],
             'definition': c.get('definition', '')} for c in concepts]


class InterpretationFailed(ModelError):
    """The model answered, but not with a usable naming proposal; the route records it before reporting it."""


def interpret_request(project, text, client):
    """Outcome 'flagged' (a design or meaning change: no mappings to use) or 'proposed' (naming mappings).

    An old form the request names that no concept registers is registered first when the documents contain it
    (request_forms; this mutates the project's register, listed in `registered_forms`). Other unregistered old
    forms are dropped and listed, not used; with none left, or no matching concept, the interpretation fails
    with InterpretationFailed.
    """
    question = {'request': text, 'concepts': request_index(project['concepts'])}
    result = ask_again_once(client, lambda: client.complete('interpretation', question, Interpretation))
    if result['semantic_risk']:
        client.accept()
        return {**result, 'status': 'flagged', 'dropped_mappings': [], 'registered_forms': []}
    if not result['mappings']:
        raise InterpretationFailed('The request did not identify one existing concept and its replacement forms. '
                                   f"Model reason: {result['reason']}")
    concept = next((c for c in project['concepts'] if c['id'] == result['concept_id']), None)
    forms = [concept['name'], *concept['aliases']] if concept else []
    unregistered = [m for m in result['mappings'] if not registered(m['old'], forms)]
    registrations = []
    if unregistered:
        concept_id, registrations = register_request_forms(project, {**result, 'mappings': unregistered}, text)
        concept = next((c for c in project['concepts'] if c['id'] == concept_id), None)
    if not concept:
        raise InterpretationFailed('The request did not identify one existing concept, and none of the old forms it '
                                   f"names occurs in the documents. Model reason: {result['reason']}")
    forms = [concept['name'], *concept['aliases']]
    seen = set()  # one mapping per spelling: case variants ("Visit 1", "visit 1") share the first one
    unique = [m for m in result['mappings'] if not (m['old'].casefold() in seen or seen.add(m['old'].casefold()))]
    kept = [m for m in unique if registered(m['old'], forms)]
    dropped = [m for m in unique if not registered(m['old'], forms)]
    if not kept:
        raise InterpretationFailed('Every proposed old form is unregistered for the concept: '
                                   + ', '.join(m['old'] for m in dropped))
    client.accept()
    return {**result, 'concept_id': concept['id'], 'mappings': corrected(requested_spelling(kept, forms, text), text),
            'dropped_mappings': dropped, 'registered_forms': registrations, 'status': 'proposed'}


def quoted_span(evidence, text):
    """The model's quotation as the text writes it, or None. Quotation marks around it and spacing may differ."""
    if evidence in text:
        return evidence
    words = evidence.strip().strip('"\'“”‘’').split()
    found = re.search(r'\s+'.join(map(re.escape, words)), text) if words else None
    return found[0] if found else None


def audit_export(project, export_id, client):
    export = next((e for e in project['exports'] if e['id'] == export_id), None)
    if not export:
        raise ModelError('Unknown export.')
    blocks = {b['id']: b for d in project['documents'] for b in d['blocks']}
    changed = {i['block_id'] for i in export['verification']['approved_changes']}
    # Use the snapshot that contains this export to avoid reviewing later text as an older export.
    if 'after_blocks' not in export or any(blocks[i]['text'] != export['after_blocks'].get(i) for i in changed):
        raise ModelError('This export is older than current text; restore its snapshot before semantic review.')
    findings, notes, left_out = [], [], 0
    for group in batches(sorted(changed), 10):
        payload = {'changes': [{'block_id': bid, 'before': export['before_blocks'][bid], 'after': blocks[bid]['text'],
                                'approved': [i for i in export['verification']['approved_changes'] if i['block_id'] == bid]} for bid in group]}
        result = ask_again_once(client, lambda: client.complete('semantic_audit', payload, SemanticAudit))
        missed = left_out
        for finding in result['findings']:
            quote = quoted_span(finding['evidence'], blocks[finding['block_id']]['text']) if finding['block_id'] in group else None
            if quote:
                findings.append({**finding, 'evidence': quote})
            else:
                left_out += 1  # its quotation is not in the paragraph; the other findings stand
        notes.append(result['note'])
        if left_out == missed:  # an answer with an unusable quotation is not cached, so a new check asks again
            client.accept()
    return {'export_id': export_id, 'findings': findings, 'notes': notes, 'paragraphs': len(changed), 'left_out': left_out,
            'configuration': client.settings.provenance(),
            'notice': 'Advisory model review, not independent proof of semantic correctness.', 'model_calls': client.records}
