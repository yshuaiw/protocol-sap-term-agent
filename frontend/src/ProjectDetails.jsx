import React from 'react';
import {api} from './api';
import {projectPath, downloadPath, sourcePath} from './paths';
import {coverageNotice, pageIssues} from './coverageNotes';

export function Coverage({project:p}) {
  return <><h1>Documents and extraction coverage</h1><p className="lead">{p.version_note}</p><div className="callout">Counts measure parsed word coverage, not OCR, semantic completeness or table fidelity. Visual transcriptions require source review. Originals remain separate and unchanged.</div>{p.documents.map(d=><section key={d.id} className="document-section"><div className="section-header"><div><h2>{d.role} · {d.name}</h2><p className="muted">{d.format==='docx'?'Whole DOCX':'PDF pages '+d.start+'–'+d.end} · {d.blocks.length} anchored text blocks</p></div><a className="button" target="_blank" rel="noreferrer" href={sourcePath(p,d.id)}>Open original document</a></div><p>{coverageNotice(d)}</p><table><thead><tr><th>Source unit</th><th>Words represented / extracted</th><th>Detected tables</th><th>Images</th><th>Issues requiring review</th></tr></thead><tbody>{d.pages.map(page=><tr key={page.page}><td>{page.page}</td><td>{page.represented_words} / {page.words}</td><td>{page.tables}</td><td>{page.images}</td><td>{pageIssues(d,page).join(' ')}</td></tr>)}</tbody></table></section>)}</>;
}

export function History({project:p,run,busy}) {
  return <><div className="section-header"><div><h1>History and transfer</h1><p className="muted">Snapshots persist on this computer. Restoring creates a new revision.</p></div><a className="button primary" href={downloadPath(p,'/bundle')}>Export project bundle</a></div><p className="lead">A bundle contains original PDFs, registry edits, previews, reviewer decisions, exports and snapshots. Open it on another computer to continue. API credentials are never included.</p><table><thead><tr><th>Revision</th><th>Saved</th><th>Action</th><th></th></tr></thead><tbody>{p.history.slice().reverse().map(h=><tr key={h.revision}><td>{h.revision}</td><td>{new Date(h.time).toLocaleString()}</td><td>{h.action}</td><td>{h.revision!==p.revision&&<button disabled={busy} onClick={()=>run(()=>api(projectPath(p)+'/restore','POST',{revision:p.revision,snapshot:h.revision}),'Snapshot restored as a new revision. Previews were cleared.')}>Restore revision {h.revision}</button>}</td></tr>)}</tbody></table></>;
}
