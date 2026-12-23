"""Phrase rewrites around a renamed form.

Two program rules, each proposing a preview row that the AI review judges like any other:
- Coordinated phrases. A two-part form "modifier head" can be split by a coordination that shares one part:
  "CV or renal death", "CV/renal death" (shared head, the modifier is renamed: CV death -> cardiovascular death gives
  "cardiovascular or renal death"; "CV or non-CV death" writes the head out), "primary and secondary variables" (shared modifier, the head is renamed: primary
  variable -> primary endpoint gives "primary endpoint and secondary variables"). The window is the modifier through
  the head, with exactly one word after the coordinator ("primary and secondary efficacy variables" elides
  "primary efficacy variables", another form, so it is not matched). Only the modifier span is edited; a match whose edit would
  cut another mention is skipped.
- A repeated head after an abbreviation. When an abbreviation is replaced by one whose own expansion (another
  mapping of the request) ends with the next word, that word is dropped: "an SCV visit" -> "an EOSV" (End of Study
  Visit).
"""
import re

from .ai.completion import case_sensitive
from .registry import uid

COORD = r'\s*(?:,|/|\bor\b|\band\b)\s*'


def _split(form):
    words = form.split()
    return (' '.join(words[:-1]), words[-1]) if len(words) > 1 else (None, None)


def _rewrite(match, old, new, mode, case):
    """(replacement of the modifier span, whole rewritten phrase). Only the modifier span is edited, so other
    mentions inside the phrase ("renal death") keep their offsets and links."""
    m, rest, h = match['m'], match['rest'], match['h']
    singular = h[:-1] if h[-1:] in 'sS' and not old.split()[-1][-1:] in 'sS' else h
    renamed = case(f'{m} {singular}', old, new).split()  # the whole form in this occurrence's case
    if match.group().isupper():  # an all-capitals heading (the case rules treat capitals words as codes)
        renamed = [w.upper() for w in renamed]
    if mode == 'head':
        span = f'{m} {renamed[-1]}'
    elif re.search(r'(?<![^\W_])' + re.escape(m) + r'(?![^\W_])', rest, re.I):
        span = ' '.join(renamed)  # "CV or non-CV death": the head is written out, "cardiovascular death or non-CV death"
    else:
        span = ' '.join(renamed[:-1])
    return span, span + rest + h


def coordinated_phrases(project, concept_id, normalized, taken, case):
    """Pseudo-mentions (the modifier span) for coordinated phrases; taken: (block_id, start, end) preview spans."""
    rows = []
    blocks = [(d, b) for d in project['documents'] for b in d['blocks']]
    for old, new in normalized.values():
        (mo, ho), (mn, hn) = _split(old), _split(new)
        if not mo or not mn:
            continue
        mode = 'modifier' if ho.casefold() == hn.casefold() else 'head' if mo.casefold() == mn.casefold() else None
        if not mode:
            continue
        regex = re.compile(r'(?<![\w-])(?P<m>' + re.escape(mo) + r')(?P<rest>' + COORD + r'[\w-]+\s+)'
                           r'(?P<h>(?i:' + re.escape(ho) + r')s?)(?![\w-])', 0 if case_sensitive(mo) else re.I)
        for doc, block in blocks:
            for match in regex.finditer(block['text']):
                start, end = match.span('m')
                if any(b == block['id'] and s < match.end() and match.start() < e for b, s, e in taken):
                    continue
                around = [m for m in project['mentions'] if m['block_id'] == block['id']
                          and m['start'] < end and start < m['end']]
                container = min((m for m in around if m['start'] <= match.start() and match.end() <= m['end']),
                                key=lambda m: m['end'] - m['start'], default=None)
                if any(m is not container and not (start <= m['start'] and m['end'] <= end) for m in around):
                    continue  # the edit would cut another mention
                taken.append((block['id'], match.start(), match.end()))
                span, phrase = _rewrite(match, old, new, mode, case)
                rows.append({'id': uid(), 'doc_id': doc['id'], 'role': doc['role'], 'page': block['page'],
                             'region': block['region'], 'block_id': block['id'], 'start': start, 'end': end,
                             'text': match['m'], 'context': block['text'], 'candidates': [], 'concept_id': None,
                             'status': container['status'] if container else 'confirmed', 'manual': False,
                             'evidence_kind': block.get('evidence_kind'), 'nested_in': container and container['id'],
                             'container_text': container and container['text'], 'phrase_text': match.group(),
                             'phrase_new': phrase, 'phrase_replacement': span})
    return rows


def initials(phrase):
    return ''.join(w[0] for w in re.findall(r'[^\W\d_]+', phrase)).casefold()


def repeated_head(block_text, end, text, new, normalized):
    """(end, text) widened over a next word that repeats the last word of the new abbreviation's expansion."""
    if not (case_sensitive(text) and case_sensitive(new)):
        return end, text
    expansion = next((n for _, n in normalized.values() if len(n.split()) > 1 and initials(n) == new.casefold()), None)
    follow = re.match(r'\s+([^\W\d_]+)(?![\w-])', block_text[end:])
    if expansion and follow and follow[1].casefold() == expansion.split()[-1].casefold():
        return end + follow.end(), text + follow.group()
    return end, text


def extra_rows(project, concept_id, normalized, own, case):
    """Rows beyond the concept's own mentions: nested forms (nested_forms), then coordinated phrases."""
    from .nested_forms import nested_occurrences
    nested = nested_occurrences(project, concept_id, normalized)
    taken = [(m['block_id'], m['start'], m['end']) for m in own + nested]
    return nested + coordinated_phrases(project, concept_id, normalized, taken, case)
