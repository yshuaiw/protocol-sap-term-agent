"""Register old forms that a naming request names but the register lacks.

The request is the reviewer's own wording, so a form it names is evidence the register may use. A proposed old
form that no concept registers is added when all of these hold:
- the request text itself contains the form (case-insensitive), so it never comes from the model alone;
- the form occurs as a whole word in the selected document text at least once;
- no other concept registers it (a shared spelling would change another concept's links);
- it is indexable under the exact-completion word rule (a generic single word such as "treatment" is not).
It becomes an alias of the concept the interpretation chose, or, when no existing concept matches, the name of a
new concept (category from the interpretation, confirmed, origin "request"). Only that concept is rescanned, under
the usual status rules; nothing is approved or changed in the documents. Every registration is listed.
"""
import re

from ..registry import CATEGORIES, matches, rescan, uid


def _owner(concepts, form):
    folded = form.casefold()
    return next((c for c in concepts if folded in {f.casefold() for f in [c['name'], *c['aliases']]}), None)


def _occurrences(project, form):
    return sum(1 for d in project.get('documents', []) for b in d['blocks'] for _ in matches(b['text'], form))


def _indexable(form, name):
    """The exact-completion word rule for an alias of a concept called name (its name is always indexed)."""
    from .completion import distinctive, name_head
    return distinctive(form, {name.casefold(), name_head(name).casefold()}, 0)


def register_request_forms(project, result, request):
    """Add qualifying unregistered old forms; return (concept_id, [registration]) after rescanning that concept."""
    concept = next((c for c in project['concepts'] if c['id'] == result['concept_id']), None)
    candidates = []
    for m in result['mappings']:
        form = m['old'].strip()
        owner = _owner(project['concepts'], form)
        if owner is not None or form.casefold() in {c.casefold() for c in candidates}:
            continue  # registered already (for this concept or another one), or listed twice
        if form and re.search(r'(?<!\w)' + re.escape(form) + r'(?!\w)', request, re.I) and _occurrences(project, form):
            candidates.append(form)
    name = concept['name'] if concept else (candidates or [''])[0]
    candidates = [f for f in candidates if f == name or _indexable(f, name)]
    if not candidates:
        return result['concept_id'], []
    if concept is None:
        category = result.get('new_concept_category') if result.get('new_concept_category') in CATEGORIES else 'label'
        concept = {'id': uid(), 'name': candidates[0], 'category': category, 'aliases': [], 'confirmed': True,
                   'review_origin': 'request', 'evidence': f'Named in a naming request: {request.strip()[:500]}',
                   'note': 'Created from the old form a naming request names; occurrences found by exact spelling.'}
        project['concepts'].append(concept)
        added = candidates[1:]
    else:
        added = candidates
    concept['aliases'] = list(dict.fromkeys([*concept['aliases'], *added]))
    rescan(project, {concept['id']})
    linked = lambda form: sum(m['text'].casefold() == form.casefold() and concept['id'] in (m.get('candidates') or [])
                              for m in project['mentions'])
    return concept['id'], [{'form': f, 'concept_id': concept['id'], 'new_concept': f == concept['name'],
                            'occurrences': linked(f)} for f in candidates]
