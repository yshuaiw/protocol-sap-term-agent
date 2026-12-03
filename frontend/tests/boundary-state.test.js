import test from 'node:test';
import assert from 'node:assert/strict';
import {rangesValid} from '../src/boundaryState.js';

test('A combined file needs valid nonoverlapping ranges before import',()=>{
  const info=[{pages:95}];
  assert.equal(rangesValid([{file_index:0,start:1,end:95},{file_index:0,start:1,end:95}],info),false);
  assert.equal(rangesValid([{file_index:0,start:1,end:60},{file_index:0,start:61,end:95}],info),true);
  assert.equal(rangesValid([{file_index:0,start:1,end:60},{file_index:0,start:61,end:96}],info),false);
});

test('Independent files can each use their full range',()=>{
  assert.equal(rangesValid([{file_index:0,start:1,end:5},{file_index:1,start:1,end:8}],[{pages:5},{pages:8}]),true);
});
