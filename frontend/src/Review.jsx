import React, {useEffect, useState} from 'react';
import {api} from './api';
import {projectPath, downloadPath} from './paths';
import {regionLabel, sourceSlice} from './sourceText';
import {canApprove, lockReason} from './approval';
const count = (list, key) => list.filter(x => x.proposal === key).length;
const OUTCOME = {proposed: 'Proposed naming mappings; not approved.', flagged: 'Possible meaning/design change; review separately.',
  failed: 'No usable naming mappings; choose the concept and forms below.'};
// Interpretations saved before outcomes were recorded have no status.
const outcome = i => i && {...i, status: i.status || (i.semantic_risk ? 'flagged' : 'proposed'), mappings: i.mappings || []};

export function Review({project:p,run,busy,initialConcept}) {
  const [cid,setCid]=useState(p.concepts.some(c=>c.id===initialConcept)?initialConcept:p.concepts[0]?.id||''),[mappings,setMappings]=useState({});
  const [approved,setApproved]=useState([]),[ack,setAck]=useState(false),[filter,setFilter]=useState('all');
  const [mode,setMode]=useState('ai'),[requestText,setRequestText]=useState('');
  const concept=p.concepts.find(c=>c.id===cid);
  const interpretation=outcome(p.last_interpretation);
  const plan=p.plans.at(-1),active=plan&&!plan.applied&&plan.base_revision===p.revision;

  // The agent's proposal is the default batch: every proposed update starts selected; untick rejections.
  const updateIds=plan?plan.items.filter(i=>i.proposal==='update').map(i=>i.id):[];
  useEffect(()=>{setApproved(active?updateIds:[]);setAck(false);},[plan?.id]);
  async function generate(e){e.preventDefault();await run(()=>api(projectPath(p)+'/plans','POST',{
    revision:p.revision,concept_id:cid,mode,mappings:Object.fromEntries(Object.entries(mappings).filter(([,v])=>v.trim()))
  }),'Preview saved. All proposed updates are selected; untick any you reject, then approve the batch.');}
  async function apply(){await run(()=>api(projectPath(p)+`/plans/${plan.id}/apply`,'POST',{
    revision:p.revision,approved_ids:approved,coverage_acknowledged:ack
  }),'Approved changes applied and both Word copies reread. Download the verification report with the documents.');setApproved([]);setAck(false);}
  const items=plan?.items.filter(i=>filter==='all'||i.proposal===filter)||[];
  return <><div className="section-header"><div><h1>Replacement review</h1><p className="muted">Proposed updates start selected. Unresolved rows are your decision: check the source and tick the ones to apply. One approval applies the selected batch.</p></div></div>
    {!p.concepts.length&&<div className="callout">Generate and review the AI register before planning a replacement.</div>}
    <section className="replacement-form"><label>Optional natural-language naming request<textarea value={requestText} onChange={e=>setRequestText(e.target.value)} maxLength={3000}/></label><button disabled={busy||!requestText.trim()||!p.concepts.length} onClick={()=>run(()=>api(projectPath(p)+'/ai/interpret','POST',{revision:p.revision,text:requestText}),'AI request interpretation saved for your review.')}>Interpret request with AI</button>
    {interpretation&&<div><p>{interpretation.reason}</p><p>{OUTCOME[interpretation.status]}</p>{interpretation.mappings.length>0&&<pre>{interpretation.mappings.map(m=>m.old+' → '+m.new).join('\n')}</pre>}{interpretation.dropped_mappings?.length>0&&<p className="muted">Left out, not registered for this concept: {interpretation.dropped_mappings.map(m=>m.old).join(', ')}</p>}<button disabled={busy||interpretation.status!=='proposed'||!interpretation.mappings.length} onClick={()=>{setCid(interpretation.concept_id);setMappings(Object.fromEntries(interpretation.mappings.map(m=>[m.old,m.new])));}}>Use proposed mappings</button></div>}</section>
    <form className="replacement-form" onSubmit={generate}><label>Review engine<select aria-label="Review engine" value={mode} onChange={e=>setMode(e.target.value)}><option value="ai">Configured AI semantic review</option><option value="rules">Explicit rule baseline</option></select></label><label>Concept<select aria-label="Concept" value={cid} onChange={e=>{setCid(e.target.value);setMappings({});}}>{p.concepts.map(c=><option key={c.id} value={c.id}>{c.name} · {c.confirmed?'confirmed':'unconfirmed'}</option>)}</select></label>{concept&&<div className="mapping-grid">{[...new Set([concept.name,...concept.aliases])].map(form=><label key={form}>Replace “{form}” with<input value={mappings[form]||''} placeholder="Leave blank to preserve this form" onChange={e=>setMappings({...mappings,[form]:e.target.value})} maxLength={200}/></label>)}</div>}<button className="primary" disabled={busy||!Object.values(mappings).some(x=>x.trim())}>Generate preview</button></form>
    {plan&&<><div className="section-header"><h2>Proposed occurrences</h2><span className="muted">{count(plan.items,'update')} updates · {count(plan.items,'preserve')} preserved · {count(plan.items,'unresolved')} unresolved</span></div>{!active&&<div className="callout">{plan.applied?'This preview has been applied. Generate a new preview for further changes.':'This preview is stale after a project change. Regenerate before approval.'}</div>}
      {active&&<div className="actions"><button type="button" disabled={busy} onClick={()=>setApproved(updateIds)}>Select all {updateIds.length} updates</button><button type="button" disabled={busy||!approved.length} onClick={()=>setApproved([])}>Clear selection</button></div>}
      <label className="filter-label">Show<select value={filter} onChange={e=>setFilter(e.target.value)}>{['all','update','preserve','unresolved'].map(x=><option key={x}>{x}</option>)}</select></label>
      <div className="proposal-list">{items.map(i=><article key={i.id} className="proposal"><div className="proposal-check"><input type="checkbox" aria-label={`Approve ${i.role} page ${i.page} occurrence ${i.id}`} disabled={!active||!canApprove(i)||busy} checked={approved.includes(i.id)} onChange={e=>setApproved(e.target.checked?[...approved,i.id]:approved.filter(x=>x!==i.id))}/></div><div><div className="occurrence-meta"><strong>{i.role} · {p.documents.find(d=>d.id===i.doc_id)?.format==='docx'?'DOCX':'PDF p'+i.page} · {regionLabel(i.region)}</strong><span className={'status '+i.proposal}>{i.proposal}</span><a href={downloadPath(p,`/documents/${i.doc_id}/source`)+`#page=${i.page}`} target="_blank" rel="noreferrer">View source</a></div><p>{sourceSlice(i.context,0,i.start)}<mark>{i.text}</mark>{sourceSlice(i.context,i.end)}</p>{canApprove(i)&&<p className="diff"><del>{i.text}</del><span> → </span><ins>{i.new}</ins></p>}<p className="muted">{i.reason}</p>{i.proposal==='unresolved'&&<p className="muted">{lockReason(i)||'Not selected by default; ticking it applies this change as a reviewer override.'}</p>}</div></article>)}</div>
      {active&&<div className="approval-bar"><label className="checkbox"><input type="checkbox" checked={ack} onChange={e=>setAck(e.target.checked)}/>I reviewed coverage limits. PDF-to-Word output reconstructs editable text; originals remain separate and unchanged. Image text, complex table semantics and layout require source review.</label><button className="primary" disabled={busy||!ack||!approved.length} onClick={apply}>Apply {approved.length} approved changes & export</button></div>}
    </>}
    {p.semantic_audits?.at(-1)&&<div className="callout"><strong>Latest advisory semantic audit</strong>{p.semantic_audits.at(-1).findings.length?p.semantic_audits.at(-1).findings.map((f,i)=><p key={i}>{f.concern}: {f.evidence}</p>):<p>No concerns returned by the model. This is not proof of semantic correctness.</p>}</div>}
    {p.exports.length>0&&<div className="export-panel"><h2>Text-verified exports</h2>{p.exports.slice().reverse().map((x,i)=><div className="export-row" key={x.id}><button disabled={busy} onClick={()=>run(()=>api(projectPath(p)+'/ai/audit','POST',{revision:p.revision,export_id:x.id}),'Advisory semantic audit saved.')}>Ask AI to review meaning</button><strong>{i===0?'Latest export':`Export ${p.exports.length-i}`} · {x.verification.approved_changes.length} approved changes</strong><div className="actions">{x.files.map(file=><a key={file} className="button" href={downloadPath(p,`/exports/${x.id}/${file}`)}>{file}</a>)}</div><p className="muted">Parsed text reread: {x.verification.documents.map(d=>`${d.role} ${d.blocks_reread}/${d.blocks_expected}`).join(' · ')}. Semantic correctness and visual fidelity require review.</p></div>)}</div>}
  </>;
}
