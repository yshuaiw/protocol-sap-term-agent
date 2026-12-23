import React, {useEffect, useState} from 'react';
import {api} from './api';
import {projectPath, downloadPath, sourcePath} from './paths';
import {regionLabel, sourceSlice} from './sourceText';
import {canApprove, lockReason} from './approval';
import {exportSummary} from './exportSummary';
import {auditReport} from './auditReport';
import {opensInReader} from './sourceView';
import {SourcePane, useSourcePane} from './SourcePane';
const count = (list, key) => list.filter(x => x.proposal === key).length;
const OUTCOME = {proposed: 'Proposed naming mappings; not approved.', flagged: 'Possible meaning/design change; review separately.',
  failed: 'No usable naming mappings; choose the concept and forms below.'};
// Interpretations saved before outcomes were recorded have no status.
const outcome = i => i && {...i, status: i.status || (i.semantic_risk ? 'flagged' : 'proposed'), mappings: i.mappings || []};

export function Review({project:p,run,busy,initialConcept}) {
  const [cid,setCid]=useState(p.concepts.some(c=>c.id===initialConcept)?initialConcept:p.concepts[0]?.id||''),[mappings,setMappings]=useState({});
  const [approved,setApproved]=useState([]),[ack,setAck]=useState(false),[filter,setFilter]=useState('all');
  const [requestText,setRequestText]=useState('');
  const {source,list,open,close}=useSourcePane();
  const concept=p.concepts.find(c=>c.id===cid);
  const interpretation=outcome(p.last_interpretation);
  const plan=p.plans.at(-1),active=plan&&!plan.applied&&plan.base_revision===p.revision;
  const fromRequest=interpretation?.status==='proposed'&&interpretation.concept_id===cid;

  // The agent's proposal is the default batch: every proposed update starts selected; untick rejections.
  const updateIds=plan?plan.items.filter(i=>i.proposal==='update').map(i=>i.id):[];
  useEffect(()=>{setApproved(active?updateIds:[]);setAck(false);},[plan?.id]);
  async function generate(e){e.preventDefault();await run(()=>api(projectPath(p)+'/plans','POST',{
    revision:p.revision,concept_id:cid,mappings:Object.fromEntries(Object.entries(mappings).filter(([,v])=>v.trim())),
    // The interpreted request travels with its own concept: the AI review applies the scope it states.
    ...(fromRequest?{request:interpretation.request||'',scope:interpretation.document_scope||'both'}:{})
  }),'Preview saved. All proposed updates are selected; untick any you reject, then approve the batch.');}
  // Apply only patches the text; export later writes every applied rename together.
  async function apply(){await run(()=>api(projectPath(p)+`/plans/${plan.id}/apply`,'POST',{
    revision:p.revision,approved_ids:approved,export:false
  }),'Approved changes applied. Plan further renames, then export all applied changes together.');setApproved([]);}
  const applied=p.change_log||[],exported=p.exports.at(-1)?.verification.approved_changes.length||0;
  const pending=Math.max(applied.length-exported,0),renames=new Set(applied.map(c=>c.plan_id)).size;
  async function exportAll(){await run(()=>api(projectPath(p)+'/exports','POST',{revision:p.revision,coverage_acknowledged:ack}),
    'Both documents exported with every applied change and checked. Download the verification report with them.');setAck(false);}
  const items=plan?.items.filter(i=>filter==='all'||i.proposal===filter)||[];
  return <div className={source?'review-split':undefined}><div className="review-main"><div className="section-header"><div><h1>Replacement review</h1><p className="muted">Proposed updates start selected. Unresolved rows are your decision: check the source and tick the ones to apply. One approval applies the selected batch.</p></div></div>
    {!p.concepts.length&&<div className="callout">Generate and review the AI register before planning a replacement.</div>}
    <section className="replacement-form"><label>Optional natural-language naming request<textarea value={requestText} onChange={e=>setRequestText(e.target.value)} maxLength={3000}/></label><button disabled={busy||!requestText.trim()||!p.concepts.length} onClick={()=>run(()=>api(projectPath(p)+'/ai/interpret','POST',{revision:p.revision,text:requestText}),'AI request interpretation saved for your review.')}>Interpret request with AI</button>
    {interpretation&&<div><p>{interpretation.reason}</p><p>{OUTCOME[interpretation.status]}</p>{['Protocol','SAP'].includes(interpretation.document_scope)&&<p className="muted">The request limits the rename to the {interpretation.document_scope}; occurrences in the other document are preserved.</p>}{interpretation.mappings.length>0&&<pre>{interpretation.mappings.map(m=>m.old+' → '+m.new).join('\n')}</pre>}{interpretation.registered_forms?.length>0&&<p className="muted">Registered from your request (found in the documents): {interpretation.registered_forms.map(r=>`${r.form} → ${p.concepts.find(c=>c.id===r.concept_id)?.name||r.concept_id}${r.new_concept?' (new concept)':''}, ${r.occurrences} occurrences`).join('; ')}</p>}{interpretation.dropped_mappings?.length>0&&<p className="muted">Left out, not registered for this concept: {interpretation.dropped_mappings.map(m=>m.old).join(', ')}</p>}<button disabled={busy||interpretation.status!=='proposed'||!interpretation.mappings.length} onClick={()=>{setCid(interpretation.concept_id);setMappings(Object.fromEntries(interpretation.mappings.map(m=>[m.old,m.new])));}}>Use proposed mappings</button></div>}</section>
    <form className="replacement-form" onSubmit={generate}><label>Concept<select aria-label="Concept" value={cid} onChange={e=>{setCid(e.target.value);setMappings({});}}>{p.concepts.map(c=><option key={c.id} value={c.id}>{c.name} · {c.confirmed?'confirmed':'unconfirmed'}</option>)}</select></label>{concept&&<div className="mapping-grid">{[...new Set([concept.name,...concept.aliases])].map(form=><label key={form}>Replace “{form}” with<input value={mappings[form]||''} placeholder="Leave blank to preserve this form" onChange={e=>setMappings({...mappings,[form]:e.target.value})} maxLength={200}/></label>)}</div>}<button className="primary" disabled={busy||!Object.values(mappings).some(x=>x.trim())}>Generate preview</button></form>
    {plan&&<><div className="section-header"><h2>Proposed occurrences</h2><span className="muted">{count(plan.items,'update')} updates · {count(plan.items,'preserve')} preserved · {count(plan.items,'unresolved')} unresolved</span></div>{!active&&<div className="callout">{plan.applied?'This preview has been applied. Generate a new preview for further changes.':'This preview is stale after a project change. Regenerate before approval.'}</div>}
      {active&&<div className="actions"><button type="button" disabled={busy} onClick={()=>setApproved(updateIds)}>Select all {updateIds.length} updates</button><button type="button" disabled={busy||!approved.length} onClick={()=>setApproved([])}>Clear selection</button></div>}
      {plan.image_reports?.length>0&&<div className="callout"><strong>Image text with an old name (not edited)</strong><p>Update these images in the source document yourself; the text was read by the model and may be imperfect.</p><ul>{plan.image_reports.map((r,n)=><li key={n}>{r.role} · {r.page?'p'+r.page:r.source}: {r.forms.join(', ')} in “{r.text.length>160?r.text.slice(0,160)+'…':r.text}”</li>)}</ul></div>}
      <label className="filter-label">Show<select value={filter} onChange={e=>setFilter(e.target.value)}>{['all','update','preserve','unresolved'].map(x=><option key={x}>{x}</option>)}</select></label>
      <div className="proposal-list" ref={list}>{items.map(i=><article key={i.id} data-occurrence={i.id} className={source?.id===i.id?'proposal viewing':'proposal'}><div className="proposal-check"><input type="checkbox" aria-label={`Approve ${i.role} page ${i.page} occurrence ${i.id}`} disabled={!active||!canApprove(i)||busy} checked={approved.includes(i.id)} onChange={e=>setApproved(e.target.checked?[...approved,i.id]:approved.filter(x=>x!==i.id))}/></div><div><div className="occurrence-meta"><strong>{i.role} · {p.documents.find(d=>d.id===i.doc_id)?.format==='docx'?'DOCX':'PDF p'+i.page} · {regionLabel(i.region)}</strong><span className={'status '+i.proposal}>{i.proposal}</span>{opensInReader(p.documents.find(d=>d.id===i.doc_id))?<button type="button" className="link-button" onClick={()=>open(i)}>View source</button>:<a href={sourcePath(p,i.doc_id)}>Download source</a>}</div><p>{sourceSlice(i.context,0,i.start)}<mark>{i.text}</mark>{sourceSlice(i.context,i.end)}</p>{canApprove(i)&&<p className="diff"><del>{i.text}</del><span> → </span><ins>{i.new}</ins></p>}<p className="muted">{i.reason}</p>{i.proposal==='unresolved'&&<p className="muted">{lockReason(i)||'Not selected by default; ticking it applies this change as a reviewer override.'}</p>}</div></article>)}</div>
      {active&&<div className="approval-bar"><span className="muted">Applying changes the project text only; export when every rename is done.</span><button className="primary" disabled={busy||!approved.length} onClick={apply}>Apply {approved.length} approved changes</button></div>}
    </>}
    {applied.length>0&&<div className="approval-bar export-bar"><div><strong>{pending?`${pending} applied changes not exported yet`:'Every applied change is in the latest export'}</strong><span className="muted"> · {applied.length} changes from {renames} renames since import</span></div><label className="checkbox"><input type="checkbox" checked={ack} onChange={e=>setAck(e.target.checked)}/>I reviewed coverage limits. A PDF is exported with the changes as comments on the original pages; a DOCX as a tracked-changes copy and a clean copy. Originals remain unchanged. Image text and complex tables require source review.</label><button className="primary" disabled={busy||!ack} onClick={exportAll}>Export all applied changes</button></div>}
    {p.exports.length>0&&<div className="export-panel"><h2>Verified exports</h2>{p.exports.slice().reverse().map((x,i)=><div className="export-row" key={x.id}><button disabled={busy} onClick={()=>run(()=>api(projectPath(p)+'/ai/audit','POST',{revision:p.revision,export_id:x.id}),'AI meaning check saved with its export.')}>Ask AI to review meaning</button><strong>{i===0?'Latest export':`Export ${p.exports.length-i}`} · {x.verification.approved_changes.length} approved changes{x.plans?` from ${x.plans} renames`:''}</strong><div className="actions">{x.files.map(file=><a key={file} className="button" href={downloadPath(p,`/exports/${x.id}/${file}`)}>{file}</a>)}</div><p className="muted">{x.verification.documents.map(exportSummary).join(' · ')}. Semantic correctness and visual fidelity require review.</p><Audit report={auditReport(p,x.id)}/></div>)}</div>}
  </div>{source&&<SourcePane project={p} source={source} onClose={close}/>}</div>;
}

function Audit({report}) {
  if(!report)return null;
  return <div className="callout audit-report"><strong>AI meaning check of this export</strong>
    {report.lines.map((line,i)=><p key={i}>{line}</p>)}
    {report.findings.length>0&&<ul>{report.findings.map((f,i)=><li key={i}><strong>{f.where}</strong> {f.concern}<blockquote>{f.evidence}</blockquote></li>)}</ul>}
  </div>;
}
