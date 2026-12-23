// One line per exported document; exports saved by earlier versions reconstructed PDFs as Word and have no format.
export function exportSummary(check) {
  if (check.not_written) return `${check.role}: not exported. ${check.not_written.replace(/\.$/, '')}`;
  if (check.format === 'pdf') return `${check.role}: ${check.suggestions} suggested changes as PDF comments`
    + (check.marked_whole_block ? `, ${check.marked_whole_block} on a whole block` : '') + (check.page_notes ? `, ${check.page_notes} as page notes` : '');
  if (check.tracked_changes !== undefined) return `${check.role}: ${check.tracked_changes} tracked changes, clean copy reread ${check.blocks_reread}/${check.blocks_expected}`;
  return `${check.role}: text reread ${check.blocks_reread}/${check.blocks_expected}`;
}
