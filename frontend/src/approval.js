// Mirrors backend revisions.approvable: unresolved means the reviewer decides, so it can be ticked like an update.
// Preserved rows, non-editable sources and occurrences with no replacement cannot be applied.
export const canApprove = i => (i.proposal === 'update' || i.proposal === 'unresolved') && i.editable !== false && i.new !== i.text;

export function lockReason(i) {
  if (i.proposal === 'preserve') return '';
  if (i.editable === false) return 'Cannot be applied here: edit this source region manually.';
  if (i.new === i.text) return 'No replacement for this form; nothing to apply.';
  return '';
}
