"""Applied renames as edits of the original text, so each comment or tracked change is one replacement.

The change log keeps where every approved replacement was made in the text of that moment. Replaying it gives the
position in the original text even after several renames; a text the log does not reproduce (projects saved before the
log kept positions) falls back to a word comparison.
"""
import difflib
import re


def _replay(original, changes):
    pieces = [[0, len(original), original, False]]  # original start, original end, current text, changed
    for change in changes:
        start, end = change['start'], change['start'] + len(change['old'])
        if start < 0 or ''.join(p[2] for p in pieces)[start:end] != change['old']:
            return None
        result, cursor, merged = [], 0, None
        for a, b, text, changed in pieces:
            low, high = max(start - cursor, 0), min(end - cursor, len(text))
            cursor += len(text)
            if low >= high:
                result.append([a, b, text, changed])
                continue
            # An untouched piece is cut at the edges; an earlier replacement is absorbed whole.
            head, tail = text[:low], text[high:]
            if not changed:
                if head:
                    result.append([a, a + low, head, False])
                a, b = a + low, a + high
            if merged is None:
                merged = [a, b, (head if changed else '') + change['new'], True]
                result.append(merged)
            merged[1] = b
            if changed:
                merged[2] += tail
            elif tail:
                result.append([b, b + len(tail), tail, False])
        pieces = result
    return pieces


def _compare(original, text):
    before, after = (re.findall(r'\w[\w-]*|\s+|[^\w\s]', t) for t in (original, text))
    offsets = [0]
    for token in before:
        offsets.append(offsets[-1] + len(token))
    edits = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        # Changed words separated only by a space are one edit.
        if edits and not original[edits[-1][1]:offsets[i1]].strip():
            edits[-1][2] += original[edits[-1][1]:offsets[i1]] + ''.join(after[j1:j2])
            edits[-1][1] = offsets[i2]
        else:
            edits.append([offsets[i1], offsets[i2], ''.join(after[j1:j2])])
    return edits


def block_edits(block, changes):
    """[(start, end, new)] in the block's original text, in order; `changes`: its change-log entries as applied."""
    original, text = block.get('original_text', block['text']), block['text']
    pieces = _replay(original, changes) if all('start' in c for c in changes) else None
    if pieces is None or ''.join(p[2] for p in pieces) != text:
        edits = _compare(original, text)
    else:
        edits = [p[:3] for p in pieces if p[3]]
    edits = [tuple(e) for e in edits if original[e[0]:e[1]] != e[2]]
    rebuilt = original
    for start, end, new in reversed(edits):
        rebuilt = rebuilt[:start] + new + rebuilt[end:]
    if rebuilt != text:
        raise ValueError('Applied changes do not reproduce the current text; nothing was exported.')
    return edits
