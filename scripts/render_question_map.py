#!/usr/bin/env python3
"""Render a persistent question graph as a standalone interactive mind map."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def load_graph(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("schema_version") != 2:
        raise ValueError("graph state must use schema version 2")
    if not isinstance(value.get("questions"), list) or not isinstance(
        value.get("relationships"), list
    ):
        raise ValueError("graph state is missing questions or relationships")
    return value


def fragment(graph: dict[str, Any]) -> str:
    payload = json.dumps(graph, ensure_ascii=False).replace("</", "<\\/")
    freshness = graph.get("freshness") if isinstance(graph.get("freshness"), dict) else {}
    captured = int(freshness.get("captured_count", len(graph.get("questions", []))) or 0)
    awaiting = int(freshness.get("awaiting_refinement_count", 0) or 0)
    freshness_text = (
        f"{captured} questions captured · {awaiting} awaiting semantic refinement"
        if awaiting
        else f"{captured} questions captured · semantic refinement current"
    )
    freshness_class = "tqm-freshness" if awaiting else "tqm-freshness current"
    return f'''<div id="thread-question-map" class="tqm-root">
  <div class="tqm-toolbar" aria-label="Question map activity">
    <div>
      <strong class="tqm-title">Conversation question map</strong>
      <div id="tqm-counts" class="tqm-counts"></div>
      <div id="tqm-freshness" class="{freshness_class}" aria-live="polite">{freshness_text}</div>
    </div>
    <div class="tqm-controls" aria-label="Map zoom controls">
      <button type="button" data-zoom="out" aria-label="Zoom out">−</button>
      <button type="button" data-zoom="reset" id="tqm-zoom-label">100%</button>
      <button type="button" data-zoom="in" aria-label="Zoom in">+</button>
      <button type="button" data-zoom="fit">Fit</button>
    </div>
  </div>
  <div class="tqm-guide">
    <span><b class="tqm-status-key pursued"></b> Pursued</span>
    <span><b class="tqm-status-key not-pursued"></b> Not pursued</span>
    <span class="tqm-guide-text">Solid line: question branch · Dashed arrow: cross-branch connection · Select a question to trace its relationships</span>
  </div>
  <div id="tqm-canvas" class="tqm-canvas" role="region" aria-label="Semantic mind map of conversation questions">
    <div id="tqm-stage" class="tqm-stage">
      <svg id="tqm-edges" class="tqm-edges" aria-hidden="true"></svg>
      <div id="tqm-nodes" class="tqm-nodes"></div>
    </div>
  </div>
  <section id="tqm-detail" class="card tqm-detail" aria-live="polite" hidden>
    <div class="tqm-detail-head">
      <span id="tqm-detail-number" class="tqm-question-number"></span>
      <strong id="tqm-detail-label"></strong>
      <span id="tqm-detail-status" class="viz-badge"></span>
    </div>
    <p id="tqm-detail-question" class="tqm-full-question"></p>
    <div class="tqm-detail-grid">
      <div><h3>Conversation so far</h3><p id="tqm-detail-answer" class="text-muted"></p></div>
      <div><h3>How this connects</h3><ul id="tqm-detail-connections" class="tqm-connections"></ul></div>
    </div>
    <button id="tqm-ask" type="button" class="btn btn-primary">Ask or revisit this question</button>
    <textarea id="tqm-copy" class="form-control" aria-label="Question prompt for manual copy" hidden readonly></textarea>
  </section>
</div>
<style>
#thread-question-map {{ color:var(--foreground,#e8edf5); background:var(--background,#111827); font-family:ui-sans-serif,system-ui,-apple-system,sans-serif; width:100%; }}
#thread-question-map .tqm-toolbar {{ display:flex; align-items:center; justify-content:space-between; gap:18px; flex-wrap:wrap; padding:8px 4px 12px; }}
#thread-question-map .tqm-title {{ display:block; font-size:18px; color:var(--foreground,#e8edf5); }}
#thread-question-map .tqm-counts {{ margin-top:4px; color:var(--muted-foreground,#a8b3c4); font-size:13px; }}
#thread-question-map .tqm-freshness {{ margin-top:3px; color:var(--viz-series-3,#facc15); font-size:12px; }}
#thread-question-map .tqm-freshness.current {{ color:var(--viz-series-2,#4ade80); }}
#thread-question-map .tqm-controls {{ display:flex; align-items:center; gap:6px; }}
#thread-question-map .tqm-controls button {{ min-width:34px; height:32px; padding:0 10px; border:1px solid var(--border,#475569); border-radius:8px; background:var(--card,#1f2937); color:var(--foreground,#e8edf5); cursor:pointer; }}
#thread-question-map .tqm-guide {{ display:flex; align-items:center; gap:14px; flex-wrap:wrap; margin-bottom:10px; padding:10px 12px; border:1px solid var(--border,#374151); border-radius:10px; background:color-mix(in srgb,var(--card,#1f2937) 72%,transparent); color:var(--muted-foreground,#b1bdcc); font-size:12px; }}
#thread-question-map .tqm-guide span {{ display:inline-flex; align-items:center; gap:5px; }}
#thread-question-map .tqm-guide-text {{ margin-left:auto; }}
#thread-question-map .tqm-status-key {{ display:inline-block; width:19px; height:12px; border-radius:999px; }}
#thread-question-map .tqm-status-key.pursued {{ background:var(--viz-series-1,#60a5fa); }}
#thread-question-map .tqm-status-key.not-pursued {{ background:#7b8798; }}
#thread-question-map .tqm-canvas {{ position:relative; min-height:620px; max-height:820px; overflow:auto; border:1px solid var(--border,#374151); border-radius:12px; background:color-mix(in srgb,var(--background,#111827) 92%,white); }}
#thread-question-map .tqm-stage {{ position:relative; transform-origin:top left; }}
#thread-question-map .tqm-edges, #thread-question-map .tqm-nodes {{ position:absolute; inset:0; }}
#thread-question-map .tqm-edge {{ fill:none; stroke:var(--border,#718096); stroke-width:2.2; transition:opacity .18s,stroke .18s,stroke-width .18s; }}
#thread-question-map .tqm-edge.cross {{ stroke:var(--muted-foreground,#a7b2c3); stroke-width:1.6; stroke-dasharray:7 6; marker-end:url(#tqm-arrow-cross); opacity:.24; }}
#thread-question-map .tqm-edge.dim {{ opacity:.12; }}
#thread-question-map .tqm-edge.active {{ stroke:var(--viz-series-1,#60a5fa); opacity:1; stroke-width:3; }}
#thread-question-map .tqm-edge-label-group {{ opacity:.18; transition:opacity .18s; }}
#thread-question-map .tqm-edge-label-group.active {{ opacity:1; }}
#thread-question-map .tqm-edge-label-group.dim {{ opacity:.07; }}
#thread-question-map .tqm-edge-label-bg {{ fill:var(--background,#111827); stroke:var(--border,#475569); stroke-width:1; rx:7; }}
#thread-question-map .tqm-edge-label {{ fill:var(--foreground,#e8edf5); font-size:11px; font-weight:600; text-anchor:middle; dominant-baseline:middle; }}
#thread-question-map .tqm-node {{ position:absolute; width:300px; padding:13px 14px; border:1px solid var(--border,#59677a); border-top:4px solid var(--muted-foreground,#94a3b8); border-radius:12px; background:var(--card,#202a38); color:var(--card-foreground,#f8fafc); text-align:left; cursor:pointer; box-sizing:border-box; box-shadow:0 5px 18px rgba(0,0,0,.22); transition:opacity .18s,border-color .18s,transform .18s; overflow:hidden; }}
#thread-question-map .tqm-node[data-pursued="true"] {{ border-top-color:var(--viz-series-1,#60a5fa); background:color-mix(in srgb,var(--card,#202a38) 84%,var(--viz-series-1,#60a5fa)); }}
#thread-question-map .tqm-node[data-pursued="false"] {{ border-color:#687588; border-top-color:#7b8798; background:color-mix(in srgb,var(--background,#111827) 78%,#7b8798); }}
#thread-question-map .tqm-node:hover, #thread-question-map .tqm-node:focus-visible, #thread-question-map .tqm-node.selected {{ border-color:var(--ring,#60a5fa); outline:2px solid color-mix(in srgb,var(--ring,#60a5fa) 45%,transparent); }}
#thread-question-map .tqm-node.current {{ box-shadow:0 0 0 2px var(--foreground,#e8edf5),0 7px 22px rgba(0,0,0,.28); }}
#thread-question-map .tqm-node:hover {{ transform:translateY(-2px); }}
#thread-question-map .tqm-node.dim {{ opacity:.22; }}
#thread-question-map .tqm-node-kicker {{ display:flex; align-items:center; justify-content:space-between; gap:8px; margin-bottom:8px; color:var(--muted-foreground,#aab5c4); font-size:11px; font-weight:700; letter-spacing:.04em; text-transform:uppercase; }}
#thread-question-map .tqm-node-status {{ padding:2px 7px; border-radius:999px; background:color-mix(in srgb,var(--border,#475569) 60%,transparent); text-transform:capitalize; letter-spacing:0; }}
#thread-question-map .tqm-node-question {{ display:block; font-size:14px; line-height:1.38; font-weight:650; overflow-wrap:anywhere; }}
#thread-question-map .tqm-node-topic {{ display:block; margin-top:7px; color:var(--muted-foreground,#a8b3c4); font-size:11.5px; line-height:1.3; }}
#thread-question-map .tqm-detail {{ margin-top:14px; padding:16px; }}
#thread-question-map .tqm-detail-head {{ display:flex; align-items:center; gap:9px; flex-wrap:wrap; }}
#thread-question-map .tqm-question-number {{ padding:3px 7px; border-radius:7px; background:var(--ring,#60a5fa); color:#08111f; font-size:12px; font-weight:800; }}
#thread-question-map .tqm-full-question {{ margin:10px 0 14px; font-size:16px; line-height:1.45; }}
#thread-question-map .tqm-detail-grid {{ display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr); gap:20px; margin-bottom:14px; }}
#thread-question-map .tqm-detail h3 {{ margin:0 0 6px; font-size:12px; color:var(--muted-foreground,#a8b3c4); text-transform:uppercase; letter-spacing:.05em; }}
#thread-question-map .tqm-detail p {{ margin:8px 0; }}
#thread-question-map .tqm-detail textarea {{ width:100%; margin-top:10px; min-height:72px; }}
#thread-question-map .tqm-connections {{ margin:0; padding-left:18px; color:var(--muted-foreground,#c0c9d6); }}
#thread-question-map .tqm-connections li {{ margin:0 0 6px; }}
@media (max-width:700px) {{ #thread-question-map .tqm-detail-grid {{ grid-template-columns:1fr; }} #thread-question-map .tqm-guide-text {{ margin-left:0; flex-basis:100%; }} }}
</style>
<script>
(() => {{
  const root=document.getElementById('thread-question-map');
  const graph={payload};
  const questions=graph.questions||[], relationships=graph.relationships||[];
  const freshness=graph.freshness||{{}};
  const byId=new Map(questions.map(q=>[q.id,q]));
  const ordered=[...questions].sort((a,b)=>(a.sequence||0)-(b.sequence||0));
  const numberById=new Map(ordered.map((q,index)=>[q.id,`Q${{String(index+1).padStart(2,'0')}}`]));
  const currentId=ordered.length?ordered[ordered.length-1].id:null;
  const pursuedIds=new Set();
  questions.forEach(q=>{{ if(q.primary_parent_id&&byId.has(q.primary_parent_id)&&(q.sequence||0)>(byId.get(q.primary_parent_id).sequence||0)) pursuedIds.add(q.primary_parent_id); }});
  relationships.forEach(r=>{{ const from=byId.get(r.from_id),to=byId.get(r.to_id); if(!from||!to) return; pursuedIds.add((from.sequence||0)<=(to.sequence||0)?from.id:to.id); }});
  const nodeWidth=300, columnGap=120, rowGap=34, rootGap=70;
  const wasPursued=q=>pursuedIds.has(q.id);
  const activityText=q=>wasPursued(q)?'Pursued':'Not pursued';
  const relationText={{breaks_down:'breaks into',clarifies:'clarifies',depends_on:'depends on',challenges:'challenges',corrects:'corrects',returns_to:'revisits'}};
  function fullQuestion(q) {{ return String(q.original_text||q.label||'Question').replace(/\\s+/g,' ').trim(); }}
  function visibleQuestion(q) {{ const value=fullQuestion(q); return value.length>165?value.slice(0,162).trimEnd()+'…':value; }}
  function nodeHeight(q) {{ const lines=Math.max(2,Math.min(6,Math.ceil(visibleQuestion(q).length/37))); const topic=(q.label&&q.label!==q.original_text)?24:0; return 58+lines*20+topic; }}
  const children=new Map(questions.map(q=>[q.id,[]]));
  const roots=[];
  questions.forEach(q=>{{ if(q.primary_parent_id&&children.has(q.primary_parent_id)) children.get(q.primary_parent_id).push(q.id); else roots.push(q.id); }});
  children.forEach(list=>list.sort((a,b)=>(byId.get(a).sequence||0)-(byId.get(b).sequence||0)));
  roots.sort((a,b)=>(byId.get(a).sequence||0)-(byId.get(b).sequence||0));
  const ownHeight=new Map(questions.map(q=>[q.id,nodeHeight(q)])), subtree=new Map();
  function measure(id) {{ const kids=children.get(id)||[]; const childTotal=kids.reduce((sum,k)=>sum+measure(k),0)+Math.max(0,kids.length-1)*rowGap; const value=Math.max(ownHeight.get(id),childTotal); subtree.set(id,value); return value; }}
  roots.forEach(measure);
  const positions=new Map(); let maxDepth=0;
  function place(id,depth,top) {{
    maxDepth=Math.max(maxDepth,depth); const h=ownHeight.get(id), sh=subtree.get(id), kids=children.get(id)||[];
    positions.set(id,{{x:40+depth*(nodeWidth+columnGap),y:top+(sh-h)/2,h}});
    const childTotal=kids.reduce((sum,k)=>sum+subtree.get(k),0)+Math.max(0,kids.length-1)*rowGap;
    let childTop=top+(sh-childTotal)/2;
    kids.forEach(k=>{{ place(k,depth+1,childTop); childTop+=subtree.get(k)+rowGap; }});
  }}
  let nextTop=42; roots.forEach(id=>{{ place(id,0,nextTop); nextTop+=subtree.get(id)+rootGap; }});
  const width=Math.max(860,80+(maxDepth+1)*nodeWidth+maxDepth*columnGap), height=Math.max(620,nextTop+30-rootGap);
  const canvas=root.querySelector('#tqm-canvas'), stage=root.querySelector('#tqm-stage'), svg=root.querySelector('#tqm-edges'), nodeLayer=root.querySelector('#tqm-nodes');
  stage.style.width=width+'px'; stage.style.height=height+'px';
  svg.setAttribute('width',width); svg.setAttribute('height',height); svg.setAttribute('viewBox',`0 0 ${{width}} ${{height}}`); nodeLayer.style.width=width+'px'; nodeLayer.style.height=height+'px';
  const defs=document.createElementNS('http://www.w3.org/2000/svg','defs');
  defs.innerHTML='<marker id="tqm-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#718096"/></marker><marker id="tqm-arrow-cross" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#a7b2c3"/></marker>';
  svg.appendChild(defs);
  const edges=[];
  function curve(a,b) {{ const x1=a.x+nodeWidth,y1=a.y+a.h/2,x2=b.x,y2=b.y+b.h/2,m=x1+(x2-x1)*.5; return `M ${{x1}} ${{y1}} C ${{m}} ${{y1}}, ${{m}} ${{y2}}, ${{x2}} ${{y2}}`; }}
  function addEdge(from,to,type,isCross) {{
    if(!positions.has(from)||!positions.has(to)) return; const a=positions.get(from),b=positions.get(to);
    const path=document.createElementNS('http://www.w3.org/2000/svg','path'); path.setAttribute('d',curve(a,b)); path.setAttribute('class','tqm-edge'+(isCross?' cross':'')); path.dataset.from=from; path.dataset.to=to; svg.appendChild(path);
    let labelGroup=null;
    if(isCross) {{ const labelText=relationText[type]||String(type||'related').replaceAll('_',' '); const x=(a.x+nodeWidth+b.x)/2,y=(a.y+a.h/2+b.y+b.h/2)/2; const labelWidth=Math.max(62,labelText.length*7+18); labelGroup=document.createElementNS('http://www.w3.org/2000/svg','g'); labelGroup.setAttribute('class','tqm-edge-label-group'); labelGroup.dataset.from=from; labelGroup.dataset.to=to; labelGroup.innerHTML=`<rect class="tqm-edge-label-bg" x="${{x-labelWidth/2}}" y="${{y-11}}" width="${{labelWidth}}" height="22"></rect><text class="tqm-edge-label" x="${{x}}" y="${{y}}">${{labelText}}</text>`; svg.appendChild(labelGroup); }}
    edges.push({{from,to,type:type||'breaks_down',isCross,path,labelGroup}});
  }}
  questions.forEach(q=>{{ if(q.primary_parent_id) addEdge(q.primary_parent_id,q.id,'breaks_down',false); }});
  relationships.forEach(r=>{{ const child=byId.get(r.to_id); if(child&&child.primary_parent_id===r.from_id) return; addEdge(r.from_id,r.to_id,r.type,true); }});
  const nodeEls=new Map();
  questions.forEach(q=>{{ const p=positions.get(q.id); const btn=document.createElement('button'); btn.type='button'; btn.className='tqm-node'; btn.dataset.id=q.id; btn.dataset.pursued=String(wasPursued(q)); btn.style.left=p.x+'px'; btn.style.top=p.y+'px'; btn.style.height=p.h+'px'; if(q.id===currentId) {{btn.classList.add('current');btn.setAttribute('aria-current','true');}} btn.setAttribute('aria-label',`${{numberById.get(q.id)}}. ${{fullQuestion(q)}}. ${{activityText(q)}}. Select for details.`); btn.innerHTML='<span class="tqm-node-kicker"><span class="tqm-node-number"></span><span class="tqm-node-status"></span></span><span class="tqm-node-question"></span><span class="tqm-node-topic"></span>'; btn.querySelector('.tqm-node-number').textContent=numberById.get(q.id)+(q.id===currentId?' · You are here':''); btn.querySelector('.tqm-node-status').textContent=activityText(q); btn.querySelector('.tqm-node-question').textContent=visibleQuestion(q); const topic=btn.querySelector('.tqm-node-topic'); if(q.label&&q.label!==q.original_text) topic.textContent=q.label; else topic.remove(); btn.addEventListener('click',()=>select(q.id)); btn.addEventListener('dblclick',()=>ask(q)); nodeLayer.appendChild(btn); nodeEls.set(q.id,btn); }});
  const detail=root.querySelector('#tqm-detail'), copy=root.querySelector('#tqm-copy'); let selected=null;
  function connectionSentence(edge,id) {{ const other=edge.from===id?edge.to:edge.from, number=numberById.get(other), label=byId.get(other)?.label||fullQuestion(byId.get(other)||{{}}); if(!edge.isCross) return edge.from===id?`Leads to ${{number}} — ${{label}}`:`Follow-up to ${{number}} — ${{label}}`; const type=edge.type; if(edge.from===id) {{ const verbs={{breaks_down:'Breaks into',clarifies:'Clarifies',depends_on:'Depends on',challenges:'Challenges',corrects:'Corrects',returns_to:'Revisits'}}; return `${{verbs[type]||'Relates to'}} ${{number}} — ${{label}}`; }} const verbs={{breaks_down:'Part of',clarifies:'Clarified by',depends_on:'Required by',challenges:'Challenged by',corrects:'Corrected by',returns_to:'Revisited by'}}; return `${{verbs[type]||'Related from'}} ${{number}} — ${{label}}`; }}
  function select(id) {{ selected=byId.get(id); const relatedEdges=edges.filter(e=>e.from===id||e.to===id), ids=new Set([id]); relatedEdges.forEach(e=>{{ids.add(e.from);ids.add(e.to);}}); nodeEls.forEach((el,key)=>{{ el.classList.toggle('selected',key===id); el.classList.toggle('dim',!ids.has(key)); }}); edges.forEach(e=>{{ const active=e.from===id||e.to===id; e.path.classList.toggle('active',active); e.path.classList.toggle('dim',!active); if(e.labelGroup) {{e.labelGroup.classList.toggle('active',active);e.labelGroup.classList.toggle('dim',!active);}} }}); detail.hidden=false; root.querySelector('#tqm-detail-number').textContent=numberById.get(id); root.querySelector('#tqm-detail-label').textContent=selected.label||fullQuestion(selected); root.querySelector('#tqm-detail-status').textContent=activityText(selected); root.querySelector('#tqm-detail-question').textContent=fullQuestion(selected); root.querySelector('#tqm-detail-answer').textContent=selected.answer_summary||selected.remaining_gap||'No conversation summary has been captured for this question.'; root.querySelector('#tqm-ask').textContent='Return to this question'; const list=root.querySelector('#tqm-detail-connections'); list.replaceChildren(); if(!relatedEdges.length) {{ const li=document.createElement('li'); li.textContent='You asked this question but did not pursue it with a related follow-up.'; list.appendChild(li); }} else relatedEdges.forEach(e=>{{ const li=document.createElement('li'); li.textContent=connectionSentence(e,id); list.appendChild(li); }}); copy.hidden=true; detail.scrollIntoView({{behavior:'smooth',block:'nearest'}}); }}
  async function ask(q) {{ const prompt=q.original_text||q.label; if(window.openai&&typeof window.openai.sendFollowUpMessage==='function') {{ await window.openai.sendFollowUpMessage({{prompt,title:'Return to this question'}}); return; }} try {{ await navigator.clipboard.writeText(prompt); root.querySelector('#tqm-ask').textContent='Copied question'; }} catch (_) {{ copy.value=prompt; copy.hidden=false; copy.focus(); copy.select(); }} }}
  root.querySelector('#tqm-ask').addEventListener('click',()=>selected&&ask(selected));
  const pursuedCount=pursuedIds.size; root.querySelector('#tqm-counts').textContent=`${{questions.length}} questions · ${{pursuedCount}} pursued · ${{questions.length-pursuedCount}} not pursued`;
  const awaiting=Number(freshness.awaiting_refinement_count||0), captured=Number(freshness.captured_count??questions.length);
  const freshnessEl=root.querySelector('#tqm-freshness');
  freshnessEl.textContent=awaiting?`${{captured}} questions captured · ${{awaiting}} awaiting semantic refinement`:`${{captured}} questions captured · semantic refinement current`;
  freshnessEl.classList.toggle('current',awaiting===0);
  if(awaiting>0) window.setTimeout(()=>window.location.reload(),2000);
  let zoom=1; const zoomLabel=root.querySelector('#tqm-zoom-label');
  function applyZoom(value) {{ zoom=Math.max(.55,Math.min(1.35,value)); stage.style.zoom=zoom; zoomLabel.textContent=Math.round(zoom*100)+'%'; }}
  root.querySelectorAll('[data-zoom]').forEach(button=>button.addEventListener('click',()=>{{ const action=button.dataset.zoom; if(action==='in') applyZoom(zoom+.1); else if(action==='out') applyZoom(zoom-.1); else if(action==='fit') applyZoom(Math.min(1,(canvas.clientWidth-20)/width)); else applyZoom(1); }}));
  if(width>canvas.clientWidth) applyZoom(Math.max(.7,Math.min(1,(canvas.clientWidth-20)/width)));
}})();
</script>'''


def standalone(fragment_html: str, title: str) -> str:
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>:root{{--background:#111827;--foreground:#e8edf5;--card:#1f2937;--card-foreground:#f8fafc;--muted-foreground:#9ca3af;--border:#475569;--ring:#60a5fa;--viz-series-1:#60a5fa;--viz-series-2:#4ade80;--viz-series-3:#facc15;--viz-series-4:#fb7185}}body{{margin:0;padding:20px;background:var(--background);color:var(--foreground)}}button,textarea{{font:inherit}}.card{{border:1px solid var(--border);border-radius:12px;background:var(--card)}}.btn{{padding:8px 12px;border:1px solid var(--border);border-radius:8px;background:var(--card);color:var(--card-foreground);cursor:pointer}}.btn-primary{{background:var(--ring);color:#08111f}}.viz-badge{{margin-left:8px;padding:2px 7px;border-radius:999px;background:var(--card)}}.text-muted{{color:var(--muted-foreground)}}.form-control{{box-sizing:border-box;padding:8px;border:1px solid var(--border);border-radius:8px;background:var(--background);color:var(--foreground)}}</style></head><body>{fragment_html}</body></html>'''


def render_graph(
    graph: dict[str, Any], output: Path, fragment_path: Path | None = None
) -> None:
    """Render atomically without mutating graph state."""
    fragment_html = fragment(graph)
    if fragment_path:
        fragment_path.parent.mkdir(parents=True, exist_ok=True)
        fragment_temp = fragment_path.with_suffix(fragment_path.suffix + ".tmp")
        fragment_temp.write_text(fragment_html + "\n", encoding="utf-8")
        fragment_temp.replace(fragment_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    title = str(graph.get("source", {}).get("title") or "Question mind map")
    output_temp = output.with_suffix(output.suffix + ".tmp")
    output_temp.write_text(standalone(fragment_html, title) + "\n", encoding="utf-8")
    output_temp.replace(output)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("graph_state", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fragment", dest="fragment_path", type=Path)
    args = parser.parse_args()
    graph = load_graph(args.graph_state)
    render_graph(graph, args.output, args.fragment_path)
    print(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
