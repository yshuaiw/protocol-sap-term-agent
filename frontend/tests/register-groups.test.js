import test from 'node:test';
import assert from 'node:assert/strict';
import {groupConcepts} from '../src/registerGroups.js';

const c = (id, category) => ({id, category});

test('concepts are grouped by the four categories in register order', () => {
  const groups = groupConcepts([c('v1', 'visit'), c('t1', 'treatment'), c('l1', 'label'), c('v2', 'visit')]);
  assert.deepEqual(groups.map(g => [g.key, g.concepts.map(x => x.id)]),
    [['treatment', ['t1']], ['visit', ['v1', 'v2']], ['endpoint', []], ['label', ['l1']]]);
});

test('a concept with an unknown category is kept in a last group', () => {
  const groups = groupConcepts([c('x', 'misc'), c('e', 'endpoint')]);
  assert.deepEqual(groups.at(-1), {key: 'other', title: 'Other categories', concepts: [c('x', 'misc')]});
});
