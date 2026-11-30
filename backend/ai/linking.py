"""Paged semantic association with explicit abstention, merged identical spellings and exact legacy-cache replay."""
import re
import threading

from .client import ModelError
from .concurrency import run_units, with_retries
from .schemas import Links
from .linking_context import (budget, candidate_groups, concept_card, evidence_packets,
                              fits, index_fragments, pack_rows, request_size, source_rows, wire_candidate)
from ..operations import CURRENT, check

PROGRESS_LOCK = threading.Lock()
CONTEXTS_PER_FORM = 4  # Additional representative contexts beyond the first occurrence.


def publish(progress, client):
    with PROGRESS_LOCK:
        progress['http_attempts'] = client.http_attempts - progress.get('_initial_attempts', client.http_attempts)
        op = CURRENT.get()
        if op:
            op.progress = {k: v for k, v in progress.items() if not k.startswith('_')}


def bump(progress, key, amount=1):
    with PROGRESS_LOCK:
        progress[key] = progress.get(key, 0) + amount


def checked_assignments(response, ids):
    rows = response['assignments']
    returned = [r['candidate_id'] for r in rows]
    if len(returned) != len(set(returned)) or set(returned) != set(ids):
        raise ModelError('Semantic linking omitted, duplicated or invented candidate IDs.')
    return rows


def call(client, stage, payload, progress):
    size = request_size(client, stage, payload)
    if size > budget(client):
        raise ModelError('Linking packet exceeds its complete request budget; no source was truncated.')
    publish(progress, client)
    result = client.complete(stage, payload, Links)
    with PROGRESS_LOCK:
        progress['max_input_characters'] = max(progress.get('max_input_characters', 0), size)
        progress['cache_hits'] = progress.get('cache_hits', 0) + int(client.last_cached())
    return checked_assignments(result, [c['id'] for c in payload['candidates']])


def accepted(client, stage, payload, progress):
    """One concurrent unit: request, check IDs, then accept on the same worker thread."""
    rows = call(client, stage, payload, progress)
    client.accept()
    return rows


def abstain(c, reason):
    """Abstention keeps a merged form as one concept; its occurrences await reviewer association."""
    return dict(candidate_id=c['id'], group_id='new:uncertain-' + c['id'], canonical_name=c['canonical_name'],
                category=c['category'], definition=c['definition'], reason=reason[:1500], ambiguous=True, hold='program')


def form_key(text):
    """Case-insensitive, except abbreviation-like spellings (CAB LA, FAS, eGFR, HbA1c) where case can carry meaning."""
    letters = [ch for ch in text if ch.isalpha()]
    upper = sum(ch.isupper() for ch in letters)
    words = re.findall(r'[^\W\d_]+', text)
    abbreviation = upper >= 2 and upper * 2 >= len(letters) and max(map(len, words), default=0) <= 5
    return text if abbreviation else text.casefold()


def form_units(candidates):
    """Merge identical spellings (see form_key) across documents; keep every member occurrence."""
    forms = {}
    for c in candidates:
        forms.setdefault(form_key(c['text']), []).append(c)
    units = []
    for members in forms.values():
        first, chosen, seen = members[0], [], {(members[0]['role'], members[0]['page'])}
        # Prefer the other document role, then distinct pages, then any remaining occurrence.
        for rule in ('role', 'page', 'any'):
            for m in members[1:]:
                key = (m['role'], m['page'])
                if len(chosen) >= CONTEXTS_PER_FORM or m in chosen or (rule != 'any' and key in seen) or                         (rule == 'role' and m['role'] == first['role']):
                    continue
                seen.add(key)
                chosen.append(m)
        others = [{'role': m['role'], 'page': m['page'], 'region': m['region'], 'evidence': m['evidence'],
                   'context': m['context'][max(0, m['start'] - 300):m['end'] + 300]} for m in chosen]
        spellings = list(dict.fromkeys(m['text'] for m in members if m['text'] != first['text']))
        units.append({**first, 'members': members, 'occurrences': len(members), 'other_contexts': others,
                      **({'other_spellings': spellings} if spellings else {})})
    return units


def verify_pairs(pairs, concepts, representatives, refs, client, progress):
    """Check every original range for each proposed pair; one conflict prevents merging."""
    results = {}
    pending = []
    def base_for(items):
        return {'phase': 'evidence_page', 'candidates': [wire_candidate(c, c['id']) for c, cid in items],
                'ledger': [concept_card(concepts[cid], representatives[cid], refs[cid]) for cid in dict.fromkeys(cid for _, cid in items)],
                'expected_matches': {c['id']: refs[cid] for c, cid in items}}
    groups = []
    for pair in pairs:
        if pending and not fits(client, 'linking_verify', base_for([*pending, pair]), reserve=12000):
            groups.append(pending)
            pending = []
        pending.append(pair)
    if pending:
        groups.append(pending)
    for group in groups:
        base = base_for(group)
        valid = {c['id']: True for c, _ in group}
        latest = {}
        unique = {}
        for c, cid in group:
            for row in [*source_rows(c, c['id']), *source_rows(representatives[cid], refs[cid])]:
                key = (row.get('doc_id'), row['block_id'], row['start'], row['end'], row['text'])
                if key in unique:
                    unique[key]['owners'].append(row['owner'])
                else:
                    unique[key] = {**row, 'owners': [row['owner']]}
        packets = list(evidence_packets(client, base, unique.values()))
        outcomes = run_units(client, packets, lambda packet: accepted(client, 'linking_verify', packet, progress), isolate=False, retry=False)
        uncertain = set()
        for rows, _ in outcomes:
            for item in rows:
                cid = next(cid for c, cid in group if c['id'] == item['candidate_id'])
                if (item['group_id'] != refs[cid] or item['category'] != concepts[cid]['category'] or
                        item['canonical_name'].casefold() != concepts[cid]['name'].casefold()):
                    valid[item['candidate_id']] = False
                elif item['ambiguous']:
                    uncertain.add(item['candidate_id'])
                latest[item['candidate_id']] = {**item, 'group_id': cid, 'canonical_name': concepts[cid]['name']}
        bump(progress, 'evidence_requests', len(packets))
        for c, cid in group:
            if not valid[c['id']]:
                results[c['id']] = abstain(c, 'Conflicting or insufficient full-source evidence; reviewer association required.')
            elif c['id'] in uncertain:
                results[c['id']] = {**latest[c['id']], 'ambiguous': True, 'hold': 'match',
                                    'reason': f"Matched to existing concept '{concepts[cid]['name']}', but the evidence check was uncertain; "
                                              'review each occurrence. ' + latest[c['id']]['reason']}
            else:
                results[c['id']] = latest[c['id']]
    return results


def resolve_group(group, concepts, representatives, client, progress):
    refs = {cid: f'L{i+1}' for i, cid in enumerate(concepts)}
    reverse = {v: k for k, v in refs.items()}
    local = [{**c, 'id': f'C{i+1}'} for i, c in enumerate(group)]
    original = {c['id']: group[i]['id'] for i, c in enumerate(local)}
    uncertain, hits, unsure = set(), {c['id']: set() for c in local}, {c['id']: {} for c in local}
    base = {'phase': 'index_page', 'candidates': [wire_candidate(c, c['id']) for c in local]}
    pages = list(pack_rows(client, 'linking_scan', base, 'ledger', index_fragments(concepts, representatives, refs)))
    progress['index_pages_current'] = len(pages)
    progress['index_pages_current_checked'] = 0
    def scan(page):
        rows = accepted(client, 'linking_scan', page, progress)
        bump(progress, 'index_pages_checked')
        bump(progress, 'index_pages_current_checked')
        return rows
    # Index pages are independent views of the same ledger snapshot; every page is still checked.
    for page, (rows, _) in zip(pages, run_units(client, pages, scan, isolate=False, retry=False)):
        check()
        allowed = {c['id'] for c in page['ledger']}
        for item in rows:
            ident, ref = item['candidate_id'], item['group_id']
            if ref in allowed:
                cid = reverse[ref]
                if item['category'] != concepts[cid]['category'] or item['canonical_name'].casefold() != concepts[cid]['name'].casefold():
                    uncertain.add(ident)
                elif item['ambiguous']:
                    unsure[ident][cid] = item  # Matched, but the model was not sure: held under that concept.
                else:
                    hits[ident].add(cid)
            elif not ref.startswith('new:'):
                uncertain.add(ident)
            # new:* means no match on this page, even when flagged; creation can still mark the form ambiguous.
    results, pairs, new = {}, [], []
    for c in local:
        matched = hits[c['id']] | set(unsure[c['id']])
        if c['id'] in uncertain or len(matched) > 1:
            results[c['id']] = abstain(c, 'Index pages contain conflicting, unknown or uncertain matches; reviewer association required.')
        elif hits[c['id']]:
            pairs.append((c, next(iter(hits[c['id']]))))
        elif unsure[c['id']]:
            cid, item = next(iter(unsure[c['id']].items()))
            results[c['id']] = {**item, 'group_id': cid, 'canonical_name': concepts[cid]['name'], 'ambiguous': True, 'hold': 'match',
                                'reason': f"Matched to existing concept '{concepts[cid]['name']}' on the index, but the model was uncertain; "
                                          'review each occurrence. ' + item['reason']}
        else:
            new.append(c)
    results.update(verify_pairs(pairs, concepts, representatives, refs, client, progress))
    if new:
        payload = {'phase': 'new_groups', 'ledger': [], 'candidates': [wire_candidate(c, c['id']) for c in new]}
        for item in accepted(client, 'linking_create', payload, progress):
            results[item['candidate_id']] = item
    publish(progress, client)
    return [{**results[c['id']], 'candidate_id': original[c['id']]} for c in local]


def legacy_payload(group, ledger):
    candidate_refs = {f'C{i+1}': c['id'] for i, c in enumerate(group)}
    ledger_refs = {f'L{i+1}': c['id'] for i, c in enumerate(ledger)}
    reverse = {v: k for k, v in candidate_refs.items()}
    hidden = ('id', 'doc_id', 'block_id', 'start', 'end', 'members', 'occurrences', 'other_contexts')
    payload = {'ledger': [{**c, 'id': f'L{i+1}'} for i, c in enumerate(ledger)],
               'candidates': [{**{k: v for k, v in c.items() if k not in hidden},
                               'id': reverse[c['id']]} for c in group]}
    return payload, candidate_refs, ledger_refs


def mention_for(c, cid, item, client):
    return {k: c[k] for k in ('id', 'doc_id', 'role', 'page', 'region', 'block_id', 'start', 'end', 'text', 'context', 'evidence_kind')} | {
        'concept_id': cid, 'candidates': [cid], 'status': 'unresolved' if item['ambiguous'] else 'confirmed', 'manual': False,
        'review_origin': 'model',
        'model_link_status': 'ambiguous' if item['ambiguous'] else 'supported', 'model_reason': item['reason'], 'origin': client.settings.provider}


def link_registry(project, candidates, client, run):
    from .workflow import stable_id, batches, record_unprocessed
    concepts, mentions, ledger, representatives = {}, [], [], {}
    units = form_units(candidates)
    progress = run['linking_progress'] = dict(candidates_total=len(candidates), candidates_completed=0,
        forms_total=len(units), legacy_batches_reused=0, index_pages_checked=0, evidence_requests=0, cache_hits=0,
        _initial_attempts=client.http_attempts)
    legacy_prefix, attempted, failed = True, 0, None
    groups = list(batches(units, client.settings.link_batch_size))
    group_index = 0
    while groups:
        group = groups.pop(0)
        check()
        assignments = None
        if legacy_prefix:
            payload, candidate_refs, ledger_refs = legacy_payload(group, ledger)
            response = client.complete('linking', payload, Links, cache_only=True)
            if response is not None:
                assignments = [{**a, 'candidate_id': candidate_refs[a['candidate_id']],
                    'group_id': ledger_refs.get(a['group_id'], a['group_id'])}
                    for a in checked_assignments(response, candidate_refs)]
                progress['legacy_batches_reused'] += 1
                progress['cache_hits'] += 1
            else:
                legacy_prefix = False
        if assignments is None:
            bounded = list(candidate_groups(group, client.settings.link_batch_size, client))
            group, groups = bounded[0], [*bounded[1:], *groups]
            attempted += 1
            try:
                # A retry re-reads already accepted pages from cache and re-sends only failed requests.
                assignments = with_retries(client, lambda: resolve_group(group, concepts, representatives, client, progress))
            except ModelError as exc:
                if exc.fatal:
                    raise
                failed = failed or exc
                record_unprocessed(run, 'linking', group_index, [{k: m[k] for k in ('block_id', 'role', 'start', 'end')}
                                                                 for u in group for m in u.get('members', [u])], str(exc))
                assignments = [abstain(u, 'Linking failed after retries; reviewer association required.') for u in group]
        group_map, unit_map = {}, {u['id']: u for u in group}
        for item in assignments:
            unit = unit_map[item['candidate_id']]
            members = unit.get('members', [unit])
            raw = item['group_id']
            if item['ambiguous'] and not (item.get('hold') == 'match' and raw in concepts):
                cid = stable_id('ambiguous', item['candidate_id'])
            elif raw in concepts:
                cid = raw
            elif raw.startswith('new:') and len(raw) <= 150:
                cid = group_map.setdefault(raw, stable_id(project['id'], group_index, raw))
            else:
                cid = stable_id('unknown-link', item['candidate_id'])
                item = {**item, 'ambiguous': True, 'reason': 'Model returned an unknown concept reference; kept separate for reviewer association. ' + item['reason']}
                run.setdefault('linking_conflicts', []).append(item['candidate_id'])
            if cid in concepts and (concepts[cid]['category'] != item['category'] or concepts[cid]['name'] != item['canonical_name']):
                cid = stable_id('link-conflict', item['candidate_id'])
                item = {**item, 'ambiguous': True, 'reason': 'Model group ID conflicts with its name/category; kept separate for reviewer association. ' + item['reason']}
                run.setdefault('linking_conflicts', []).append(item['candidate_id'])
            if item['ambiguous'] and not item.get('hold') and len(members) > 1:
                # One concept per form (not per occurrence); every occurrence is listed for reviewer association.
                item = {**item, 'reason': 'Identical spelling may carry different meanings; review each listed occurrence. ' + item['reason']}
            for c in members:
                # Supported model links are active by default (review_origin=model); flagged ones await a reviewer.
                concepts.setdefault(cid, {'id': cid, 'name': item['canonical_name'], 'category': item['category'],
                    'definition': item['definition'], 'aliases': [], 'confirmed': not item['ambiguous'], 'review_origin': 'model',
                    'evidence': f"{c['role']} {c['page']}: {c['context']}",
                    'definition_source': {k: c[k] for k in ('doc_id', 'role', 'page', 'region', 'block_id', 'start', 'end')},
                    'note': 'Model grouping is uncertain; reviewer association required.' if item['ambiguous'] else
                            'Model-accepted concept; active for renames until a reviewer changes it.',
                    'origin': client.settings.provider})
                representatives.setdefault(cid, unit)
                # Case variants are one form for renaming (mappings are case-insensitive), so they are not separate aliases.
                if c['text'].casefold() not in {f.casefold() for f in (concepts[cid]['name'], *concepts[cid]['aliases'])}:
                    concepts[cid]['aliases'].append(c['text'])
                mentions.append(mention_for(c, cid, item, client))
        ledger = [{k: c[k] for k in ('id', 'name', 'category', 'definition', 'aliases', 'evidence')} for c in concepts.values()]
        client.accept()
        progress['candidates_completed'] += sum(len(u.get('members', [u])) for u in group)
        publish(progress, client)
        group_index += 1
    if failed and run.get('unprocessed') and sum(u['stage'] == 'linking' for u in run['unprocessed']) == attempted:
        raise failed  # Every linking group failed: nothing semantic was produced, so the run fails as before.
    progress.pop('_initial_attempts', None)
    order = {c['id']: i for i, c in enumerate(candidates)}
    mentions.sort(key=lambda m: order[m['id']])  # Same order as discovery, independent of merging.
    project['concepts'], project['mentions'] = list(concepts.values()), mentions
