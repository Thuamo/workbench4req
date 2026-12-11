'use client';
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {ContinueWork} from './continue-work';
import { Plus, ArrowUpRight, Library, FileText, Network, CalendarCheck2, ArrowRight } from 'lucide-react';
import { ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, CartesianGrid } from 'recharts';
import { api, states } from '../lib/api';
import { workbenchTime, workCategory, type Destination, type WorkItem } from '../lib/journey';
import type { Dashboard, DashboardActivity } from '../lib/types';
import { Loading, Empty, Modal } from './ui';

export function Chart({title,values}:{title:string;values:Record<string,number>}) {const data=Object.entries(values).map(([name,value])=>({name,value}));return <section className="panel chart-panel"><h3>{title}</h3>{data.length?<ResponsiveContainer width="100%" height={200}><BarChart data={data} margin={{top:12,right:8,left:-20,bottom:8}}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--line)"/><XAxis dataKey="name" tick={{fontSize:11,fill:'var(--muted)'}} tickFormatter={v=>String(v).length>8?String(v).slice(0,8)+'…':String(v)}/><YAxis allowDecimals={false} tick={{fontSize:11,fill:'var(--muted)'}}/><Tooltip contentStyle={{background:'var(--panel)',border:'1px solid var(--line)',borderRadius:8}}/><Bar dataKey="value" name="数量" fill="#557eea" radius={[5,5,0,0]} maxBarSize={40}/></BarChart></ResponsiveContainer>:<Empty text="暂无统计数据" detail="数据将随真实业务记录更新。"/>}</section>;}

const shortcuts=[
  {label:'需求澄清',target:{page:'clarification',id:''},icon:CalendarCheck2},
  {label:'生成软件需求',target:{page:'generate',id:''},icon:FileText},
  {label:'知识库检索',target:{page:'knowledge',id:''},icon:Library},
  {label:'需求关联',target:{page:'requirements',id:'',tab:'relations'},icon:Network},
];
function activityFromRecent(documents:Dashboard['recent']['documents']):DashboardActivity[] {
  return documents.map(d=>({id:d.id,kind:'document',title:d.title,label:'已创建文档',created_at:d.created_at,destination:{page:'document',id:d.id}}));
}

export function DashboardPage({onOpen,onNewWork}:{onOpen:(target:Destination)=>void;onNewWork:()=>void}) {
  const [showOverview,setShowOverview]=useState(false);
  const {data,isLoading,error}=useQuery({queryKey:['dashboard'],queryFn:()=>api<Dashboard>('/dashboard'),refetchInterval:20000});
  const work=useQuery({queryKey:['work-items'],queryFn:()=>api<WorkItem[]>('/work-items'),refetchInterval:5000});
  const items=work.data??[];
  const counts={clarification:0,editing:0,review:0};
  for (const item of items) counts[workCategory(item.stage)]++;
  const totals=[{label:'待澄清',value:counts.clarification},{label:'生成与编辑',value:counts.editing},{label:'审核与发布',value:counts.review}];
  const lifecycle=data?.requirement_progress??data?.charts['生命周期']??{};
  const progress=[
    {label:'登记与澄清',count:(lifecycle.draft??0)+(lifecycle.clarifying??0)},
    {label:'编制与审核',count:(lifecycle.confirmed??0)+(lifecycle.specified??0)},
    {label:'已交付',count:lifecycle.published??0},
  ];
  const activities=data?(data.activity??activityFromRecent(data.recent.documents))
    .filter(activity=>activity.kind==='document'||activity.kind==='publication').slice(0,3):[];

  return <div className="dashboard-home">
    <header className="dashboard-header">
      <h1>工作台首页</h1>
      <button type="button" className="primary" onClick={onNewWork}><Plus size={17} aria-hidden="true"/>新建工作</button>
    </header>

    <section className="dashboard-summary" aria-labelledby="dashboard-summary-title">
      <div className="dashboard-summary-art" aria-hidden="true"/>
      <div className="dashboard-summary-total"><h2 id="dashboard-summary-title">待办工作</h2><p><strong>{work.data?items.length:'—'}</strong> 项待处理</p></div>
      <dl className="dashboard-summary-counts">
        {totals.map(({label,value})=><div key={label}><dt>{label}</dt><dd>{work.data?value:'—'}</dd></div>)}
      </dl>
    </section>

    <div className="dashboard-main-grid">
      <ContinueWork items={items} isLoading={work.isLoading} error={work.error} onOpen={onOpen}/>
      <div className="dashboard-aside">
        <section className="panel" aria-labelledby="dashboard-shortcuts-title">
          <div className="panel-heading dashboard-panel-heading"><h2 id="dashboard-shortcuts-title">常用入口</h2></div>
          <div className="dashboard-shortcuts">
            {shortcuts.map(({label,target,icon:Icon})=><button type="button" key={label} onClick={()=>onOpen(target)}>
              <Icon size={17} aria-hidden="true"/><span>{label}</span><ArrowUpRight size={14} aria-hidden="true"/>
            </button>)}
          </div>
        </section>

        <section className="panel dashboard-progress" aria-labelledby="dashboard-progress-title">
          <div className="panel-heading dashboard-panel-heading"><h2 id="dashboard-progress-title">需求进展</h2></div>
          {isLoading?<Loading/>:!data?<p role="alert" className="form-error">{error?.message}</p>:<>
            <div className="dashboard-progress-bar" aria-hidden="true">
              {progress.map(({label,count},index)=>count>0&&<span key={label} className={'dashboard-segment-'+index} style={{flexGrow:count}}/>)}
            </div>
            <ul className="dashboard-progress-legend">
              {progress.map(({label,count},index)=><li key={label}><i className={'dashboard-segment-'+index} aria-hidden="true"/>{label} <strong>{count}</strong></li>)}
            </ul>
            <button type="button" className="text-button dashboard-overview-link" onClick={()=>setShowOverview(true)}>数据概览 <ArrowRight size={14} aria-hidden="true"/></button>
          </>}
        </section>
      </div>
    </div>

    <section className="panel" aria-labelledby="dashboard-activity-title">
      <div className="panel-heading dashboard-panel-heading"><h2 id="dashboard-activity-title">知识库动态</h2></div>
      {isLoading?<Loading/>:!data?<p className="muted">暂无法加载知识库动态</p>:activities.length?<ul className="dashboard-activity">
        {activities.map(activity=>{
          const Icon=activity.kind==='publication'?Library:FileText;
          return <li key={activity.id}><button type="button" onClick={()=>onOpen(activity.destination)}>
            <Icon size={17} aria-hidden="true"/><span className="dashboard-activity-title"><strong>{activity.title}</strong><small>{activity.label}</small></span>
            <time dateTime={activity.created_at} title={activity.created_at}>{workbenchTime(activity.created_at)}</time><ArrowUpRight size={14} aria-hidden="true"/>
          </button></li>;
        })}
      </ul>:<Empty text="暂无知识库动态" detail="文档创建或发布后，动态会显示在这里。"/>}
    </section>

    {showOverview&&data&&<Modal title="数据概览" close={()=>setShowOverview(false)} wide>
      <dl className="dashboard-overview-counts">{Object.entries(data.counts).map(([label,count])=><div key={label}><dt>{label}</dt><dd>{count}</dd></div>)}</dl>
      <div className="dashboard-overview-charts">{Object.entries(data.charts).filter(([title])=>title!=='复杂度').map(([title,values])=><Chart key={title} title={title} values={Object.fromEntries(Object.entries(values).map(([label,value])=>[states[label]||label,value]))}/>)}</div>
    </Modal>}
  </div>;
}
