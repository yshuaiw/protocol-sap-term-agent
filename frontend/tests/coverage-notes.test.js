import test from 'node:test';
import assert from 'node:assert/strict';
import {coverageNotice, pageIssues} from '../src/coverageNotes.js';
import {offeredMode} from '../src/processingMode.js';

const scan = {page: 2, issues: ['No extractable text; blank, scanned or image-only page. OCR required for text editing.', '1 image(s); text inside images is not editable or indexed.']};
const figure = {page: 3, issues: ['2 image(s); text inside images is not editable or indexed.', 'Unmapped glyphs detected; inspect source before editing.']};
const doc = {format: 'pdf', coverage_notice: 'Scanned. No OCR; no complete terminology recall claim.', blocks: [], image_text: []};

test('import notes stand until the visual model has read the page', () => {
  assert.deepEqual(pageIssues(doc, scan), scan.issues);
  assert.deepEqual(pageIssues(doc, figure), figure.issues);
  assert.equal(coverageNotice(doc), doc.coverage_notice);
});

test('a read page says what was read and what still needs checking', () => {
  const read = {...doc, blocks: [{page: 2, evidence_kind: 'visual_transcription'}], image_text: [{page: 3}]};
  assert.deepEqual(pageIssues(read, scan), ['Scanned page: the visual model read 1 passage; check against the original.', '1 image(s); their text was read by the visual model.']);
  assert.deepEqual(pageIssues(read, figure), ['2 image(s); their text was read for rename reports only and is not edited.', figure.issues[1]]);
  assert.equal(coverageNotice(read), 'Scanned. Scanned pages were read by the visual model, not verified; no complete terminology recall claim.');
});

test('a saved original-PDF setting is shown as page images', () => {
  assert.deepEqual(['native', 'vision', 'text'].map(offeredMode), ['vision', 'vision', 'text']);
});
