'use client';

import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {api} from '../lib/api';
import type {Question} from '../lib/types';
import {DeleteRecordButton} from './delete-record-button';
import {RequirementQuestionForm} from './requirement-candidates';
import {Empty,Loading,useAction} from './ui';

type ClarificationItem = {
 id:string;
 description:string;
 target:string;
 reason:string;
 high_priority:boolean;
 focused:boolean;
 conclusion:string;
 conclusion_changed:boolean;
 previous_conclusions:string[];
 question_id:string|null;
 run_ids:string[];
 first_run_id:string|null;
 sources:{title:string;version:string;locator:string;excerpt:string}[];
};

type ClarificationResult = {items:ClarificationItem[];runs:{id:string}[]};

export function ClarificationList({id,packId,focusRunId,questions,readOnly}: {
 id:string;packId:string;focusRunId?:string;questions:Question[];readOnly:boolean;
}) {
 const endpoint = `/requirements/${id}/packs/${packId}/clarification-items`;
 const {data,error,isLoading}=useQuery({queryKey:['clarification-items',id,packId],
  queryFn:()=>api<ClarificationResult>(endpoint),refetchInterval:5000});
 const {perform}=useAction();
 const [filter,setFilter]=useState<'all'|'focus'|'conclusions'>('all');
 const [existing,setExisting]=useState<Question|'new'|null>(null);
 const [draft,setDraft]=useState<{id:string;text:string;original:string}|null>(null);
 const [busy,setBusy]=useState(false);

 async function update(itemId:string,changes:{focused:boolean}|{conclusion:string;expected_conclusion:string}) {
  setBusy(true);
  try {
   return await perform(()=>api(`${endpoint}/${itemId}`,'PATCH',changes),
    'conclusion' in changes?'结论已记录':changes.focused?'已标为重点':'已取消重点');
  } finally {setBusy(false);}
 }

 if(isLoading)return <Loading/>;
 if(!data)return <p className="form-error">{error?.message||'暂时无法读取澄清问题'}</p>;
 const run=data.runs.find(item=>item.id===focusRunId)||data.runs[0];
 const isNew=(row:ClarificationItem)=>!!run&&row.first_run_id===run.id;
 const isFocus=(row:ClarificationItem)=>row.focused||row.high_priority;
 const shown=data.items.filter(row=>filter==='all'||(filter==='focus'?isFocus(row):!!row.conclusion))
  .sort((a,b)=>Number(isNew(b))-Number(isNew(a))||Number(isFocus(b))-Number(isFocus(a)));
 return <>
  <div className="toolbar">
   {run&&<span className="muted small">本次发现 {data.items.filter(item=>item.run_ids.includes(run.id)).length} 条，新增 {data.items.filter(isNew).length} 条</span>}
   <div className="button-group" aria-label="澄清问题筛选">
    {([['all','全部'],['focus','重点'],['conclusions','有结论']] as const).map(([key,label])=><button type="button"
     key={key} className={filter===key?'primary':'secondary'} aria-pressed={filter===key} onClick={()=>setFilter(key)}>{label}</button>)}
   </div>
   <span className="spacer"/>
   {!readOnly&&<button className="secondary" onClick={()=>setExisting('new')}>新增澄清问题</button>}
  </div>
  {shown.length>0?<div className="table-wrap"><table className="clarification-items-table">
   <thead><tr><th scope="col">缺口</th><th scope="col">为什么值得关注</th><th scope="col">来源</th><th scope="col">结论与跟进</th></tr></thead>
   <tbody>{shown.map(row=>{
    const question=questions.find(item=>item.id===row.question_id);
    const source=row.sources[0];
    const sourceLabel=source&&[source.title,source.version,source.locator].filter(Boolean).join(' · ');
    return <tr key={row.id}>
     <td><strong>{row.description}</strong><div className="button-group clarification-labels">
      {isNew(row)&&<span className="badge">本次新增</span>}
      {row.focused?<span className="badge">重点</span>:row.high_priority&&<span className="badge">建议关注</span>}
     </div>{row.target&&<small className="muted block">建议确认对象：{row.target}</small>}</td>
     <td>{row.reason||'—'}</td>
     <td>{source?<details><summary>{sourceLabel||'查看依据'}{row.sources.length>1&&` 等 ${row.sources.length} 条`}</summary>
      {row.sources.map((entry,index)=><div key={index} className="clarification-source">
       {row.sources.length>1&&<strong>{[entry.title,entry.version,entry.locator].filter(Boolean).join(' · ')||'分析来源'}</strong>}
       {entry.excerpt&&<p>{entry.excerpt}</p>}
      </div>)}
     </details>:'—'}</td>
     <td>
      {row.conclusion&&<p className="clarification-conclusion">{row.conclusion}</p>}
      {row.conclusion_changed&&<p className="muted small">依据有变化，建议复核结论</p>}
      {row.previous_conclusions.length>0&&<details><summary>其他已记录内容</summary>
       {row.previous_conclusions.map(text=><p key={text}>{text}</p>)}
      </details>}
      {question?.feedback&&<details><summary>历史反馈</summary><p>{question.feedback}</p></details>}
      {!readOnly&&(draft?.id===row.id?<form className="clarification-conclusion-form" onSubmit={async event=>{
       event.preventDefault();
       if(busy||!draft.text.trim())return;
       if(await update(row.id,{conclusion:draft.text.trim(),expected_conclusion:draft.original}))setDraft(null);
      }}>
       <label>结论<textarea value={draft.text} maxLength={10000} rows={3} required autoFocus onChange={event=>setDraft({...draft,text:event.target.value})}/></label>
       <small className="muted">结论将供同一需求包的后续任务引用。</small>
       <div className="button-group"><button className="primary" disabled={busy||!draft.text.trim()}>保存结论</button>
        <button type="button" className="text-button" disabled={busy} onClick={()=>setDraft(null)}>取消</button></div>
      </form>:<div className="button-group">
       <button type="button" className="text-button" disabled={busy} onClick={()=>void update(row.id,{focused:!row.focused})}>
        {row.focused?'取消重点':'标为重点'}</button>
       <button type="button" className="text-button" disabled={busy} onClick={()=>setDraft({id:row.id,text:row.conclusion,original:row.conclusion})}>
        {row.conclusion?'更新结论':'记录结论'}</button>
      </div>)}
      {!readOnly&&question&&<details><summary>历史问题操作</summary><div className="button-group">
       <button className="text-button" onClick={()=>setExisting(question)}>编辑问题</button>
       <DeleteRecordButton kind="question" id={question.id} title={question.description}/>
      </div></details>}
     </td>
    </tr>;
   })}</tbody>
  </table></div>:<Empty text={filter==='all'?'暂无澄清问题':filter==='focus'?'暂无重点问题':'暂无已记录结论'}
   detail={filter==='all'?'需求缺口识别完成后，问题会自动汇总到这里。':undefined}/>}
  {existing&&<RequirementQuestionForm requirementId={id} packId={packId} question={existing==='new'?undefined:existing} close={()=>setExisting(null)}/>}
 </>;
}
