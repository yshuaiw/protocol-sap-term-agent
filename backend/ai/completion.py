"""Exact-form completion after linking (proposal 05 "retrieve exact and contextual matches"; decision D29).

Discovery tends to report a term once per chunk, and rename previews read only stored mentions, so every
spelling the model linked is searched again in all selected blocks. No model call is made.

- Forms are the spellings of the model's own mentions; case follows form_key (abbreviation-like forms are
  case-sensitive), whitespace may differ (PDF line breaks), and longer forms win over nested ones.
- Existing mentions are never changed; overlapping matches are skipped.
- A form owned by one confirmed concept with no flagged occurrence is linked as an active program match
  (review_origin 'program'). A form with several concepts or any flagged occurrence is added unresolved.
- A single plain word is completed only when it is the concept's name (or the name before a trailing
  parenthetical: "Pembrolizumab" for "Pembrolizumab (Keytruda®)"), has internal capitals, digits or symbols
  (MedDRA, E-code), or the model linked it at least REPEATED times ("placebo"), so a stray model span such as
  "primary" cannot spread; a bare number is never completed; skipped forms are listed in the run.
- A form ending in a letter also matches before a plural "s" ("DLTs"). The span stays the linked form, so a
  rename mapping for "DLT" applies and the "s" is kept.
"""
import re

from .linking import form_key
from .workflow import stable_id


def case_sensitive(form):
    return form_key(form) != form.casefold()


REPEATED = 3


def distinctive(form, concept_names, linked):
    if not re.search(r'[^\W\d_]', form):
        return False  # A bare number ("5") is not a term.
    # Internal capital (MedDRA), a digit (HbA1c), or a symbol in a capitalized token (E-code); not "follow-up".
    marked = bool(re.search(r'\w[A-Z]|\d', form) or (re.search(r'[^\w\s]', form) and re.search(r'[A-Z]', form)))
    return (case_sensitive(form) or len(form.split()) > 1 or marked or form.casefold() in concept_names
            or linked >= REPEATED)


def name_head(name):
    return re.sub(r'\s*\([^()]*\)\s*$', '', name)


def pattern(form):
    body = r'\s+'.join(re.escape(part) for part in form.split())
    plural = 's?' if form[-1:].isalpha() and form[-1:] not in 'sS' else ''
    # Hyphenated compounds ("placebo-controlled", "non-FAS") are different words, not occurrences of the form.
    end = r'(?=' + plural + r'(?!\w)(?!-\w))'
    return re.compile(r'(?<!\w)(?<!\w-)' + body + end, 0 if case_sensitive(form) else re.IGNORECASE)


def form_flags(mentions, concepts):
    """Per form_key of the linked spellings: owning concepts, flagged keys, first spelling and link count.

    A key is flagged when any of its mentions is not confirmed or belongs to an unconfirmed concept. Registry
    rescans reuse this with the model's mentions, so an edit applies the same rule as generation.
    """
    owners, flagged, spelling, linked = {}, set(), {}, {}
    for m in mentions:
        key = form_key(m['text'])
        linked[key] = linked.get(key, 0) + 1
        spelling.setdefault(key, m['text'])
        owners.setdefault(key, set()).add(m['concept_id'])
        concept = concepts.get(m['concept_id'])
        if m['status'] != 'confirmed' or not concept or not concept.get('confirmed'):
            flagged.add(key)
    return owners, flagged, spelling, linked


def complete_exact_forms(project):
    concepts = {c['id']: c for c in project['concepts']}
    owners, flagged, spelling, linked = form_flags(project['mentions'], concepts)
    taken = {}
    for m in project['mentions']:
        taken.setdefault(m['block_id'], []).append((m['start'], m['end']))
    added, skipped = [], []
    for key in sorted(owners, key=lambda k: (-len(spelling[k]), spelling[k])):
        form, cids = spelling[key], sorted(c for c in owners[key] if c)
        names = {n.casefold() for c in cids if c in concepts for n in (concepts[c]['name'], name_head(concepts[c]['name']))}
        if not cids or not form.strip() or not distinctive(form, names, linked[key]):
            skipped.append(form)
            continue
        single = len(cids) == 1 and key not in flagged
        regex = pattern(form)
        for doc in project['documents']:
            for block in doc['blocks']:
                spans = taken.setdefault(block['id'], [])
                for match in regex.finditer(block['text']):
                    start, end = match.span()
                    if any(s < end and start < e for s, e in spans):
                        continue
                    spans.append((start, end))
                    added.append({
                        'id': stable_id('exact-form', block['id'], start, end), 'doc_id': doc['id'], 'role': doc['role'],
                        'page': block['page'], 'region': block['region'], 'block_id': block['id'], 'start': start, 'end': end,
                        'text': match.group(), 'context': block['text'],
                        'evidence_kind': block.get('evidence_kind', 'native_text'),
                        'concept_id': cids[0] if len(cids) == 1 else None, 'candidates': cids,
                        'status': 'confirmed' if single else 'unresolved', 'manual': False, 'review_origin': 'program',
                        'link_basis': 'exact_form', 'origin': 'program',
                        'model_reason': ('Exact match of a spelling the model linked to this concept.' if single else
                                         'Exact match of a spelling that is flagged or used for several concepts; reviewer association required.')})
    order = {(d['id'], b['id']): (i, j) for i, d in enumerate(project['documents']) for j, b in enumerate(d['blocks'])}
    added.sort(key=lambda m: (order[(m['doc_id'], m['block_id'])], m['start']))
    project['mentions'] = project['mentions'] + added
    return {'added': len(added), 'confirmed': sum(m['status'] == 'confirmed' for m in added),
            'unresolved': sum(m['status'] == 'unresolved' for m in added), 'skipped_forms': sorted(set(skipped))}
