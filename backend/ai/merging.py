"""Merge model concepts that name the same referent.

Bounded linking sometimes keeps one referent as two concepts ("Reaching end stage renal disease (ESRD)" beside
"ESRD"; "Primary endpoint" beside "Primary endpoints"). The program proposes candidate pairs from surface overlap
(a shared form, a parenthetical abbreviation, or a short form inside a slightly longer one); the model decides each
pair; the program merges only pairs judged the same. Surface overlap alone never merges: "eGFR" and "decline in
eGFR" also overlap. Reviewer-edited and unconfirmed concepts are left alone. The larger concept keeps its name and
category and takes the other's name and aliases as aliases; every merge is recorded on the concept and in the run.
"""
import re

from .client import ModelError
from .concurrency import run_units
from .schemas import MergeDecisions

BATCH = 20
EXTRA_WORDS = 2


def _forms(concept):
    found = set()
    for form in [concept['name'], *concept['aliases']]:
        form = re.sub(r'\s+', ' ', form.strip())
        found.add(form.casefold())
        split = re.match(r'^(.*?)\s*\(([^()]+)\)$', form)
        if split:
            found |= {split[1].casefold(), split[2].casefold()}
    return {f for f in found if len(f) >= 2}


def _overlap(x, y):
    short, long = sorted((x, y), key=len)
    if short == long or short + 's' == long:
        return True
    extra = len(long.split()) - len(short.split())
    return (len(short.split()) <= 4 and 0 < extra <= EXTRA_WORDS
            and re.search(r'(?<![\w-])' + re.escape(short) + r'(?![\w-])', long) is not None)


def candidate_pairs(project):
    eligible = [c for c in project['concepts'] if c.get('confirmed') and c.get('review_origin') != 'reviewer']
    forms = {c['id']: _forms(c) for c in eligible}
    return [(a, b) for i, a in enumerate(eligible) for b in eligible[i + 1:]
            if any(_overlap(x, y) for x in forms[a['id']] for y in forms[b['id']])]


def _summary(project, concept):
    contexts = []
    for m in project['mentions']:
        if m['concept_id'] == concept['id'] and len(contexts) < 2:
            contexts.append(m['context'][max(0, m['start'] - 120):m['end'] + 120])
    return {'name': concept['name'], 'category': concept['category'], 'aliases': concept['aliases'][:12],
            'definition': (concept.get('definition') or '')[:300], 'contexts': contexts}


def merge_duplicates(project, client, run):
    """Ask the model about candidate pairs and merge those it judges the same referent."""
    pairs = candidate_pairs(project)
    run['merge_pairs'] = len(pairs)
    if not pairs:
        run['merged_concepts'] = []
        return
    batches = [pairs[i:i + BATCH] for i in range(0, len(pairs), BATCH)]

    def work(batch):
        payload = {'pairs': [{'pair_id': f'P{n + 1}', 'a': _summary(project, a), 'b': _summary(project, b)}
                             for n, (a, b) in enumerate(batch)]}
        result = client.complete('linking_merge', payload, MergeDecisions)
        rows = {d['pair_id']: d for d in result['decisions']}
        if len(rows) != len(result['decisions']) or set(rows) != {p['pair_id'] for p in payload['pairs']}:
            raise ModelError('Merge review must return exactly one decision for every pair.')
        client.accept()
        return [(a, b, rows[f'P{n + 1}']) for n, (a, b) in enumerate(batch)]

    same = []
    try:
        outcomes = run_units(client, batches, work, label='Concept merge review')
    except ModelError as exc:
        if exc.fatal:
            raise
        # Merging is optional: a failed review keeps the concepts apart instead of failing generation.
        run.setdefault('unprocessed', []).append({'stage': 'linking_merge', 'batch': 'all', 'error': str(exc)[:600]})
        run['merged_concepts'] = []
        return
    for index, (outcome, error) in enumerate(outcomes):
        if error:
            run.setdefault('unprocessed', []).append({'stage': 'linking_merge', 'batch': index, 'error': error[:600]})
            continue
        same += [(a, b, d['reason']) for a, b, d in outcome if d['same']]
    run['merged_concepts'] = apply_merges(project, same)


def apply_merges(project, same):
    """Union the judged pairs; the member with most mentions keeps its name. Returns the merge records."""
    parent = {c['id']: c['id'] for c in project['concepts']}

    def root(cid):
        while parent[cid] != cid:
            cid = parent[cid]
        return cid
    reasons = {}
    for a, b, reason in same:
        parent[root(b['id'])] = root(a['id'])
        reasons.setdefault(root(a['id']), []).append(f"{a['name']} = {b['name']}: {reason}")
    groups = {}
    for c in project['concepts']:
        groups.setdefault(root(c['id']), []).append(c)
    counts = {}
    for m in project['mentions']:
        counts[m['concept_id']] = counts.get(m['concept_id'], 0) + 1
    records, moved = [], {}
    for members in groups.values():
        if len(members) < 2:
            continue
        target = max(members, key=lambda c: counts.get(c['id'], 0))
        others = [c for c in members if c is not target]
        forms = [f for c in others for f in [c['name'], *c['aliases']]]
        target['aliases'] = [f for f in dict.fromkeys([*target['aliases'], *forms]) if f != target['name']]
        why = '; '.join(r for c in members for r in reasons.get(c['id'], []))
        target['note'] = (target.get('note', '') + f" Merged same-referent model concepts: {', '.join(c['name'] for c in others)}"
                          f" ({why[:1200]}).").strip()
        moved.update({c['id']: target['id'] for c in others})
        records.append({'into': target['name'], 'merged': [c['name'] for c in others], 'reasons': why[:2000]})
    if moved:
        project['concepts'] = [c for c in project['concepts'] if c['id'] not in moved]
        for m in project['mentions']:
            m['concept_id'] = moved.get(m['concept_id'], m['concept_id'])
            m['candidates'] = list(dict.fromkeys(moved.get(c, c) for c in m.get('candidates') or []))
    return records
