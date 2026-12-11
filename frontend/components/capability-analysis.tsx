'use client';

import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {api,date} from '../lib/api';
import {Empty,Loading,Modal,SearchSelect,useAction} from './ui';

type Source={citation_id:string;document_id?:string;document_version_id?:string;title?:string;map_title?:string;version?:string;locator:string;excerpt:string;formal?:boolean};
type Change={id:string;title:string;path:string;module:string;system:string;before:string;change:string;acceptance:string;
 roles?:string[];trigger?:string;exceptions?:string;dependency_only?:boolean;capability_id:string;source_id:string;baseline_source_id:string};
type Impact={change_id:string;kind:'requirement'|'capability'|'module';target:string;description:string;assessment:'direct'|'possible'|'conflict';
 chain:string[];source_id:string;target_source_id:string;requirement_numbers:string[]};
type Asset={document_id:string;version_id:string;title:string;label:string;status?:string};
type Report={changes:Change[];impacts:Impact[];sources:Source[];map:Asset|null};
type Results={runs:{id:string;created_at:string}[];report:Report|null};
type OpenVersion=(documentId:string,versionId:string)=>void;

export function useCapabilityAnalysis(requirementId:string,packId:string,runId=''){
 return useQuery({queryKey:['capability-analysis',requirementId,packId,runId],
  queryFn:()=>api<Results>(`/requirements/${requirementId}/packs/${packId}/capability-analysis`+
   (runId?'?run_id='+encodeURIComponent(runId):'')),refetchInterval:5000});
}

export function CapabilityEvidence({source,openVersion}:{source?:Source;openVersion:OpenVersion}){
 if(!source)return <span className="muted">—</span>;
 const label=[source.map_title||source.title,source.version,source.locator].filter(Boolean).join(' · ');
 return <details className="capability-evidence"><summary>{label||'查看依据'}</summary>
  {source.formal===false&&<small className="muted">参考资料</small>}
  <p>{source.excerpt}</p>
  {source.document_id&&source.document_version_id&&<button type="button" className="text-button"
   onClick={()=>openVersion(source.document_id!,source.document_version_id!)}>打开来源版本</button>}
 </details>;
}

export function CapabilityAnalysis({requirementId,packId,focusRunId,readOnly,openVersion}:{
 requirementId:string;packId:string;focusRunId?:string;readOnly:boolean;openVersion:OpenVersion;
}){
 const [runId,setRunId]=useState(focusRunId||'');
 const [draft,setDraft]=useState<Report|null>(null);
 const root=`/requirements/${requirementId}/packs/${packId}`;
 const {data,error,isLoading}=useCapabilityAnalysis(requirementId,packId,runId);
 const report=data?.report;
 const sources=new Map(report?.sources.map(source=>[source.citation_id,source]));
 return <section className="form-fields">
  <div className="toolbar capability-toolbar">
   <span className="spacer"/>
   {!!data?.runs.length&&<SearchSelect aria-label="分析批次" value={runId} onChange={event=>setRunId(event.target.value)}>
    <option value="">最新一次分析</option>{data.runs.map(run=><option value={run.id} key={run.id}>{date(run.created_at)}</option>)}
   </SearchSelect>}
   {!readOnly&&!!report?.changes.length&&<button className="primary" onClick={()=>setDraft(report)}>生成沉淀草稿</button>}
  </div>
  {isLoading?<Loading/>:error?<p className="form-error">{error.message}</p>:!report?
   <Empty text="暂无结构化清单" detail="从本需求包发起「变更影响分析」，完成后自动汇总到这里。"/>:<>
    <p className="muted small">{report.map?`对照地图 ${report.map.title} · ${report.map.label}${report.map.status==='published'?'':'（未发布参考）'}`:
     '当前没有可访问的能力地图基线，能力路径作为建议展示。'}</p>
    {report.changes.length?<div className="table-wrap"><table className="capability-table">
     <thead><tr><th>能力路径</th><th>本次变化</th><th>涉及模块</th><th>依据</th></tr></thead>
     <tbody>{report.changes.map(change=><tr key={change.id}>
      <td><strong>{change.path||'归属待核实'}</strong><small className="block muted">{change.capability_id||'建议归属'}</small></td>
      <td><strong>{change.title}</strong><p>{change.change}</p>
       {(change.before||change.acceptance||change.roles?.length||change.trigger||change.exceptions)&&<details><summary>变化明细</summary>
        {change.before&&<p>现行行为　{change.before}</p>}{!!change.roles?.length&&<p>角色　{change.roles.join('、')}</p>}
        {change.trigger&&<p>触发条件　{change.trigger}</p>}{change.exceptions&&<p>例外规则　{change.exceptions}</p>}
        {change.acceptance&&<p>验收点　{change.acceptance}</p>}
       </details>}</td>
      <td>{[change.system,change.module].filter(Boolean).join(' · ')||'—'}</td>
      <td><CapabilityEvidence source={sources.get(change.source_id)} openVersion={openVersion}/>
       {change.baseline_source_id&&<CapabilityEvidence source={sources.get(change.baseline_source_id)} openVersion={openVersion}/>}</td>
     </tr>)}</tbody>
    </table></div>:<Empty text="本次资料中暂无可列出的能力变化"/>}
   </>}
  {draft&&<MapDraftDialog root={root} report={draft} close={()=>setDraft(null)} openVersion={openVersion}/>}
 </section>;
}

type DraftOptions={target:Asset;capabilities:{id:string;path:string;module:string;description:string;dependency:string}[];sources:{id:string;title:string;label:string}[]};
type Edit={action:'add'|'update'|'dependency';capability_id:string;path:string;module:string;text:string;source_version_id:string;locator:string};
const operations={add:'新增能力',update:'更新规则',dependency:'补充依赖'};
const blank:Edit={action:'add',capability_id:'',path:'',module:'',text:'',source_version_id:'',locator:''};

function MapDraftDialog({root,report,close,openVersion}:{root:string;report:Report;close:()=>void;openVersion:OpenVersion}){
 const endpoint=root+'/capability-draft';
 const {data,isLoading,error}=useQuery({queryKey:['capability-draft',root],queryFn:()=>api<DraftOptions>(endpoint)});
 return <Modal title="能力地图沉淀草稿" close={close} wide>
  {isLoading?<Loading/>:error?<p className="form-error">{error.message}</p>:data&&
   <MapDraftEditor options={data} endpoint={endpoint} report={report} close={close} openVersion={openVersion}/>}
 </Modal>;
}

function MapDraftEditor({options,endpoint,report,close,openVersion}:{
 options:DraftOptions;endpoint:string;report:Report;close:()=>void;openVersion:OpenVersion;
}){
 const {perform}=useAction();
 const [busy,setBusy]=useState(false);
 const [asset,setAsset]=useState<Asset|null>(null);
 const [rows,setRows]=useState(()=>{
  const suggested=report.changes.flatMap(change=>{
   const source=report.sources.find(item=>item.citation_id===change.source_id);
   if(!source?.document_version_id||!options.sources.some(item=>item.id===source.document_version_id))return [];
   const match=options.capabilities.find(item=>item.id===change.capability_id);
   return [{key:change.id,edit:{...blank,action:match?(change.dependency_only?'dependency':'update'):'add',capability_id:match?.id||'',path:change.path,
    module:change.module,text:change.change,source_version_id:source.document_version_id,locator:source.locator} as Edit}];
  });
  return suggested.length?suggested:[{key:'manual',edit:{...blank,source_version_id:options.sources.length===1?options.sources[0].id:''}}];
 });
 function update(key:string,data:Partial<Edit>){setRows(current=>current.map(row=>row.key===key?{...row,edit:{...row.edit,...data}}:row));}
 const canCreate=rows.length>0&&rows.every(({edit})=>edit.text.trim()&&edit.source_version_id&&
  (edit.action==='add'?edit.path.trim():edit.capability_id));
 async function save(){
  setBusy(true);
  try{
   const result=await perform(()=>api<Asset>(endpoint,'POST',{baseline_id:options.target.version_id,edits:rows.map(row=>row.edit)}),'能力地图草稿已生成');
   if(result)setAsset(result);
  }finally{setBusy(false);}
 }
 if(asset)return <div className="form-fields"><p>{asset.title} · {asset.label}</p><button className="primary" onClick={()=>{
  close();openVersion(asset.document_id,asset.version_id);
 }}>查看草稿并提交审核</button></div>;
 return <form onSubmit={event=>{event.preventDefault();if(canCreate&&!busy)void save();}}>
  <div className="form-fields"><p className="muted">基线 {options.target.title} · {options.target.label}{options.target.status==='published'?'':'（未发布参考）'}。提交审核时，来源版本须已发布且授权范围覆盖业务领域知识库。</p>
   {!options.sources.length&&<p className="notice">请先为当前需求包关联一份已解析的来源资料。</p>}
   {rows.map(({key,edit})=>{
    const previous=options.capabilities.find(item=>item.id===edit.capability_id);
    return <fieldset className="capability-edit" key={key} disabled={busy}>
     <div className="form-grid">
      <label>操作<SearchSelect value={edit.action} onChange={event=>update(key,{action:event.target.value as Edit['action']})}>
       {Object.entries(operations).map(([value,label])=><option key={value} value={value}>{label}</option>)}
      </SearchSelect></label>
      {edit.action==='add'?<label>能力路径<input value={edit.path} maxLength={500} placeholder="业务环节 › 能力 › 子能力" onChange={event=>update(key,{path:event.target.value})}/></label>:
       <label>已有能力<SearchSelect value={edit.capability_id} onChange={event=>update(key,{capability_id:event.target.value})}>
        <option value="">请选择能力</option>{options.capabilities.map(item=><option key={item.id} value={item.id}>{item.path}</option>)}
       </SearchSelect></label>}
      {edit.action==='add'&&<label>模块<input value={edit.module} maxLength={200} onChange={event=>update(key,{module:event.target.value})}/></label>}
      <label>来源版本<SearchSelect value={edit.source_version_id} onChange={event=>update(key,{source_version_id:event.target.value,locator:''})}>
       <option value="">请选择来源</option>{options.sources.map(source=><option key={source.id} value={source.id}>{source.title} · {source.label}</option>)}
      </SearchSelect></label>
     </div>
     {previous&&edit.action!=='add'&&<p className="muted small">现有内容　{(edit.action==='dependency'?previous.dependency:previous.description)||'—'}</p>}
     {edit.locator&&<small className="muted">来源定位　{edit.locator}</small>}
     <label>{edit.action==='dependency'?'补充依赖':'更新后的能力说明'}<textarea rows={3} value={edit.text} maxLength={1800}
      onChange={event=>update(key,{text:event.target.value})}/></label>
     <button type="button" className="text-button" onClick={()=>setRows(current=>current.filter(row=>row.key!==key))}>移除此项</button>
    </fieldset>;
   })}
   <button type="button" className="secondary" disabled={busy||rows.length>=50}
    onClick={()=>setRows(current=>[...current,{key:crypto.randomUUID(),edit:{...blank,source_version_id:options.sources.length===1?options.sources[0].id:''}}])}>手工添加变更</button>
  </div>
  <footer><button type="button" className="secondary" onClick={close} disabled={busy}>取消</button>
   <button className="primary" disabled={busy||!canCreate}>{busy?'正在生成…':'创建更新草稿'}</button></footer>
 </form>;
}
