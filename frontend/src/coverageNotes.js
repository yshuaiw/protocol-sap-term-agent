// Page issues are written at import, before the visual model reads scanned pages and images; say what was read since.
const read = doc => doc.blocks.filter(b => b.evidence_kind === 'visual_transcription');

export function pageIssues(doc, page) {
  if (doc.format === 'docx') return page.issues;
  const passages = read(doc).filter(b => b.page === page.page).length;
  const images = (doc.image_text || []).some(i => i.page === page.page);
  return page.issues.map(issue => {
    if (passages && issue.startsWith('No extractable text')) return `Scanned page: the visual model read ${passages} passage${passages === 1 ? '' : 's'}; check against the original.`;
    const count = issue.match(/^\d+ image\(s\)/)?.[0];
    if (count && passages) return `${count}; their text was read by the visual model.`;
    if (count && images) return `${count}; their text was read for rename reports only and is not edited.`;
    return issue;
  });
}

export function coverageNotice(doc) {
  return read(doc).length ? doc.coverage_notice.replace('No OCR;', 'Scanned pages were read by the visual model, not verified;') : doc.coverage_notice;
}
