'use client';

import {useEffect,useRef,useState,type ReactNode,type RefObject} from 'react';
import {useQuery} from '@tanstack/react-query';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {api,date} from '../lib/api';
import {commentRange,indexCommentText,locateComment,selectedCommentTarget,type CommentTarget} from '../lib/comment-anchor';
import {Loading,Modal,useAction} from './ui';

export type Comment = CommentTarget & {
  id: string;
  author_id: string;
  author_name: string;
  content: string;
  created_at: string;
  workspace_id: string | null;
  version_id: string | null;
  version_label?: string | null;
};

export function useDocumentComments(endpoint: string, visible = true) {
  return useQuery({queryKey:['document-comments',endpoint],queryFn:()=>api<Comment[]>(endpoint),enabled:visible,refetchInterval:5000});
}

export function useCommentHighlights(container:RefObject<HTMLElement|null>,comments:Comment[]|undefined,selector?:string) {
  useEffect(()=>{
    const host=container.current;
    if (!host || !comments?.some(comment=>comment.quote) || !CSS.highlights || typeof Highlight==='undefined') return;
    const name='document-comment';
    const highlight=CSS.highlights.get(name)??new Highlight();
    CSS.highlights.set(name,highlight);
    let ranges:Range[]=[];
    let frame=0;

    function refresh() {
      for (const range of ranges) highlight.delete(range);
      const root=selector?host!.querySelector<HTMLElement>(selector):host;
      ranges=[];
      if (!root) return;
      const index=indexCommentText(root);
      for (const comment of comments!) {
        const range=commentRange(index,comment);
        if (range) {ranges.push(range);highlight.add(range);}
      }
    }

    const observer=new MutationObserver(()=>{cancelAnimationFrame(frame);frame=requestAnimationFrame(refresh);});
    observer.observe(host,{subtree:true,characterData:true,childList:true});
    refresh();
    return ()=>{observer.disconnect();cancelAnimationFrame(frame);for (const range of ranges) highlight.delete(range);};
  },[container,comments,selector]);
}

export function CommentCard({comment,endpoint,userId,locate,unlocated=false}: {
  comment: Comment; endpoint: string; userId: string; locate: () => boolean; unlocated?: boolean;
}) {
  const {perform} = useAction();
  const [notice,setNotice] = useState('');
  return <article className="document-comment">
    <div className="button-group"><strong>{comment.author_name}</strong><small className="muted">{date(comment.created_at)}{comment.workspace_id?' · 当前草稿':comment.version_label?' · '+comment.version_label:''}</small></div>
    {comment.quote?<blockquote>{comment.quote}</blockquote>:<small className="muted">整篇文档</small>}
    {unlocated && <small className="muted">原文待定位</small>}
    <p>{comment.content}</p>
    <div className="button-group">
      {comment.quote && <button type="button" className="text-button" onClick={()=>setNotice(locate()?'':'当前正文中未找到唯一对应的原文。')}>定位原文</button>}
      {userId===comment.author_id && <button type="button" className="text-button" onClick={()=>void perform(()=>api(endpoint+'/'+comment.id,'DELETE'),'批注已删除')}>删除批注</button>}
    </div>
    {notice && <p role="status" className="muted">{notice}</p>}
  </article>;
}

export function CommentForm({endpoint,target,beforeAdd,afterAdd,makeWhole,cancel,focus=false}: {
  endpoint: string; target: CommentTarget; beforeAdd?: () => Promise<boolean>; afterAdd: () => void;
  makeWhole: () => void; cancel?: () => void; focus?: boolean;
}) {
  const [text,setText] = useState('');
  const [busy,setBusy] = useState(false);
  const [notice,setNotice] = useState('');
  const {perform} = useAction();
  const input = useRef<HTMLTextAreaElement>(null);
  useEffect(()=>{if(focus)input.current?.focus({preventScroll:true});},[target,focus]);

  async function submit() {
    if (busy || !text.trim()) return;
    setBusy(true);
    setNotice('');
    try {
      if (beforeAdd && !(await beforeAdd())) {
        setNotice('草稿未保存，请先处理编辑器中的保存错误。');
        return;
      }
      const saved=await perform(()=>api<Comment>(endpoint,'POST',{...target,content:text}),'批注已添加');
      if (saved) {setText('');afterAdd();}
    } finally {setBusy(false);}
  }

  return <form onSubmit={event=>{event.preventDefault();void submit();}}>
    {target.quote?<div><blockquote>{target.quote}</blockquote><button type="button" className="text-button" onClick={makeWhole}>改为整篇批注</button></div>:<small className="muted">整篇文档</small>}
    {notice && <p role="status" className="notice">{notice}</p>}
    <label>批注内容<textarea ref={input} value={text} maxLength={4000} rows={3} required onChange={event=>setText(event.target.value)}/></label>
    <div className="button-group">{cancel&&<button type="button" className="secondary" disabled={busy} onClick={cancel}>取消</button>}
      <button className="primary" disabled={busy||!text.trim()}>{busy?'正在添加…':'添加批注'}</button></div>
  </form>;
}

function DocumentComments({endpoint,versionId,userId,initialTarget,close,locate,readOnly,comments}: {
  endpoint: string; versionId: string; userId: string; initialTarget: CommentTarget; close: () => void;
  locate: (target: CommentTarget) => boolean; readOnly: boolean; comments:ReturnType<typeof useDocumentComments>;
}) {
  const [target,setTarget] = useState(initialTarget);
  const {data=[],isLoading,error} = comments;
  return <Modal title="文档批注" close={close}>
    <div className="form-fields document-comments">
      {!readOnly&&<CommentForm endpoint={endpoint} target={target} makeWhole={()=>setTarget({quote:''})} afterAdd={close} focus={Boolean(initialTarget.quote)}/>}
      {isLoading?<Loading/>:error?<p className="form-error">{error.message}</p>:!data.length&&<p className="muted">暂无批注</p>}
      {data.map(comment=><CommentCard key={comment.id} comment={comment} endpoint={endpoint} userId={readOnly||comment.version_id!==versionId?'':userId} locate={()=>{
        if (!locate(comment)) return false;
        close();return true;
      }}/>) }
    </div>
  </Modal>;
}

export function DocumentContentPreview({content,versionId,userId,className,readOnly=false,followHistory=false,hideWithoutComments=false,sourcePreview,preferSource=false}: {
  content: string; versionId: string; userId: string; className: string; readOnly?: boolean; followHistory?: boolean;
  hideWithoutComments?: boolean; sourcePreview?: ReactNode; preferSource?: boolean;
}) {
  const body=useRef<HTMLElement>(null);
  const [target,setTarget]=useState<CommentTarget|null>(null);
  const [hasSelection,setHasSelection]=useState(false);
  const [sourceOverride,setSourceOverride]=useState<boolean|null>(null);
  const endpoint='/versions/'+versionId+'/comments';
  const comments=useDocumentComments(endpoint+(followHistory?'?follow_history=true':''));
  const showSource=Boolean(sourcePreview)&&(sourceOverride??(preferSource&&!comments.data?.length));
  useCommentHighlights(body,comments.data);
  useEffect(()=>{
    if (readOnly) return;
    function updateSelection() {
      const selection=window.getSelection();
      const root=body.current;
      setHasSelection(Boolean(root&&selection&&!selection.isCollapsed&&root.contains(selection.anchorNode)&&root.contains(selection.focusNode)));
    }
    document.addEventListener('selectionchange',updateSelection);
    return ()=>document.removeEventListener('selectionchange',updateSelection);
  },[readOnly]);

  if (hideWithoutComments&&!comments.data?.length) return null;
  return <div className="document-annotated-preview">
    <div className="button-group document-annotation-actions">
      {!showSource&&<button type="button" className="secondary" onMouseDown={event=>event.preventDefault()} onClick={()=>setTarget(selectedCommentTarget(body.current))}>
        {readOnly?'查看批注':hasSelection?'批注所选文字':'批注'}{comments.data?.length?`（${comments.data.length}）`:''}
      </button>}
      {!readOnly&&!showSource&&<small className="muted">选中正文文字后可添加批注</small>}
      {sourcePreview&&<button type="button" className="text-button" onClick={()=>{setSourceOverride(!showSource);setHasSelection(false);}}>
        {showSource?'查看可批注正文':'查看原始文件预览'}
      </button>}
    </div>
    <article ref={body} className={className} hidden={showSource}><ReactMarkdown remarkPlugins={[remarkGfm]}>{content||'当前无可显示的解析文本。'}</ReactMarkdown></article>
    {showSource&&<article className={className}>{sourcePreview}</article>}
    {target&&<DocumentComments endpoint={endpoint} versionId={versionId} userId={userId} initialTarget={target} close={()=>setTarget(null)} locate={comment=>locateComment(body.current,comment)} readOnly={readOnly} comments={comments}/>}
  </div>;
}
