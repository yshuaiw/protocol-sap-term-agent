export function rangesValid(selections, info) {
  if(selections.length !== 2)return false;
  for(const s of selections) {
    if(!info[s.file_index] || !Number.isInteger(s.start) || !Number.isInteger(s.end) ||
      s.start < 1 || s.end < s.start || s.end > info[s.file_index].pages)return false;
  }
  const [a,b]=selections;
  return a.file_index !== b.file_index || Math.max(a.start,b.start) > Math.min(a.end,b.end);
}
