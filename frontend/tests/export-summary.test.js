import test from 'node:test';
import assert from 'node:assert/strict';
import {exportSummary} from '../src/exportSummary.js';

test('each export kind is described by what it contains', () => {
  assert.equal(exportSummary({role: 'SAP', format: 'pdf', suggestions: 3, marked_whole_block: 0, page_notes: 1}), 'SAP: 3 suggested changes as PDF comments, 1 as page notes');
  assert.equal(exportSummary({role: 'SAP', tracked_changes: 2, blocks_reread: 5, blocks_expected: 5}), 'SAP: 2 tracked changes, clean copy reread 5/5');
  assert.equal(exportSummary({role: 'SAP', blocks_reread: 5, blocks_expected: 5}), 'SAP: text reread 5/5');
  assert.equal(exportSummary({role: 'SAP', format: 'pdf', not_written: 'The PDF is protected.'}), 'SAP: not exported. The PDF is protected');
});
