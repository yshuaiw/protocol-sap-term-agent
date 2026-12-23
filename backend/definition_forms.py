"""Keep an abbreviation and its full name different where one explains the other.

An abbreviation list row, "Study closure visit (SCV)" and "SCV = Study closure visit" define the abbreviation. A rename
that writes the abbreviation for the full name ("Write SCV instead of study closure visit") would leave "SCV SCV" or
"SCV (SCV)" there and lose the full name. No model call; the rule compares the two sides as they would read afterwards.

- Both sides equal and the neighbour does not change: the occurrence is preserved.
- Both sides equal because the abbreviation is renamed too, and the request gives no new full name: the full name is
  unresolved and has no replacement to approve, since the old one no longer matches and a new one is never invented.
- A replacement of a whole "Name (ABBR)" that would drop the name follows the same two cases.
Places recognized: "X (Y)", "X = Y" (also ":" or a dash), a text block that is only "X Y", and two neighbouring table cells.
"""
import re

KEPT = 'The abbreviation is explained here; the full name stays, because both sides would otherwise read the same.'
MISSING = ('The request renames the abbreviation but gives no new full name for the place that explains it. Repeat the '
           'request with the full name, for example "Rename ... to Full Name (ABBR)".')


ARTICLE = re.compile(r'an?\s+', re.I)


def _short(form):
    return len(form.split()) == 1 and len(re.findall(r'[A-Z]', form)) >= 2


def _same(x, y):
    return x.casefold().removesuffix('s') == y.casefold().removesuffix('s')


def _whole(form):
    base = form[:-1] if form[-1:] in 'sS' else form
    return r'(?<![\w-])' + r'\s+'.join(re.escape(w) for w in base.split()) + r's?(?![\w-])'


def _beside(before, after, form):
    """The form stands where it explains, or is explained by, the text between before and after."""
    f = _whole(form)
    header = r'(?:.*\bspecial term)?\s*'  # a page's column titles run into its first row
    return bool(re.match(r'\s*\(\s*' + f + r'\s*\)', after, re.I)
                or (re.search(f + r'\s*\(\s*$', before, re.I) and re.match(r'\s*\)', after))
                or re.search(f + r'\s*[=:\u2013\u2014-]\s*$', before, re.I)
                or re.match(r'\s*[=:\u2013\u2014-]\s*' + f, after, re.I)
                or (re.fullmatch(header + f + r'\s+', before, re.I | re.S)
                    and re.fullmatch(r'\s*(?:\([^()]*\))?[\s.]*', after))
                or (re.fullmatch(header, before, re.I | re.S) and re.fullmatch(r'\s+' + f + r'[\s.]*', after, re.I)))


def _around(block, start, end, previous, following):
    """Text before and after the span; a span that fills a table cell sees the neighbouring cells instead."""
    before, after = block['text'][:start], block['text'][end:]
    if block.get('region') == 'table' and not before.strip() and not after.strip():
        cell = lambda b: b['text'].strip() if b and b.get('region') == 'table' else ''
        return cell(previous) + ' ', ' ' + cell(following), True
    return before, after, False


def _cells(before, after, form):
    f = _whole(form)
    return bool(re.fullmatch(f, before.strip(), re.I) or re.fullmatch(f, after.strip(), re.I))


def _dropped(text, new, normalized):
    """'preserve' or 'unresolved' when replacing a whole "Name (ABBR)" or "ABBR (Name)" loses the name, else None."""
    found = re.search(r'([^()]+?)\s*\(([^()]+)\)', text)
    if not found or _short(found[1]) == _short(found[2]):
        return None
    abbr = found[1] if _short(found[1]) else found[2]
    after = normalized.get(abbr.casefold(), (abbr, abbr))[1]
    twice = re.search(r'(?<!\w)([\w-]+)\s*\(\1\)', new)
    if twice or ('(' not in new and re.search(_whole(after), new)):
        return 'preserve' if re.search(_whole(abbr), new) else 'unresolved'
    return None


def keep_definitions(project, items, normalized):
    """Change the affected proposals in place; other rows, and rows already preserved, are left alone."""
    places = {b['id']: (b, blocks[i - 1] if i else None, blocks[i + 1] if i + 1 < len(blocks) else None)
              for blocks in (d['blocks'] for d in project['documents']) for i, b in enumerate(blocks)}
    for item in items:
        if item['proposal'] == 'preserve' or not item['editable']:
            continue
        text, new = item['text'], item['new']
        if ARTICLE.match(text) and ARTICLE.match(new):  # the span may include the article ("a Serious ..." -> "an SAE")
            new = ARTICLE.sub('', new)
        before, after, cells = _around(places[item['block_id']][0], item['start'], item['end'],
                                       *places[item['block_id']][1:])
        near = _cells if cells else _beside
        outcome = _dropped(text, new, normalized)
        if outcome is None and near(before, after, new):
            outcome = 'preserve'
        if outcome is None and not _short(text) and any(
                _short(old) and _same(target, new) and near(before, after, old)
                for old, target in normalized.values()):
            outcome = 'unresolved'
        if outcome:
            item.update(proposal=outcome, new=text, reason=KEPT if outcome == 'preserve' else MISSING)
