"""Occurrence-based source retrieval for explanations: where a concept is named, not the whole document.

A definition normally names the term or one of its aliases (abbreviation lists and definition sections
included), so every block containing a name/alias or a linked mention is retrieved. Short blocks also bring
their neighbours because table cells and wrapped lines often split a term from its description.
Known limit: a description that never names the term or any alias is not retrieved."""
import re

SHORT_BLOCK = 200  # Characters; below this a definition is often split across adjacent blocks.
MAX_TARGETS = 6


def form_pattern(forms):
    usable = sorted({f.strip() for f in forms if f and f.strip()}, key=len, reverse=True)
    if not usable:
        return None
    # Word-bounded, case-insensitive: short aliases such as "AE" must not match inside other words.
    return re.compile('|'.join(r'(?<!\w)' + re.escape(f) + r'(?!\w)' for f in usable), re.IGNORECASE)


def concept_blocks(concept, documents, mention_blocks):
    """Ordered (doc_index, block_index) keys of blocks to read for one concept."""
    pattern = form_pattern([concept['name'], *concept.get('aliases', [])])
    keys = set()
    for di, doc in enumerate(documents):
        blocks = doc['blocks']
        for bi, block in enumerate(blocks):
            if block['id'] in mention_blocks or (pattern and pattern.search(block['text'])):
                keys.add((di, bi))
                if len(block['text']) < SHORT_BLOCK:
                    keys.update((di, n) for n in (bi - 1, bi + 1) if 0 <= n < len(blocks))
    return sorted(keys)


def block_ranges(block, budget):
    """Split a long block into overlapping ranges, like discovery chunking; never truncate."""
    text = block['text']
    if len(text) <= budget:
        return [(0, len(text))]
    step, ranges, start = max(1, budget - 300), [], 0
    while True:
        end = min(len(text), start + budget)
        ranges.append((start, end))
        if end == len(text):
            return ranges
        start += step


def source_packets(project, budget, max_ranges):
    """Pack concepts into requests of <=6 targets, <=max_ranges ranges and <=budget characters.

    Returns ([(concepts, ranges)], unsourced_ids). A concept whose own material exceeds one request is
    paged alone and every one of its ranges is still submitted; a concept never named in the selected
    text is returned as unsourced instead of being sent with unrelated material."""
    documents = project['documents']
    by_concept = {}
    for m in project.get('mentions', []):
        by_concept.setdefault(m.get('concept_id'), set()).add(m['block_id'])
    packets, current, current_ranges, unsourced = [], [], {}, []

    def flush():
        nonlocal current, current_ranges
        if current:
            packets.append((current, list(current_ranges.values())))
        current, current_ranges = [], {}

    for concept in project['concepts']:
        ranges = {}
        for di, bi in concept_blocks(concept, documents, by_concept.get(concept['id'], set())):
            doc, block = documents[di], documents[di]['blocks'][bi]
            for start, end in block_ranges(block, budget):
                ranges[(block['id'], start, end)] = {'block_id': block['id'], 'role': doc['role'], 'region': block['region'],
                                                     'start': start, 'end': end, 'text': block['text'][start:end]}
        if not ranges:
            unsourced.append(concept['id'])
            continue
        size = sum(len(r['text']) for r in ranges.values())
        if size > budget or len(ranges) > max_ranges:
            flush()
            page, page_size = [], 0
            for r in ranges.values():
                if page and (page_size + len(r['text']) > budget or len(page) >= max_ranges):
                    packets.append(([concept], page))
                    page, page_size = [], 0
                page.append(r)
                page_size += len(r['text'])
            packets.append(([concept], page))
            continue
        merged = {**current_ranges, **ranges}
        if current and (len(current) >= MAX_TARGETS or len(merged) > max_ranges or
                        sum(len(r['text']) for r in merged.values()) > budget):
            flush()
            merged = dict(ranges)
        current.append(concept)
        current_ranges = merged
    flush()
    return packets, unsourced
