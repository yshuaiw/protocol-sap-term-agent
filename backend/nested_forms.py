"""Renamed forms nested inside a longer mention of another concept.

"Reaching ESRD" or "composite endpoint of CV death, MI or stroke" names another concept, but the renamed words
inside it still name the renamed one, so a rename of ESRD or CV death lists them in its preview too. Matching
follows exact completion (completion.pattern): whole words, case-sensitive for abbreviation-like forms, and
hyphenated compounds ("non-CV death") are skipped. The container keeps its own concept and link; approval changes
only the nested words, and the containing mention's text and offsets follow (registry.reindex_after_edits).
"""
from .ai.completion import pattern
from .registry import uid


def nested_occurrences(project, concept_id, normalized):
    """Pseudo-mentions for mapped old forms strictly inside a mention linked to another concept.

    normalized: {casefolded old form: (old form, new form)} as in revisions.preview. Spans already covered by a
    mention of the renamed concept (or one listing it as a candidate) are not repeated.
    """
    own = [m for m in project['mentions'] if m['concept_id'] == concept_id or concept_id in (m.get('candidates') or [])]
    taken = {(m['block_id'], m['start'], m['end']) for m in own}
    covered = lambda block, start, end: any(m['block_id'] == block and m['start'] < end and start < m['end'] for m in own)
    patterns = [pattern(old) for old, _ in normalized.values()]
    found = []
    for container in project['mentions']:
        if container in own or not container.get('concept_id'):
            continue
        for regex in patterns:
            for match in regex.finditer(container['text']):
                start, end = container['start'] + match.start(), container['start'] + match.end()
                key = (container['block_id'], start, end)
                if match.group() == container['text'] or key in taken or covered(*key):
                    continue
                taken.add(key)
                found.append({'id': uid(), 'doc_id': container['doc_id'], 'role': container['role'],
                              'page': container['page'], 'region': container['region'],
                              'block_id': container['block_id'], 'start': start, 'end': end, 'text': match.group(),
                              'context': container['context'], 'candidates': [], 'concept_id': None,
                              'status': container['status'], 'manual': False,
                              'evidence_kind': container.get('evidence_kind'), 'nested_in': container['id'],
                              'container_text': container['text'], 'container_concept': container['concept_id']})
    return found
