import React, {useLayoutEffect, useRef, useState} from 'react';
import {sourcePath} from './paths';
import {pdfAddress} from './sourceView';

// The browser's own PDF reader beside the work area; the original file is only displayed, never changed.
export function SourcePane({project:p,source,onClose}) {
  const address=sourcePath(p,source.doc_id,source.id);
  return <aside className="source-pane" aria-label="Source document">
    <div className="source-pane-bar"><div><strong>{source.role} · PDF page {source.page}</strong><span className="muted">Look for “{source.text}”</span></div>
      <a className="button" href={pdfAddress(address,source.page)} target="_blank" rel="noreferrer">Open in new tab</a><button type="button" onClick={onClose}>Close source</button></div>
    {/* A new key reloads the reader: changing only #page does not move an open PDF. */}
    <iframe key={source.opened} title={`${source.role} original PDF`} src={pdfAddress(address,source.page)}/>
  </aside>;
}

// Opening or closing the pane reflows the list; keep the clicked row where the reviewer was reading it.
export function useSourcePane() {
  const [source,setSource]=useState(null),list=useRef(null),anchor=useRef(null);
  const row=id=>list.current?.querySelector(`[data-occurrence="${id}"]`);
  function remember(id){
    const item=row(id);
    anchor.current=item?{id,list:list.current.getBoundingClientRect().top,row:item.getBoundingClientRect().top}:null;
  }
  useLayoutEffect(()=>{
    const before=anchor.current,item=before&&row(before.id);anchor.current=null;
    if(!item)return;
    const top=()=>list.current.getBoundingClientRect().top;
    list.current.scrollTop+=(item.getBoundingClientRect().top-top())-(before.row-before.list);
    window.scrollBy(0,top()-before.list);
  },[source]);
  return {source,list,
    open:item=>{remember(item.id);setSource({id:item.id,doc_id:item.doc_id,role:item.role,page:item.page,text:item.text,opened:Date.now()});},
    close:()=>{if(source)remember(source.id);setSource(null);}};
}
