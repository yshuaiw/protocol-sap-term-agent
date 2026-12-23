"""Conservative candidate discovery; equality is evidence to review, not proof of identity."""
import re
import uuid

CATEGORIES = ('treatment', 'visit', 'endpoint', 'label')
PATTERNS = {
    'treatment': r'\b(?:treatment\s+arm\s+(?:[A-Z]\d*|\d+)|arm\s+(?:[A-Z]\d*|\d+)|cohort\s+\d+|dapagliflozin|placebo)\b',
    'visit': r'\b(?:visit\s+\d+(?:[A-Z])?|week\s+\d+|day\s+\d+|screening\s+visit|baseline\s+visit|follow-up\s+visit|end\s+of\s+treatment)\b',
    'endpoint': r'\b(?:primary\s+(?:composite\s+)?endpoint|secondary\s+(?:composite\s+)?endpoint|overall\s+survival|progression-free\s+survival|objective\s+response\s+rate|disease\s+control\s+rate|duration\s+of\s+response)\b',
    'label': r'\b(?:full\s+analysis\s+set|safety\s+analysis\s+set|per[- ]protocol\s+(?:set|population)|response[- ]evaluable\s+set|intention[- ]to[- ]treat|primary\s+analyses\s+censoring\s+date|study\s+end\s+date)\b',
}


def uid():
    return uuid.uuid4().hex


def bounded(form):
    """Regex for one spelling as a whole word; pair it with re.I (short aliases such as "AE" stay word-bounded)."""
    return r'(?<!\w)' + re.escape(form) + r'(?!\w)'


def matches(text, form):
    return re.finditer(bounded(form), text, re.I)


def compound(text, match):
    """Part of a hyphenated compound ("CV death" in "non-CV death"): another word, as in exact completion."""
    return bool(re.search(r'\w-$', text[:match.start()][-2:]) or re.match(r'-\w', text[match.end():][:2]))


def build_registry(project):
    concepts = {}
    for doc in project['documents']:
        for block in doc['blocks']:
            for category, pattern in PATTERNS.items():
                for match in re.finditer(pattern, block['text'], re.I):
                    name = match.group()
                    key = re.sub(r'\s+', ' ', name).lower()
                    if key not in concepts:
                        concepts[key] = {'id': uid(), 'name': name, 'category': category,
                                         'aliases': [], 'confirmed': False,
                                         'evidence': f"{doc['role']} p{block['page']}: {block['text']}",
                                         'note': 'Rule candidate. Same spelling may denote different concepts. Confirm evidence before editing.'}
    # Only harvest abbreviations beside in-scope names; don't index every medical acronym.
    for concept in concepts.values():
        for doc in project['documents']:
            for block in doc['blocks']:
                text = block['text']
                for match in matches(text, concept['name']):
                    tail = text[match.end():match.end() + 24]
                    abbr = re.match(r'\s*\(([A-Z][A-Z0-9-]{1,12})\)', tail)
                    if abbr and abbr[1] not in concept['aliases']:
                        concept['aliases'].append(abbr[1])
                abbr = re.match(r'^([A-Z][A-Z0-9-]{1,12})\s+' + re.escape(concept['name']) + r'\b', text, re.I)
                if abbr and abbr[1].isupper() and abbr[1] not in concept['aliases']:
                    concept['aliases'].append(abbr[1])
    project['concepts'] = list(concepts.values())
    rescan(project)


def registered_occurrences(project, concept_ids, linked):
    """{(block_id, start, end): occurrence} of the registered forms of the given concepts.

    Single plain words follow the completion rule (completion.distinctive): a generic alias such as "treatment"
    or "E" is not indexed unless it is the concept name, abbreviation-like, marked, or model-linked repeatedly.
    """
    from .ai.completion import distinctive, name_head
    from .ai.linking import form_key
    forms = {}
    for concept in project['concepts']:
        if concept['id'] in concept_ids:
            names = {concept['name'].casefold(), name_head(concept['name']).casefold()}
            forms[concept['id']] = [f for f in dict.fromkeys([concept['name'], *concept['aliases']])
                                    if f.strip() and distinctive(f, names, linked.get(form_key(f), 0))]
    found = {}
    for doc in project['documents']:
        for block in doc['blocks']:
            for concept in project['concepts']:
                if concept['id'] not in concept_ids:
                    continue
                spans = [match for form in forms[concept['id']] for match in matches(block['text'], form)
                         if not compound(block['text'], match)]
                accepted = []
                for match in sorted(spans, key=lambda m: (-(m.end() - m.start()), m.start())):
                    # A longer registered name wins over its own nested alias.
                    if any(match.start() < end and match.end() > start for start, end in accepted):
                        continue
                    accepted.append((match.start(), match.end()))
                    item = found.setdefault((block['id'], match.start(), match.end()), {
                        'id': uid(), 'doc_id': doc['id'], 'role': doc['role'], 'page': block['page'],
                        'region': block['region'], 'block_id': block['id'], 'start': match.start(), 'end': match.end(),
                        'text': match.group(), 'context': block['text'], 'candidates': [], 'manual': False})
                    if concept['id'] not in item['candidates']:
                        item['candidates'].append(concept['id'])
    return found


def rescan(project, concept_ids=None):
    """Index the registered forms of the edited concepts (all when None) and re-derive their mentions' status.

    Mentions of other concepts are left exactly as they are. Model links and exact-form completions are kept even
    when their spelling is not a registered form; a registry match of a form no longer registered is dropped.
    Reviewer decisions (manual) always win. Status follows the generation rules: a supported model link is active
    when its concept is confirmed; a completion or registry match is active only when its spelling has one owner,
    the concept is confirmed and the model flagged none of that spelling's links (completion.form_flags).
    """
    from .ai.completion import form_flags
    from .ai.linking import form_key
    concepts = {c['id']: c for c in project['concepts']}
    targets = set(concepts) if concept_ids is None else set(concept_ids) & set(concepts)
    model = [m for m in project['mentions'] if 'model_link_status' in m]
    owners, flagged, _, linked = form_flags(model, concepts)
    found = registered_occurrences(project, targets, linked)
    confirmed = lambda cid: bool(concepts.get(cid, {}).get('confirmed'))

    def derive(m, occurrence):
        key = form_key(m['text'])
        candidates = list(m.get('candidates') or [])
        if m.get('link_basis') == 'exact_form':
            candidates = sorted(c for c in owners.get(key, candidates) if c)
        candidates += [c for c in (occurrence or {}).get('candidates', []) if c not in candidates]
        if m.get('manual') and m.get('concept_id') in concepts:
            m['candidates'] = candidates
            return m
        if occurrence is None and 'model_link_status' not in m and m.get('link_basis') != 'exact_form':
            candidates = [c for c in candidates if c not in targets]  # Its registered form was removed.
            if not candidates:
                return None
        m['candidates'] = candidates
        single = len(candidates) == 1
        if 'model_link_status' in m:
            m['status'] = ('confirmed' if single and m['model_link_status'] == 'supported' and confirmed(m['concept_id'])
                           else 'unresolved')
            return m
        cid = candidates[0] if single else None
        own = owners.get(key, {cid}) - {None}
        active = single and confirmed(cid) and key not in flagged and own <= {cid}
        m.update(concept_id=cid, status='confirmed' if active else 'unresolved', manual=False)
        return m

    result, by_block = [], {}
    for m in project['mentions']:
        occurrence = found.pop((m['block_id'], m['start'], m['end']), None)
        if occurrence or m.get('concept_id') in targets or set(m.get('candidates') or []) & targets:
            m = derive(m, occurrence)
        if m:
            result.append(m)
            by_block.setdefault(m['block_id'], []).append(m)
    for occurrence in found.values():
        # A new match nested in or around an existing link of the same concept is the same occurrence.
        if any(o['start'] < occurrence['end'] and occurrence['start'] < o['end']
               and set(o.get('candidates') or [o.get('concept_id')]) & set(occurrence['candidates'])
               for o in by_block.get(occurrence['block_id'], [])):
            continue
        result.append(derive(occurrence, occurrence))
    order = {b['id']: (i, j) for i, d in enumerate(project['documents']) for j, b in enumerate(d['blocks'])}
    result.sort(key=lambda m: (order.get(m['block_id'], (len(order), 0)), m['start']))
    project['mentions'] = result


def reindex_after_edits(project, plan, approved_ids):
    """Keep reviewed links while shifting offsets and adding approved new naming forms."""
    from collections import defaultdict
    changes = defaultdict(list)
    approved = [i for i in plan['items'] if i['id'] in approved_ids]
    for item in approved:
        changes[item['block_id']].append(item)
    concept = next(c for c in project['concepts'] if c['id'] == plan['concept_id'])
    old_forms = [concept['name'], *concept['aliases']]
    mappings = {old.casefold(): new for old, new in plan['mappings'].items()}
    if concept['name'].casefold() in mappings:
        concept['name'] = mappings[concept['name'].casefold()]
    concept['aliases'] = list(dict.fromkeys([*concept['aliases'], *old_forms, *[i.get('mapped', i['new']) for i in approved if not i.get('phrase_new')]]))  # as requested, not each occurrence's case or plural
    concept['aliases'] = [a for a in concept['aliases'] if a != concept['name']]
    blocks = {b['id']: b['text'] for d in project['documents'] for b in d['blocks']}
    retained = []
    for mention in project['mentions']:
        edits = changes[mention['block_id']]
        overlap = [i for i in edits if i['start'] < mention['end'] and i['end'] > mention['start']]
        shift = sum(len(i['new']) - len(i['text']) for i in edits if i['end'] <= mention['start'])
        inside = [i for i in overlap if i.get('nested_in') and mention['start'] <= i['start'] and i['end'] <= mention['end']]
        if overlap and len(inside) == len(overlap):
            # Renamed words inside this longer name of another concept: its link stays, its text follows.
            text = mention['text']
            for i in sorted(inside, key=lambda i: -i['start']):
                text = text[:i['start'] - mention['start']] + i['new'] + text[i['end'] - mention['start']:]
            mention.update(text=text, end=mention['start'] + len(text))
        elif overlap:
            if len(overlap) != 1 or overlap[0]['id'] != mention['id']:
                continue
            # Approval decides the link too: an approved unresolved occurrence belongs to the renamed concept.
            mention.update(text=overlap[0]['new'], status='confirmed', manual=True, concept_id=plan['concept_id'])
            if plan['concept_id'] not in mention.setdefault('candidates', []):
                mention['candidates'].append(plan['concept_id'])
            if overlap[0]['proposal'] == 'unresolved':
                mention['review_origin'] = 'reviewer'
            mention['end'] = mention['start'] + len(mention['text'])
        mention['start'] += shift
        mention['end'] += shift
        mention['context'] = blocks[mention['block_id']]
        retained.append(mention)
    project['mentions'] = retained
    rescan(project, {plan['concept_id']})
