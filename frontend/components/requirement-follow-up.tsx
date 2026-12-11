'use client';
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {api} from '../lib/api';
import type {Question,Relation,Requirement} from '../lib/types';
import {Badge,Empty,JsonView,Loading,Tabs,useAction} from './ui';
import {DeleteRecordButton} from './delete-record-button';
import {ClarificationList} from './clarification-list';
import {CapabilityAnalysis,CapabilityEvidence,useCapabilityAnalysis} from './capability-analysis';

type OpenVersion=(documentId:string,versionId:string)=>void;
const assessments={direct:'直接影响',possible:'可能影响',conflict:'资料冲突'};

export function RequirementFollowUp({id,packId,initialTab,focusRunId,questions,readOnly,viewTasks,openRequirement,openVersion}:{
 id:string;packId:string;initialTab:'questions'|'structure';focusRunId?:string;questions:Question[];readOnly:boolean;
 viewTasks:()=>void;openRequirement:(id:string)=>void;openVersion:OpenVersion;
}){
 const [tab,setTab]=useState<string>(initialTab);
 return <section className="form-fields">
  <Tabs items={[{key:'questions',label:'澄清问题'},{key:'structure',label:'结构化清单'},{key:'relations',label:'需求关联'}]} value={tab} onChange={setTab}/>
  {tab==='questions'&&<ClarificationList id={id} packId={packId} focusRunId={initialTab==='questions'?focusRunId:undefined}
   questions={questions} readOnly={readOnly}/>}
  {tab==='structure'&&<CapabilityAnalysis requirementId={id} packId={packId} focusRunId={initialTab==='structure'?focusRunId:undefined}
   readOnly={readOnly} openVersion={openVersion}/>}
  {tab==='relations'&&<RequirementRelations id={id} packId={packId} readOnly={readOnly} openRequirement={openRequirement} openVersion={openVersion}/>}
  {!readOnly&&tab!=='structure'&&<button type="button" className="text-button" onClick={viewTasks}>
   {tab==='relations'?'查看关联任务':'前往关联任务查看候选结果'}</button>}
 </section>;
}

function RequirementRelations({id,packId,readOnly,openRequirement,openVersion}:{
 id:string;packId:string;readOnly:boolean;openRequirement:(id:string)=>void;openVersion:OpenVersion;
}){
 const {perform}=useAction();
 const [busy,setBusy]=useState<string|null>(null);
 const {data:relations=[],error,isLoading}=useQuery({queryKey:['relations',id,packId],queryFn:()=>api<Relation[]>(
  `/relations?requirement_id=${id}&pack_id=${packId}`)});
 const {data:requirements=[]}=useQuery({queryKey:['requirements'],queryFn:()=>api<Requirement[]>('/requirements')});
 const {data:analysis,error:analysisError,isLoading:loadingAnalysis}=useCapabilityAnalysis(id,packId);
 const report=analysis?.report;
 const suggestions=report?.impacts.filter(impact=>impact.kind==='requirement')||[];
 const sources=new Map(report?.sources.map(source=>[source.citation_id,source]));
 const changes=new Map(report?.changes.map(change=>[change.id,change.title]));
 const relevant=relations.filter(relation=>relation.source_id===id||relation.target_id===id);
 const ordered=[...relevant].sort((a,b)=>Number(b.status==='candidate')-Number(a.status==='candidate'));
 async function decide(relationId:string,status:string){
  setBusy(relationId);
  try{await perform(()=>api(`/relations/${relationId}`,'PATCH',{status}),'关联状态已更新');}finally{setBusy(null);}
 }
 return <>
  {loadingAnalysis?<Loading/>:analysisError?<p className="form-error">{analysisError.message}</p>:suggestions.length>0?<>
   <h3>本次分析候选</h3>
   <div className="table-wrap"><table className="capability-table">
    <thead><tr><th scope="col">本次变更</th><th scope="col">相关需求资料</th><th scope="col">影响与脉络</th><th scope="col">双方依据</th></tr></thead>
    <tbody>{suggestions.map((impact,index)=><tr key={`${impact.change_id}:${impact.target_source_id}:${index}`}>
     <td>{changes.get(impact.change_id)||'—'}</td>
     <td><strong>{[...impact.requirement_numbers,impact.target].join(' · ')}</strong>
      {!impact.requirement_numbers.length&&<small className="muted block">资料暂无需求编号</small>}</td>
     <td><span className="badge">{assessments[impact.assessment]}</span><p>{impact.description}</p>
      {!!impact.chain.length&&<p className="small muted">{impact.chain.join(' → ')}</p>}</td>
     <td><CapabilityEvidence source={sources.get(impact.source_id)} openVersion={openVersion}/>
      <CapabilityEvidence source={sources.get(impact.target_source_id)} openVersion={openVersion}/></td>
    </tr>)}</tbody>
   </table></div>
  </>:!isLoading&&!error&&!ordered.length&&<Empty text={report?'本次分析未发现其他需求候选':'暂无需求关联'}
   detail={report?'分析会根据选定的资料检索可访问的正式需求资料，并将有依据的跨需求影响列在这里。':
    '从本需求包发起「变更影响分析」，完成后这里会自动显示相关需求候选。'}/>}
  {isLoading?<Loading/>:error?<p className="form-error">{error.message}</p>:ordered.length>0&&<h3>已保存关联</h3>}
  {ordered.map(relation=>{
  const outward=relation.source_id===id;
  const otherId=outward?relation.target_id:relation.source_id;
  const other=requirements.find(r=>r.id===otherId);
  const evidence=relation.evidence as {description?:string;candidate?:{description?:string}};
  const description=evidence.description||evidence.candidate?.description;
  return <article className="relation-card" key={relation.id}>
   <div className="task-candidate-heading"><strong>{relation.kind}</strong><Badge state={relation.status}/></div>
   <p>{outward?'影响目标':'关联来源'}　{other?<button type="button" className="text-button" onClick={()=>openRequirement(other.id)}>{other.number} {other.title}</button>:'关联需求'}</p>
   {description&&<p>{description}</p>}
   {!!Object.keys(relation.evidence).length&&<details><summary>来源依据</summary><JsonView value={relation.evidence}/></details>}
   {!readOnly&&<div className="button-group">{relation.status==='candidate'&&<>
    <button className="primary" disabled={busy!==null} onClick={()=>void decide(relation.id,'confirmed')}>确认关联</button>
    <button className="secondary" disabled={busy!==null} onClick={()=>void decide(relation.id,'rejected')}>拒绝关联</button>
   </>}<DeleteRecordButton kind="relation" id={relation.id} title={relation.kind}/></div>}
  </article>;
 })}</>;
}
