export const projectPath = p => `/projects/${p.id}`;
export const downloadPath = (p, suffix) => '/api' + projectPath(p) + suffix;
// view=1 differs from the address used before PDFs were shown inline: browsers may still hold that download response.
// With an occurrence id the reader receives a temporary copy in which that occurrence is highlighted.
export const sourcePath = (p, docId, occurrence = '') => downloadPath(p, `/documents/${docId}/source?view=1${occurrence && `&occurrence=${encodeURIComponent(occurrence)}`}`);
