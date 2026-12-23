"""Spellings that swap an abbreviation and its full name inside a longer name (2.0, after P01-R11).

"AE of interest" is also written "Adverse events of interest" and "adverse events (AEs) of interest". Discovery reports
the inner "Adverse event" as its own concept, so the longer name was never linked. The register already pairs AE with
"adverse event"; each registered name containing one of them is searched with the other. No model call is made.

- A pair is an abbreviation-like single word and a longer name (at most MAX_WORDS words) of one confirmed concept, each
  registered by that concept only.
- A swapped spelling becomes an alias only when the documents contain it and no concept registers it.
- Its occurrences are indexed by the registry rescan under the usual status rules; existing mentions are not changed.
"""
import re

from ..registry import rescan
from .completion import case_sensitive, pattern

MAX_WORDS = 6


def _names(concept):
    return list(dict.fromkeys([concept['name'], *concept['aliases']]))


def abbreviation_pairs(concepts):
    """[(abbreviation, full name, concept id)] stated by the register."""
    owners = {}
    for concept in concepts:
        for form in _names(concept):
            owners.setdefault(form.casefold(), set()).add(concept['id'])
    pairs = []
    for concept in concepts:
        if not concept.get('confirmed'):
            continue
        forms = [f for f in _names(concept) if len(owners[f.casefold()]) == 1]
        short = [f for f in forms if len(f.split()) == 1 and case_sensitive(f) and f[-1:] != 's']
        full = [f for f in forms if 1 < len(f.split()) <= MAX_WORDS and '(' not in f]
        pairs += [(a, b, concept['id']) for a in short for b in full]
    return pairs


def swapped(form, abbreviation, full):
    """The form with the abbreviation written out, or the full name abbreviated, in singular and plural."""
    out = []
    for old, new, flags in ((abbreviation, full, 0), (full, abbreviation, re.I)):
        found = re.search(r'(?<![\w-])' + re.escape(old) + r's?(?![\w-])', form, flags)
        if not found or found.group() == form or (new == abbreviation and '(' in form):
            continue
        for s in ('', 's'):
            before, after = form[:found.start()] + new + s, form[found.end():]
            out.append(before + after)
            if new == full:
                out.append(f'{before} ({abbreviation}{s}){after}')
    return out


def add_spelled_forms(project):
    """Register the swapped spellings the documents use; returns [{concept_id, form, from}]."""
    concepts = project['concepts']
    pairs = abbreviation_pairs(concepts)
    known = {f.casefold() for c in concepts for f in _names(c)}
    texts = [b['text'] for d in project['documents'] for b in d['blocks']]
    added = []
    for concept in concepts:
        if not concept.get('confirmed'):
            continue
        for form in _names(concept):
            for abbreviation, full, owner in pairs:
                if owner == concept['id']:
                    continue
                for spelling in swapped(form, abbreviation, full):
                    if spelling.casefold() in known:
                        continue
                    regex = pattern(spelling)
                    if any(regex.search(t) for t in texts):
                        known.add(spelling.casefold())
                        concept['aliases'].append(spelling)
                        added.append({'concept_id': concept['id'], 'form': spelling, 'from': form})
    if added:
        rescan(project, {a['concept_id'] for a in added})
    return added
