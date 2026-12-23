"""The original DOCX with every applied change as a Word tracked change (w:del + w:ins), to accept or reject one by one.

Only the runs of a changed word are split; formatting, other content and unrelated package parts stay as they are.
Accepting all changes gives the clean revised text, rejecting all gives the original text; both are checked on reread.
"""
import copy
import io
import zipfile
from datetime import datetime, timezone

from lxml import etree

from .docx_input import P, T, W, paragraph_text, read_package, segments, xml
from .revision_edits import block_edits

AUTHOR = 'Protocol/SAP terminology agent'
Q = '{' + W + '}'
RUN, PROPERTIES, DELETED, INSERTED, DELETED_TEXT = Q + 'r', Q + 'rPr', Q + 'del', Q + 'ins', Q + 'delText'
SPACE = '{http://www.w3.org/XML/1998/namespace}space'


def _text(node, value):
    node.text = value
    node.set(SPACE, 'preserve')


def _shell(run):
    """An empty run with the same attributes and formatting."""
    shell = etree.Element(RUN, dict(run.attrib), nsmap=run.nsmap)
    properties = run.find(PROPERTIES)
    if properties is not None:
        shell.append(copy.deepcopy(properties))
    return shell


def _isolate(node, start, end):
    """Split the run around characters start:end of its text node; the middle run holds only them (may be empty)."""
    run, text = node.getparent(), node.text or ''
    if run.tag != RUN:
        raise ValueError('DOCX patch does not match a text run.')
    before, middle, after = _shell(run), _shell(run), _shell(run)
    children = [c for c in run if c.tag != PROPERTIES]
    at = children.index(node)
    before.extend(children[:at])
    for target, value in ((before, text[:start]), (middle, text[start:end]), (after, text[end:])):
        if value:
            _text(etree.SubElement(target, T), value)
    after.extend(children[at + 1:])
    parent, position = run.getparent(), run.getparent().index(run)
    parent.remove(run)
    kept = [r for r in (before, middle, after) if r is middle or any(c.tag != PROPERTIES for c in r)]
    for offset, part in enumerate(kept):
        parent.insert(position + offset, part)
    return middle


class _Marks:
    def __init__(self, trees):
        used = [int(v) for tree in trees for v in tree.xpath('//@w:id', namespaces={'w': W}) if v.lstrip('-').isdigit()]
        self.next = max(used, default=0) + 1
        self.date = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

    def wrap(self, tag, run):
        mark = etree.Element(tag, {Q + 'id': str(self.next), Q + 'author': AUTHOR, Q + 'date': self.date}, nsmap=run.nsmap)
        self.next += 1
        parent = run.getparent()
        parent.replace(run, mark)
        mark.append(run)
        return mark


def track(paragraph, start, end, new, marks):
    """Mark characters start:end of the paragraph as deleted and `new` as inserted after them."""
    cursor, affected = 0, []
    for node, text, editable in segments(paragraph):
        a, b = cursor, cursor + len(text)
        cursor = b
        # An insertion joins the first run that ends at or after its position.
        if (a < end and b > start) if end > start else (not affected and editable and a <= start <= b):
            if not editable:
                raise ValueError('DOCX patch crosses a tab or line-break control; review this occurrence manually.')
            affected.append((node, max(0, start - a), min(len(text), end - a)))
    if not affected:
        raise ValueError('DOCX patch does not match a text run.')
    last = formatting = None
    for node, a, b in affected:
        run = _isolate(node, a, b)
        formatting = formatting if formatting is not None else _shell(run)
        if b > a:
            for text in run.iter(T):
                text.tag = DELETED_TEXT
            last = marks.wrap(DELETED, run)
        else:
            last = run
    if new:
        _text(etree.SubElement(formatting, T), new)
        last.addnext(formatting)
        marks.wrap(INSERTED, formatting)
    if end == start:
        last.getparent().remove(last)  # the empty run that only held the insertion point


def rejected_text(paragraph):
    """The paragraph text after rejecting every tracked change."""
    result = []
    for node in paragraph.iter():
        ancestors = list(node.iterancestors())
        if node is paragraph or next((p for p in ancestors if p.tag == P), None) is not paragraph:
            continue
        if any(p.tag == INSERTED for p in ancestors):
            continue
        if node.tag in (T, DELETED_TEXT):
            result.append(node.text or '')
        elif node.tag == Q + 'tab':
            result.append('\t')
        elif node.tag in (Q + 'br', Q + 'cr'):
            result.append('\n')
    return ''.join(result)


def export_tracked(source, content, path, changes):
    """Write the tracked copy; returns the number of tracked replacements."""
    package, by_block, total = read_package(content), {}, 0
    for change in changes:
        by_block.setdefault(change['block_id'], []).append(change)
    changed = [b for b in source['blocks'] if 'part' in b and b['text'] != b['original_text']]
    trees = {name: xml(package[name]) for name in sorted({b['part'] for b in changed})}
    paragraphs = {name: list(tree.iter(P)) for name, tree in trees.items()}
    marks = _Marks(trees.values())
    for block in changed:
        if not block.get('editable', True):
            raise ValueError('This DOCX field/revision region is not editable.')
        paragraph = paragraphs[block['part']][block['paragraph_index']]
        if paragraph_text(paragraph) != block['original_text']:
            raise ValueError('Original DOCX anchor no longer matches.')
        for start, end, new in reversed(block_edits(block, by_block.get(block['id'], []))):
            track(paragraph, start, end, new, marks)
            total += 1
    for name, tree in trees.items():
        package[name] = etree.tostring(tree, xml_declaration=True, encoding='UTF-8', standalone=True)
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as output:
        for name, raw in package.items():
            output.writestr(name, raw)
    reopened = read_package(path.read_bytes())
    reread = {name: list(xml(reopened[name]).iter(P)) for name in {b['part'] for b in source['blocks'] if 'part' in b}}
    for block in (b for b in source['blocks'] if 'part' in b):
        paragraph = reread[block['part']][block['paragraph_index']]
        # Regions with earlier tracked changes or fields are never edited, so only their own text is compared.
        if paragraph_text(paragraph) != block['text'] or (block['text'] != block['original_text'] and rejected_text(paragraph) != block['original_text']):
            raise ValueError('Tracked DOCX failed text verification.')
    if any(reopened[n] != raw for n, raw in read_package(content).items() if n not in trees):
        raise ValueError('Tracked DOCX changed an unrelated part.')
    return total
