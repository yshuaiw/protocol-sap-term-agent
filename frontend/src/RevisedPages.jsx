import React, {useEffect, useState} from 'react';
import {api} from './api';
import {projectPath, downloadPath} from './paths';

// Applied revisions highlighted on the original PDF pages; the PDF itself is never changed.
export function RevisedPages({project:p}) {
  const [pages,setPages]=useState([]),[current,setCurrent]=useState(null),[marks,setMarks]=useState(null),[error,setError]=useState('');
  useEffect(()=>{api(projectPath(p)+'/revised-pages').then(list=>{setPages(list);setCurrent(c=>list.find(x=>c&&x.doc_id===c.doc_id&&x.page===c.page)||list[0]||null);}).catch(e=>setError(e.message));},[p.id,p.revision]);
  useEffect(()=>{setMarks(null);if(current)api(projectPath(p)+`/documents/${current.doc_id}/pages/${current.page}/marks`).then(setMarks).catch(e=>setError(e.message));},[current?.doc_id,current?.page,p.revision]);
  const docx=p.documents.filter(d=>d.format==='docx').map(d=>d.role);
  const index=current?pages.indexOf(current):-1;
  return <><div className="section-header"><div><h1>Revised pages</h1><p className="muted">Applied changes highlighted on the original PDF pages. The original files stay unchanged; export writes a PDF copy with the changes as comments.</p></div></div>
    {error&&<div className="callout">{error}</div>}
    {docx.length>0&&<p className="muted">{docx.join(' and ')} came from DOCX: see the exported tracked-changes copy instead.</p>}
    {!pages.length?<div className="callout">No applied changes on PDF pages yet. Apply an approved rename in Replacement review.</div>:
    <div className="revised-layout">
      <aside className="page-list" aria-label="Pages with revisions">{pages.map(x=><button key={x.doc_id+x.page} className={x===current?'active':''} onClick={()=>setCurrent(x)}>{x.role} p{x.page}<span className="count">{x.changes}</span></button>)}</aside>
      {current&&<section className="page-view">
        <div className="actions"><button disabled={index<=0} onClick={()=>setCurrent(pages[index-1])}>Previous page</button><strong>{current.role} · PDF page {current.page}</strong><button disabled={index>=pages.length-1} onClick={()=>setCurrent(pages[index+1])}>Next page</button></div>
        <div className="page-canvas"><img alt={`${current.role} page ${current.page}`} src={downloadPath(p,`/documents/${current.doc_id}/pages/${current.page}/image`)}/>
          {marks?.marks.flatMap((m,i)=>m.boxes.map((b,j)=><span key={i+'-'+j} className={'page-mark'+(m.exact?'':' block')} title={`${m.old||'(inserted)'} → ${m.new}`} style={{left:`${b[0]/marks.width*100}%`,top:`${b[1]/marks.height*100}%`,width:`${(b[2]-b[0])/marks.width*100}%`,height:`${(b[3]-b[1])/marks.height*100}%`}}>{j===0&&<em>{i+1}</em>}</span>))}</div>
        {marks&&<ol className="mark-list">{marks.marks.map((m,i)=><li key={i}><p className="diff">{m.old&&<del>{m.old}</del>}<span> → </span><ins>{m.new}</ins></p>{!m.exact&&<p className="muted">Whole block marked: its words could not be matched exactly on the page.</p>}</li>)}</ol>}
      </section>}
    </div>}
  </>;
}
