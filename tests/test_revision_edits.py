"""Applied renames as single edits of the original text, also after several renames; no network."""
import pytest

from backend.revision_edits import block_edits


def entry(text, old, new, start=None):
    return {'old': old, 'new': new, 'start': text.index(old) if start is None else start}


def test_a_renamed_name_is_one_edit_even_when_words_are_shared():
    original = 'At the Study closure visit (SCV) and'
    text = 'At the End of Study Visit (SCV) and'
    log = [entry(original, 'Study closure visit', 'End of Study Visit')]
    assert block_edits({'original_text': original, 'text': text}, log) == [(7, 26, 'End of Study Visit')]


def test_later_renames_are_traced_back_to_the_original_text():
    original = 'Arm A and Arm B; Arm A.'
    log, text = [], original
    for old, new in (('Arm A', 'Group One'), ('Group One', 'G1'), ('Arm B', 'G2')):
        while old in text:
            start = text.rindex(old)
            log.append(entry(text, old, new, start))
            text = text[:start] + new + text[start + len(old):]
    assert text == 'G1 and G2; G1.'
    assert block_edits({'original_text': original, 'text': text}, log) == [(0, 5, 'G1'), (10, 15, 'G2'), (17, 22, 'G1')]


def test_a_rename_that_partly_covers_an_earlier_replacement_joins_it():
    original = 'the SCV date'
    log = [entry(original, 'SCV', 'closure visit'), {'old': 'visit date', 'new': 'day', 'start': 12}]
    assert block_edits({'original_text': original, 'text': 'the closure day'}, log) == [(4, 12, 'closure day')]


def test_a_rename_that_is_undone_leaves_no_edit():
    log = [entry('SCV', 'SCV', 'EOSV'), entry('EOSV', 'EOSV', 'SCV')]
    assert block_edits({'original_text': 'SCV', 'text': 'SCV'}, log) == []


@pytest.mark.parametrize('log', [[], [{'old': 'SCV', 'new': 'EOSV'}], [{'old': 'absent', 'new': 'x', 'start': 0}]])
def test_without_usable_positions_the_words_are_compared(log):
    block = {'original_text': 'the SCV (closure visit) date', 'text': 'the EOSV (end visit) date'}
    assert block_edits(block, log) == [(4, 7, 'EOSV'), (9, 16, 'end')]
