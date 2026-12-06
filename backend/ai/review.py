from .client import ModelError
from .schemas import Decisions, Interpretation, SemanticAudit
from .workflow import batches
from ..revisions import preview, registered, requested_spelling


def review_plan(project, concept_id, mappings, client):
    plan = preview(project, concept_id, mappings)
    if not plan['items']:
        raise ModelError('No indexed occurrences are available for AI review. Check the register before generating a plan.')
    concept = next(c for c in project['concepts'] if c['id'] == concept_id)
    for batch in batches(plan['items']):
        result = client.complete('rename_review', {'concept': concept, 'mappings': mappings, 'mentions': batch}, Decisions)
        rows = {d['mention_id']: d for d in result['decisions']}
        if len(rows) != len(result['decisions']) or set(rows) != {m['id'] for m in batch}:
            raise ModelError('Rename review must return exactly one decision for every occurrence.')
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

    Mappings whose old form is not registered for the concept are dropped and listed, not used; with none left,
    or no matching concept, the interpretation fails with InterpretationFailed.
    """
    result = client.complete('interpretation', {'request': text, 'concepts': request_index(project['concepts'])},
                             Interpretation)
    if result['semantic_risk']:
        client.accept()
        return {**result, 'status': 'flagged', 'dropped_mappings': []}
    concept = next((c for c in project['concepts'] if c['id'] == result['concept_id']), None)
    if not concept or not result['mappings']:
        raise InterpretationFailed('The request did not identify one existing concept and its replacement forms. '
                                   f"Model reason: {result['reason']}")
    forms = [concept['name'], *concept['aliases']]
    kept = [m for m in result['mappings'] if registered(m['old'], forms)]
    dropped = [m for m in result['mappings'] if not registered(m['old'], forms)]
    if not kept:
        raise InterpretationFailed('Every proposed old form is unregistered for the concept: '
                                   + ', '.join(m['old'] for m in dropped))
    client.accept()
    return {**result, 'mappings': requested_spelling(kept, forms, text), 'dropped_mappings': dropped,
            'status': 'proposed'}


def audit_export(project, export_id, client):
    export = next((e for e in project['exports'] if e['id'] == export_id), None)
    if not export:
        raise ModelError('Unknown export.')
    blocks = {b['id']: b for d in project['documents'] for b in d['blocks']}
    changed = {i['block_id'] for i in export['verification']['approved_changes']}
    # Use the snapshot that contains this export to avoid reviewing later text as an older export.
    if 'after_blocks' not in export or any(blocks[i]['text'] != export['after_blocks'].get(i) for i in changed):
        raise ModelError('This export is older than current text; restore its snapshot before semantic review.')
    findings, notes = [], []
    for group in batches(sorted(changed), 10):
        payload = {'changes': [{'block_id': bid, 'before': export['before_blocks'][bid], 'after': blocks[bid]['text'],
                                'approved': [i for i in export['verification']['approved_changes'] if i['block_id'] == bid]} for bid in group]}
        result = client.complete('semantic_audit', payload, SemanticAudit)
        for finding in result['findings']:
            if finding['block_id'] not in group or finding['evidence'] not in blocks[finding['block_id']]['text']:
                raise ModelError('Semantic audit returned ungrounded evidence.')
        findings.extend(result['findings'])
        notes.append(result['note'])
        client.accept()
    return {'export_id': export_id, 'findings': findings, 'notes': notes,
            'configuration': client.settings.provenance(),
            'notice': 'Advisory model review, not independent proof of semantic correctness.', 'model_calls': client.records}
