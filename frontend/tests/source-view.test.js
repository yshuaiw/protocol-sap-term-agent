import test from 'node:test';
import assert from 'node:assert/strict';
import {opensInReader, pdfAddress} from '../src/sourceView.js';
import {sourcePath} from '../src/paths.js';

test('the reader opens the original at the page of the occurrence', () => {
  assert.equal(pdfAddress(sourcePath({id: 'p'}, 'd'), 12), '/api/projects/p/documents/d/source?view=1#page=12&view=FitH&navpanes=0');
});

test('an occurrence id asks for the highlighted copy', () => {
  assert.equal(sourcePath({id: 'p'}, 'd', 'a&b'), '/api/projects/p/documents/d/source?view=1&occurrence=a%26b');
});

test('only PDF originals open in the reader; projects saved before DOCX input have no format', () => {
  assert.equal(opensInReader({format: 'pdf'}), true);
  assert.equal(opensInReader({}), true);
  assert.equal(opensInReader({format: 'docx'}), false);
  assert.equal(opensInReader(undefined), false);
});
