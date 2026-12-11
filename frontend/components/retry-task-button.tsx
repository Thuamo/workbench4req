'use client';

import {useState} from 'react';
import {RefreshCw} from 'lucide-react';
import {api} from '../lib/api';
import type {Run} from '../lib/types';
import {useAction} from './ui';

export function RetryTaskButton({run}: {run: Pick<Run, 'id' | 'status' | 'retry_requested'>}) {
  const {perform}=useAction();
  const [submitting,setSubmitting]=useState(false);
  if (run.status!=='failed' && run.status!=='running') return null;

  async function retry() {
    setSubmitting(true);
    try {
      await perform(() => api(`/agent-runs/${run.id}/retry`, 'POST'), '已安排重试');
    } finally {
      setSubmitting(false);
    }
  }

  return <button type="button" className="secondary" disabled={submitting || run.retry_requested}
    onClick={() => void retry()}>
    <RefreshCw size={15} aria-hidden="true"/>
    {run.retry_requested ? '正在安排重试…' : submitting ? '正在提交…' : '重试任务'}
  </button>;
}
