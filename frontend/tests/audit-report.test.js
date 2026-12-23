import test from 'node:test';
import assert from 'node:assert/strict';
import {auditReport} from '../src/auditReport.js';

const documents = [{role: 'SAP', format: 'pdf', blocks: [{id: 'b', page: 4}]}, {role: 'Protocol', format: 'docx', blocks: [{id: 'w', page: 1}]}];
const project = (...semantic_audits) => ({documents, semantic_audits});
const finding = {block_id: 'b', concern: 'Population changed.', evidence: 'PPS'};

test('a check is shown with its own export, the latest one per export', () => {
  const p = project({export_id: 'one', findings: [finding], paragraphs: 3}, {export_id: 'one', findings: [], paragraphs: 3}, {export_id: 'two', findings: [finding, {...finding, block_id: 'w'}], paragraphs: 1});
  assert.deepEqual(auditReport(p, 'one').lines, ['No problems found in 3 changed paragraphs. The AI can miss some.']);
  const two = auditReport(p, 'two');
  assert.deepEqual(two.lines, ['2 possible problems in 1 changed paragraph. The AI can be wrong or miss some.']);
  assert.deepEqual(two.findings.map(f => f.where), ['SAP p4:', 'Protocol:']);
  assert.equal(auditReport(p, 'three'), null);
});

test('a left-out finding is never reported as no problems', () => {
  const lines = auditReport(project({export_id: 'one', findings: [], paragraphs: 3, left_out: 1}), 'one').lines;
  assert.equal(lines.length, 1);
  assert.match(lines[0], /^1 finding was left out/);
});

test('checks saved before the paragraph count still read well', () => {
  assert.deepEqual(auditReport(project({export_id: 'one', findings: []}), 'one').lines, ['No problems found in the changed paragraphs. The AI can miss some.']);
});
