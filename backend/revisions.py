import re
from collections import Counter
from .registry import matches, uid

NUMBER = r'\d+(?:\.\d+)?'


def changed_numbers(old, new):
    """A number replaced by a different one ("5 mg" -> "2.5 mg", "Visit 1" -> "Visit 2") may change a design value.

    Adding or removing a number is a relabel, also when other numbers stay ("Visit 2" -> "Randomization Visit",
    "Neo-RCC" -> "PNV-101", "Visit 2, randomisation (day 0)" -> "Randomization Visit, randomisation (day 0)").
    """
    before, after = Counter(re.findall(NUMBER, old)), Counter(re.findall(NUMBER, new))
    return bool(before - after and after - before)


WORD = re.compile(r'[^\W\d_]+')
SMALL = {'a', 'an', 'and', 'as', 'at', 'by', 'for', 'from', 'in', 'of', 'on', 'or', 'the', 'to', 'with'}


def fixed(text, word):
    """Abbreviations, codes and mixed-case names keep their case: SCV, irTox, the "A" in "Part A", the "D" in "D-28"."""
    run = text[word.start():word.end()]
    beside = text[max(word.start() - 1, 0):word.end() + 1]
    return bool(re.search(r'\w[A-Z]', run) or (len(run) == 1 and run.isupper()) or re.search(r'\d', beside))


def case_style(text):
    """'lower', 'sentence' or 'title' from the plain words of an occurrence; None when it has no plain words or mixes."""
    plain = [w.group() for w in WORD.finditer(text) if not fixed(text, w)]
    if all(w.islower() for w in plain) and len(plain) > 1:
        return 'lower'
    if len(plain) < 2:
        return None  # one plain word ("Visit 2", "placebo") does not show a case style
    capital = [w[0].isupper() and w[1:].islower() for w in plain]
    if not capital[0]:
        return None
    rest = [(c, w.casefold() in SMALL) for c, w in zip(capital[1:], plain[1:])]
    if rest and all(c or small for c, small in rest) and any(c for c, _ in rest):
        return 'title'
    if all(w.islower() for w in plain[1:]):
        return 'sentence'
    return None


def restyle(new, style):
    """The replacement in the occurrence's case style; fixed words are never changed."""
    if not style:
        return new
    words = [w for w in WORD.finditer(new) if not fixed(new, w)]
    out = list(new)
    for i, w in enumerate(words):
        word = w.group().lower()
        if style == 'title' and (i == 0 or word not in SMALL) or style == 'sentence' and i == 0:
            word = word[0].upper() + word[1:]
        out[w.start():w.end()] = word
    return ''.join(out)


def replacement_case(occurrence, form, new):
    """The mapped replacement in this occurrence's case.

    A lowercase occurrence gets a lowercase replacement. An occurrence spelled exactly like the mapped form keeps
    the replacement as requested, unless the replacement is all lowercase and so shows no case of its own.
    """
    style = case_style(occurrence)
    if style == 'lower' or occurrence != form or case_style(new) == 'lower':
        return restyle(new, style)
    return new


def requested_case(new, request):
    """Restore the request's capitals in a replacement the model lowercased ("enrollment visit" -> "Enrollment Visit").

    Only phrases of two or more words written in the request with capitals are restored, and only when the
    request never writes them in the replacement's own case; occurrence case is applied later by the preview.
    """
    words = list(re.finditer(r'\S+', new))
    out = new
    for size in range(len(words), 1, -1):
        for i in range(len(words) - size + 1):
            start, end = words[i].start(), words[i + size - 1].end()
            piece = out[start:end]
            lead = len(piece) - len(piece.lstrip('([{"\''))
            phrase = re.sub(r'\W+$', '', piece[lead:])
            if len(phrase.split()) < 2:
                continue
            restored = spelled_in(phrase, request)
            if restored:
                out = out[:start + lead] + restored + out[start + lead + len(phrase):]  # same length: offsets hold
    return out


def spelled_in(phrase, request):
    """The request's capitalized spelling of a phrase (a plural phrase may match its singular), or None."""
    tries = [(phrase, '')] + ([(phrase[:-1], phrase[-1])] if phrase[-1:] in 'sS' else [])
    for core, tail in tries:
        found = [m.group() for m in re.finditer(r'(?<!\w)' + re.escape(core) + r'(?!\w)', request, re.I)]
        if found:
            ok = core not in found and any(c.isupper() for c in found[0]) and len(found[0]) == len(core)
            return found[0] + tail if ok else None
    return None


def join_line_breaks(new, known):
    """"discontinua- tion" -> "discontinuation" when the joined word is written elsewhere (request, forms, mappings)."""
    words = {w.casefold() for w in re.findall(r'\w+', known)}
    return re.sub(r'(\w+)- ([a-z]\w*)',
                  lambda m: m[1] + m[2] if (m[1] + m[2]).casefold() in words else m[0], new)


def requested_spelling(mappings, forms, request):
    """Mappings with each replacement in the request's spelling: its capitals, no copied line-break hyphen."""
    known = ' '.join([request, *forms, *(m['new'] for m in mappings)])
    return [{**m, 'new': requested_case(join_line_breaks(m['new'], known), request)} for m in mappings]


def pluralize(word):
    if re.search(r'[A-Z0-9]$', word):
        return word + 's'  # DLE -> DLEs
    if re.search(r'[^aeiou]y$', word):
        return word[:-1] + 'ies'
    if re.search(r'(s|x|z|ch|sh)$', word):
        return word + 'es'
    return word + 's'


def plural_follows(text, end):
    """Completion keeps a plural "s" outside the span ("DLT" in "DLTs")."""
    return text[end:end + 1] == 's' and text[end - 1:end].isalpha() and not text[end + 1:end + 2].isalnum()


def registered(old, forms):
    """A registered form or its plural ("irAEs" for "irAE"): plural occurrences can have their own replacement."""
    folded = {f.casefold() for f in forms}
    return old.casefold() in folded or (old[-1:] in 'sS' and old[:-1].casefold() in folded)


def singular_mapped(text, normalized):
    """The mapped singular of a plural spelling (deaths -> death, statuses -> status, therapies -> therapy), or None."""
    for cut, add in ((3, 'y'), (2, ''), (1, '')):
        ending = {3: 'ies', 2: 'es', 1: 's'}[cut]
        if text.lower().endswith(ending) and len(text) > cut + 1 and (text[:-cut] + add).casefold() in normalized:
            return text[:-cut] + add
    return None


def occurrence_replacement(mention, block_text, normalized):
    """(text, end, replacement as requested, replacement here, plural) for one occurrence; replacement None if unmapped.

    A plural "s" left outside the span joins it: a mapping for the plural form wins, otherwise the mapped
    replacement is pluralized ("toxicity" -> "toxicities", "DLE" -> "DLEs").
    """
    text, end = mention['text'], mention['end']
    plural = plural_follows(block_text, end) and text[-1:] not in 'sS'
    if plural and (text + 's').casefold() in normalized:
        form, new = normalized[(text + 's').casefold()]
        return text + 's', end + 1, new, replacement_case(text + 's', form, new), True
    if text.casefold() not in normalized:
        singular = singular_mapped(text, normalized)
        if singular:  # a registered plural form ("CV deaths") follows its singular mapping
            form, new = normalized[singular.casefold()]
            return text, end, new, pluralize(replacement_case(singular, form, new)), True
        return text, end, None, None, False
    form, new = normalized[text.casefold()]
    here = replacement_case(text, form, new)
    if plural:
        return text + 's', end + 1, new, pluralize(here), True
    return text, end, new, here, False


def approvable(item):
    """A reviewer may approve a proposed update or an unresolved occurrence; preserved rows stay unchanged.

    Unresolved means the reviewer decides, so an approved one is applied as a reviewer override. Text in a
    non-editable source (field, tracked revision, embedded image) or an occurrence with no replacement cannot be
    patched either way.
    """
    return (item['proposal'] in ('update', 'unresolved') and item.get('editable', True)
            and item['new'] != item['text'])


def preview(project, concept_id, mappings):
    concept = next((c for c in project['concepts'] if c['id'] == concept_id), None)
    if not concept:
        raise ValueError('Unknown concept.')
    forms = [concept['name'], *concept['aliases']]
    normalized = {}
    for old, new in mappings.items():
        if not registered(old, forms) or not new.strip() or len(new) > 200 or any(c in new for c in '\r\n\t'):
            raise ValueError('Mappings must use registered forms and nonempty replacements of at most 200 characters.')
        if old.casefold() in normalized:
            raise ValueError('Duplicate case-insensitive mapping.')
        normalized[old.casefold()] = (old, new.strip())
    if not normalized:
        raise ValueError('Provide at least one replacement mapping.')
    items = []
    blocks = {b['id']: b for d in project['documents'] for b in d['blocks']}
    for mention in project['mentions']:
        if concept_id not in mention['candidates'] and mention['concept_id'] != concept_id:
            continue
        text, end, mapped, new, plural = occurrence_replacement(mention, blocks[mention['block_id']]['text'], normalized)
        status, reason = 'update', 'Confirmed concept link and explicit replacement mapping.'
        if mention['status'] == 'preserve' and mention['concept_id'] == concept_id:
            status, reason = 'preserve', 'Reviewer explicitly chose to preserve this occurrence.'
        elif mention['concept_id'] != concept_id or mention['status'] != 'confirmed':
            status, reason = 'unresolved', 'Concept association has not been confirmed, or this spelling is ambiguous.'
        elif not new or new == text:
            status, reason = 'preserve', 'No replacement requested for this form, or it already has the requested spelling.'
        elif any(m.start() <= mention['start'] and m.end() >= end for m in matches(mention['context'], new)):
            status, reason = 'preserve', 'This occurrence is already within the requested replacement form.'
        elif re.search(r'\b(previous|formerly|historical|original|version history|amendment history)\b', mention['context'], re.I):
            status, reason = 'preserve', 'Possible historical reference; preserved for separate review.'
        elif changed_numbers(text, new):
            status, reason = 'unresolved', 'Numeric label or design value changes need separate review; naming-only execution is blocked.'
        editable = blocks[mention['block_id']].get('editable', True)
        if not editable:
            status, reason = 'unresolved', 'This source field, tracked revision or embedded image requires manual source editing.'
        items.append({**mention, 'text': text, 'end': end, 'new': new or text, 'mapped': mapped or text,
                      'plural': plural, 'proposal': status, 'reason': reason, 'editable': editable})
    return {'id': uid(), 'base_revision': project['revision'], 'concept_id': concept_id,
            'mappings': mappings, 'items': items, 'applied': False}


def patch_blocks(project, plan, approved_ids):
    if plan['applied']:
        raise ValueError('This plan has already been applied.')
    if plan['base_revision'] != project['revision']:
        raise ValueError('Stale preview. Regenerate after project or registry changes.')
    items = {i['id']: i for i in plan['items']}
    if len(approved_ids) != len(set(approved_ids)) or not set(approved_ids) <= set(items):
        raise ValueError('Unknown or duplicate approval.')
    if not approved_ids:
        raise ValueError('Approve at least one update before applying.')
    approved = [items[i] for i in approved_ids]
    if any(not approvable(i) for i in approved):
        raise ValueError('Only proposed updates and unresolved occurrences with an editable replacement can be '
                         'approved; preserved occurrences stay unchanged.')
    blocks = {b['id']: b for d in project['documents'] for b in d['blocks']}
    grouped = {}
    for item in approved:
        block = blocks[item['block_id']]
        if not block.get('editable', True):
            raise ValueError('This source region is not editable by an approved text patch.')
        if block['text'][item['start']:item['end']] != item['text']:
            raise ValueError('Source anchor no longer matches the preview.')
        grouped.setdefault(block['id'], []).append(item)
    log = []
    for bid, changes in grouped.items():
        changes.sort(key=lambda i: i['start'])
        if any(a['end'] > b['start'] for a, b in zip(changes, changes[1:])):
            raise ValueError('Overlapping replacements require a new, nonoverlapping plan.')
        before = blocks[bid]['text']
        after = before
        for item in reversed(changes):
            after = after[:item['start']] + item['new'] + after[item['end']:]
            override = item['proposal'] == 'unresolved'
            log.append({'mention_id': item['id'], 'block_id': bid, 'page': item['page'], 'role': item['role'],
                        'region': item['region'], 'old': item['text'], 'new': item['new'], 'start': item['start'],
                        'reason': ('Reviewer approved an unresolved occurrence: ' if override else '') + item['reason'],
                        'reviewer_override': override})
        blocks[bid]['text'] = after
    plan['applied'] = True
    plan['approved_ids'] = approved_ids
    return log
