'use client';

import {SearchSelect} from './search-select';

const optionsByColumn: Record<string, string[]> = {
  业务紧急程度: ['紧急', '高', '中', '低'],
  关注程度: ['高', '中', '低'],
  澄清结果: ['待澄清', '澄清中', '澄清结束', '已自行澄清', '无需澄清'],
  软需进展: ['待开始', '编制中', '审核中', '已完成'],
  '战略关联度-主观优先级': ['高', '中', '低'],
};

export function ledgerSuggestions(column: string, values: unknown[]) {
  if (/编号|名称|结论|备注|说明|描述|目标|时间|日期|澄清周/.test(column) && column !== '产品名称') return [];
  const history = values.flatMap(value =>
    typeof value === 'string' && value.trim() && value.length <= 80 && !/[\r\n]/.test(value) ? [value] : []);
  return [...new Set([...(optionsByColumn[column] ?? []), ...history])].slice(0, 60);
}

export function LedgerFieldInput({column, label, value, required, autoFocus, suggestions, onChange}: {
  column: string; label: string; value: string; required?: boolean; autoFocus?: boolean;
  suggestions: string[]; onChange: (value: string) => void;
}) {
  const picker = column === '澄清周' ? 'week' : /日期$/.test(column) ? 'date' : /时间$/.test(column) ? 'datetime-local' : null;
  if (picker) {
    const timeValue = value.replace(' ', 'T');
    const matches = !value || (picker === 'week' ? /^\d{4}-W(?:0[1-9]|[1-4]\d|5[0-3])$/.test(value)
      : picker === 'date' ? /^\d{4}-\d{2}-\d{2}$/.test(value)
        : /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,3})?)?$/.test(timeValue));
    if (matches) return <input type={picker} step={picker === 'datetime-local' ? '1' : undefined}
      aria-label={label} required={required} autoFocus={autoFocus}
      value={picker === 'datetime-local' ? timeValue : value} onChange={e=>onChange(e.target.value)}/>;
    return <span className="ledger-date-legacy">
      <input aria-label={label} required={required} autoFocus={autoFocus} value={value} onChange={e=>onChange(e.target.value)}/>
      <input type={picker} step={picker === 'datetime-local' ? '1' : undefined} aria-label={'选择'+column}
        value="" onChange={e=>{if(e.target.value)onChange(e.target.value);}}/>
    </span>;
  }
  if (suggestions.length) return <SearchSelect aria-label={label} required={required} autoFocus={autoFocus}
    value={value} allowCustomValue onChange={e=>onChange(e.target.value)}>
    <option value="">请选择</option>
    {suggestions.map(option=><option key={option} value={option}>{option}</option>)}
  </SearchSelect>;
  return <textarea aria-label={label} rows={/结论|备注|说明|描述|目标/.test(column)?4:2}
    required={required} autoFocus={autoFocus} value={value} onChange={e=>onChange(e.target.value)}/>;
}
