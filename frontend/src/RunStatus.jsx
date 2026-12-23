import React, {useEffect, useRef} from 'react';
import {OperationPanel} from './OperationPanel';

// Stays at the top of the window while something runs, so a scrolled page still says why its controls are disabled.
export function RunStatus({running,busy,locked,...panel}) {
  const box=useRef(null);
  useEffect(()=>{
    // Other sticky parts (source reader, page list) start below this bar.
    const root=document.documentElement,set=()=>root.style.setProperty('--run-status',running?box.current.offsetHeight+'px':'0px');
    set();const watch=new ResizeObserver(set);watch.observe(box.current);
    return()=>{watch.disconnect();root.style.removeProperty('--run-status');};
  },[running]);
  return <div ref={box} className={running?'run-status running':'run-status'}>
    <OperationPanel {...panel} locked={locked}/>
    {busy&&<div role="status" className="busy">Working… Large documents may take a few minutes. Editing is paused until this finishes.</div>}
  </div>;
}
