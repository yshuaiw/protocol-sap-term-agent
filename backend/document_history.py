"""Find document-history zones (version history, amendment history, summary of changes) in parsed documents.

Text there describes earlier versions, so a rename leaves it unchanged (annotation rule "document history").
A zone starts at a block whose whole text is such a heading and ends before the next all-capital heading outside
tables ("PROTOCOL SYNOPSIS", "1. STUDY DETAILS"), an appendix heading, a numbered heading under another top-level
number than the zone's first one ("11.1 ..." after "10.2 ..."), or a table-of-contents line; running headers and
footers neither start nor end it. This is a layout heuristic: a history section without such a heading is not found, and a
section that is not followed by an all-capital heading runs to the end of the document.
"""
import re

HEADING = re.compile(r'(?:(?:version|revision|amendment|document|protocol amendment|change) history'
                     r'|summary of (?:changes?|amendments?)|(?:protocol )?amendment summary)', re.I)
LEADER = re.compile(r'\.{5,}|…{2,}')
SKIP = {'header', 'footer'}
NUMBERED = re.compile(r'(\d+)(?:(?:\.\d+)+\.?|\.)\s+[A-Z]')  # "10.1 X", "10. X"; not a date "1 February"
APPENDIX = re.compile(r'appendix\b', re.I)


def _capital_heading(block):
    text = block['text'].strip()
    words = re.findall(r'[^\W\d_]{2,}', text)
    return (block.get('region') not in SKIP | {'table'} and len(words) >= 2 and len(text) <= 80
            and all(w.isupper() for w in words))


def history_blocks(project):
    """Set of block ids inside a document-history zone (heading block included)."""
    found = set()
    for doc in project.get('documents', []):
        inside, top = False, None
        for block in doc['blocks']:
            if block.get('region') in SKIP:
                continue
            text = block['text'].strip().rstrip(':')
            if LEADER.search(text):
                inside = False  # a contents line, also "VERSION HISTORY ........ 2"
                continue
            number = NUMBERED.match(text) if block.get('region') == 'heading' else None
            if HEADING.fullmatch(text):
                inside, top = True, None
            elif inside and (_capital_heading(block) or APPENDIX.match(text) and block.get('region') != 'table'
                             or number and top is not None and number.group(1) != top):
                inside = False
            elif inside and number and top is None:
                top = number.group(1)
            if inside:
                found.add(block['id'])
    return found
