'use client';

import {useState} from 'react';
import {ArrowDown,ArrowRight,ArrowUp,ClipboardList,FileText,ShieldCheck} from 'lucide-react';
import {workbenchTime,workCategory,type Destination,type WorkItem} from '../lib/journey';
import {Empty,Loading,Tabs} from './ui';

const previewSize=4;
const filters=[{key:'all',label:'全部'},{key:'editing',label:'澄清与编辑'},{key:'review',label:'审核与发布'}];
const stages:Record<string,{label:string;style?:string}>={
  clarification:{label:'待澄清',style:'pending'},
  outline:{label:'待确认提纲',style:'pending'},
  document_ready:{label:'待编辑'},
  editing:{label:'编辑中'},
  generating:{label:'生成中'},
  parsing:{label:'解析中'},
  generation_failed:{label:'生成失败',style:'failed'},
  parse_failed:{label:'解析失败',style:'failed'},
  analysis_ready:{label:'待确认分析',style:'pending'},
  local_change_ready:{label:'待核对变更',style:'pending'},
  version_confirmed:{label:'待提交'},
  returned:{label:'已退回',style:'returned'},
  review_todo:{label:'待审核',style:'pending_review'},
  reviewing:{label:'审核中',style:'in_review'},
  publishing:{label:'发布中'},
  publish_failed:{label:'发布失败',style:'failed'},
};

export function ContinueWork({items,isLoading,error,onOpen}: {
  items:WorkItem[];isLoading:boolean;error:Error|null;onOpen:(target:Destination)=>void;
}) {
  const [scope,setScope]=useState('all');
  const [expanded,setExpanded]=useState(false);
  const filtered=items.filter(item=>scope==='all'||(scope==='review')===(workCategory(item.stage)==='review'));
  const visible=expanded?filtered:filtered.slice(0,previewSize);

  return <section className="panel dashboard-work" aria-labelledby="dashboard-work-title">
    <div className="panel-heading dashboard-panel-heading">
      <h2 id="dashboard-work-title">继续处理</h2>
      {filtered.length>previewSize&&<button type="button" className="text-button" aria-expanded={expanded} aria-controls="dashboard-work-list" onClick={()=>setExpanded(!expanded)}>
        {expanded?'收起':'查看全部'} {expanded?<ArrowUp size={14}/>:<ArrowDown size={14}/>}
      </button>}
    </div>
    <Tabs items={filters} value={scope} onChange={setScope}/>
    {isLoading?<Loading/>:error&&!items.length?<p role="alert" className="form-error">{error.message}</p>:visible.length ?
      <div id="dashboard-work-list" className="table-wrap dashboard-work-table" tabIndex={0} role="region" aria-label="待办工作列表">
        <table>
          <thead><tr><th scope="col">任务</th><th scope="col">当前环节</th><th scope="col">更新时间</th><th scope="col">操作</th></tr></thead>
          <tbody>{visible.map(item=>{
            const category=workCategory(item.stage);
            const Icon=category==='review'?ShieldCheck:category==='clarification'?ClipboardList:FileText;
            const stage=stages[item.stage];
            const requirements=item.requirements?.length
              ? item.requirements.map(requirement=>({key:requirement.id,label:[requirement.number,requirement.title].filter(Boolean).join(' · ')}))
              : (item.requirement_numbers??[]).map(number=>({key:number,label:number}));
            const updatedAt=item.updated_at||item.created_at;
            return <tr key={item.id}>
              <td><div className="dashboard-work-name"><Icon size={17} aria-hidden="true"/><div><strong>{item.title}</strong>{requirements.map(requirement=><small className="block" key={requirement.key}>{requirement.label}</small>)}</div></div></td>
              <td><span className={'badge '+(stage?.style||'')} title={item.label}>{stage?.label||item.label}</span></td>
              <td><time dateTime={updatedAt} title={updatedAt}>{workbenchTime(updatedAt)}</time></td>
              <td><button type="button" className="text-button dashboard-work-action" onClick={()=>onOpen(item.destination)}>{item.action}<ArrowRight size={14} aria-hidden="true"/></button></td>
            </tr>;
          })}</tbody>
        </table>
      </div>:<Empty text="暂无待办工作"/>}
  </section>;
}
