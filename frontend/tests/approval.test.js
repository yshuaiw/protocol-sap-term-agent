import test from 'node:test';
import assert from 'node:assert/strict';
import {canApprove, lockReason} from '../src/approval.js';

const row = (proposal, extra = {}) => ({proposal, text: 'Cmax', new: 'Rmax', ...extra});

test('updates and unresolved rows with a replacement can be ticked', () => {
  assert.equal(canApprove(row('update')), true);
  assert.equal(canApprove(row('unresolved')), true);
  assert.equal(canApprove(row('unresolved', {editable: true})), true);
});

test('preserved rows, non-editable sources and rows without a replacement stay locked', () => {
  assert.equal(canApprove(row('preserve')), false);
  assert.equal(canApprove(row('unresolved', {editable: false})), false);
  assert.equal(canApprove(row('unresolved', {new: 'Cmax'})), false);
  assert.match(lockReason(row('unresolved', {editable: false})), /manually/);
  assert.match(lockReason(row('unresolved', {new: 'Cmax'})), /No replacement/);
  assert.equal(lockReason(row('preserve')), '');
});
