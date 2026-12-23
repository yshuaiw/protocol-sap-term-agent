"""Program corrections of proposed replacements, from the request's own wording (2.0, after P01-R11 and P01-R03).

Singular: "Rename AEs of interest to adverse events of special interest" also renames "AE of interest", but the model
sometimes maps it to the plural too ("an adverse events of special interest"). The old form is singular when adding "s"
to one of its words gives a form that the request or another mapping replaces by the same new name. The new name is made
singular only when exactly one of its words is a regular plural; otherwise the mapping stays as proposed.

Abbreviation position: the new abbreviation stands after the whole new name, as in the request ("adverse events of
special interest (AESI)"), not inside it ("adverse events (AESIs) of special interest"), and an old "Name (ABBR)"
keeps that order ("Early Treatment Discontinuation Visit (ETDV)", not "ETDV (Early ...)").

Context words: a registered form may hold words around the renamed name ("Reaching ESRD"). The request does not write
them, so its capitals do not cover them: they are stored lowercase and take the case of each occurrence.
"""
import re

# events, arms, toxicities; not "loss", "status", "analysis"
PLURAL = re.compile(r'[^\W\d_]{2,}(?<![suix])s\b')
IRREGULAR = re.compile(r'(ss|x|ch|sh|ys|us)es$', re.I)  # analyses, statuses: left as proposed


def _singular(word):
    return word[:-3] + 'y' if word.lower().endswith('ies') else word[:-1]


def _written(form, text):
    return re.search(r'(?<![\w-])' + re.escape(form) + r'(?![\w-])', text, re.I) is not None


def _plurals(form):
    return [form[:w.end()] + 's' + form[w.end():] for w in re.finditer(r'[\w-]*[^\W\d_]\b', form) if w.group()[-1] not in 'sS']


def singular_replacements(mappings, request):
    out = []
    for m in mappings:
        old, new = m['old'], m['new']
        same = {o['old'].casefold() for o in mappings if o['new'].casefold() == new.casefold()}
        plural = not _written(old, request) and any(
            p.casefold() in same or (_written(p, request) and _written(new, request)) for p in _plurals(old))
        words = list(PLURAL.finditer(new))
        if plural and len(words) == 1 and not IRREGULAR.search(words[0].group()):
            start, end = words[0].span()
            out.append({**m, 'new': new[:start] + _singular(words[0].group()) + new[end:]})
        else:
            out.append(m)
    return out


def _key(text):
    """Words without case or a plural s, to compare a name with the request's singular or plural of it."""
    return ' '.join(w.casefold().rstrip('s') for w in re.findall(r"[\w-]+", text))


def _abbreviation(text):
    return len(text.split()) == 1 and len(re.findall(r'[A-Z]', text)) >= 2


def abbreviation_position(mappings, request):
    out = []
    for m in mappings:
        new = m['new']
        old, whole = (re.fullmatch(r'([^()]+?)\s*\(([^()]+)\)', t.strip()) for t in (m['old'], new))
        inside = re.fullmatch(r'([^()]+?)\s*\(([^()\s]+)\)\s+([^()]+)', new.strip())
        if old and whole and _abbreviation(old[2]) and not _abbreviation(old[1]) \
                and _abbreviation(whole[1]) and len(whole[2].split()) > 1:
            new = f'{whole[2]} ({whole[1]})'
        elif inside and _abbreviation(inside[2]):
            name = f'{inside[1]} {inside[3]}'
            for abbr in dict.fromkeys([inside[2], inside[2].removesuffix('s')]):
                before = request.split(f'({abbr})')[0] if f'({abbr})' in request else ''
                if before and f' {_key(before)}'.endswith(f' {_key(name)}'):
                    new = f'{name} ({abbr})'
                    break
        out.append({**m, 'new': new})
    return out


WORD = re.compile(r"[^\W\d_]+(?:['-][^\W\d_]+)*")


def _shared_ends(old, new):
    """Spans in `new` of the words that both texts share at their start and at their end."""
    before, after = list(WORD.finditer(old)), list(WORD.finditer(new))
    spans = []
    for direction in (1, -1):
        for a, b in zip(before[::direction], after[::direction]):
            if a.group().casefold() != b.group().casefold():
                break
            spans.append((a.span(), b.span()))
    return spans


def context_words(mappings, request):
    out = []
    for m in mappings:
        new = m['new']
        for _, (start, end) in _shared_ends(m['old'], new):
            word = new[start:end]
            if word[1:].islower() and not _written(word, request):
                new = new[:start] + word.lower() + new[end:]
        # Without a capitalized name beside them ("Reaching ESKD") the usual occurrence case applies.
        out.append({**m, 'new': new} if re.search(r'\b[A-Z][a-z]', new) else m)
    return out


def context_words_case(occurrence, new):
    """`new` with its lowercase context words spelled as in the occurrence ("Reaching" at the start of a list item)."""
    for (a, b), (start, end) in _shared_ends(occurrence, new):
        if new[start:end].islower():
            new = new[:start] + occurrence[a:b] + new[end:]
    return new


def corrected(mappings, request):
    return context_words(singular_replacements(abbreviation_position(mappings, request), request), request)
