// The latest AI meaning check of one export, in plain sentences; null when that export was never checked.
export function auditReport(project, exportId) {
  const audit = (project.semantic_audits || []).filter(a => a.export_id === exportId).at(-1);
  if (!audit) return null;
  const blocks = new Map(project.documents.flatMap(d => d.blocks.map(b => [b.id, {doc: d, page: b.page}])));
  const findings = audit.findings.map(f => {
    const at = blocks.get(f.block_id);
    return {where: at ? `${at.doc.role}${at.doc.format === 'docx' ? '' : ' p' + at.page}:` : '', concern: f.concern, evidence: f.evidence};
  });
  const n = audit.paragraphs, left = audit.left_out || 0;  // checks saved by earlier versions have neither
  const scope = n ? `${n} changed paragraph${n === 1 ? '' : 's'}` : 'the changed paragraphs';
  const lines = [];
  if (findings.length) lines.push(`${findings.length} possible problem${findings.length === 1 ? '' : 's'} in ${scope}. The AI can be wrong or miss some.`);
  else if (!left) lines.push(`No problems found in ${scope}. The AI can miss some.`);
  if (left) lines.push(`${left} finding${left === 1 ? ' was' : 's were'} left out because the quoted text is not in the paragraph. Run the check again to see them.`);
  return {lines, findings};
}
