import json
import unicodedata

from fastapi import HTTPException
from sqlalchemy import func, select

from ..models import DEVELOPMENT_MEMBER, AgentRun, Question, SkillVersion, now
from ..security import audit, digest
from .deletion import active_filter
from .ledger_fill import workflow
from .processing_tasks import readable_tasks
from .requirement_packs import run_pack_id


def clean(value):
    return value.strip() if isinstance(value, str) else ''


def normalized(value):
    return ' '.join(unicodedata.normalize('NFKC', clean(value)).split()).casefold()


def question_key(description, target):
    return digest(json.dumps([normalized(description).rstrip('?。'), normalized(target)], ensure_ascii=False))


def source_key(source):
    # Compare the cited text when available, including across document versions.
    return (source.get('title'), normalized(source.get('excerpt')) or source.get('document_version_id') or source.get('citation_id'))


def public_source(source):
    return {key: clean(source.get(key)) for key in ('title', 'version', 'locator')} | {
        'excerpt': clean(source.get('excerpt'))[:1800],
    }


def collect_items(db, user, requirement, pack_id):
    own = requirement.owner_id == user.id and user.role != DEVELOPMENT_MEMBER
    run_pack = func.coalesce(func.nullif(AgentRun.inputs['_requirement_pack_id'].as_string(), ''), requirement.id)
    runs = (readable_tasks(user, requirement.id).join(SkillVersion, SkillVersion.id==AgentRun.skill_version_id)
            .where(run_pack==pack_id, AgentRun.status=='completed', SkillVersion.config['workflow'].as_string()=='clarification')
            .order_by(AgentRun.created_at, AgentRun.id))
    groups = {}
    batches = []

    def group(description, target, key=None):
        key = key or question_key(description, target)
        return groups.setdefault(key, {'id': key, 'description': description, 'target': target, 'reason': '',
            'high_priority': False, 'runs': [], 'sources': {}, 'questions': [], 'evidence': []})

    for run in db.scalars(runs):
        if workflow(db.get(SkillVersion, run.skill_version_id).config) != 'clarification':
            continue
        batches.append({'id': run.id, 'created_at': run.created_at})
        citations = {source.get('citation_id'): source for source in run.citations if isinstance(source, dict)} if own and run.owner_id == user.id else {}
        items = (run.result.get('clarification') or {}).get('questions') or []
        for item in items:
            if not isinstance(item, dict) or not (description := clean(item.get('description'))):
                continue
            row = group(description, clean(item.get('target')))
            row['reason'] = clean(item.get('reason')) or row['reason']
            row['high_priority'] = item.get('blocking') is True
            if not row['runs'] or row['runs'][-1].id != run.id:
                row['runs'].append(run)
            if source := citations.get(clean(item.get('source_citation_id'))):
                stamp = digest(json.dumps(source_key(source), ensure_ascii=False))
                row['evidence'].append((run.created_at.isoformat(), stamp))
                location = (source.get('document_version_id') or source.get('citation_id'), stamp, source.get('locator'))
                row['sources'][location] = public_source(source)

    questions = db.scalars(select(Question).where(Question.requirement_id==requirement.id,
        Question.owner_id==requirement.owner_id, active_filter('question', Question.id)).order_by(Question.created_at, Question.id))
    for question in questions:
        evidence = question.evidence
        home = evidence.get('requirement_pack_id')
        if not home and evidence.get('agent_run_id'):
            origin = db.get(AgentRun, evidence['agent_run_id'])
            if origin:
                home = run_pack_id(requirement.id, origin.inputs)
        if (home or requirement.id) != pack_id:
            continue
        row = group(question.description, question.target, evidence.get('clarification_item_id'))
        row['questions'].append(question)
        if own and isinstance(evidence.get('candidate'), dict):
            candidate = evidence['candidate']
            citation_id = clean(candidate.get('source_citation_id'))
            for source in evidence.get('sources', []):
                if citation_id and isinstance(source, dict) and source.get('citation_id') == citation_id:
                    stamp = digest(json.dumps(source_key(source), ensure_ascii=False))
                    location = (source.get('document_version_id') or citation_id, stamp, source.get('locator'))
                    row['sources'].setdefault(location, public_source(source))
    return groups, list(reversed(batches))


def saved_question(row):
    return max(row['questions'], key=lambda q: (
        q.status=='confirmed' and bool(q.conclusion), q.evidence.get('conclusion_confirmed_at') or '', q.created_at, q.id
    ), default=None)


def row_record(row, own):
    question = saved_question(row)
    evidence = question.evidence if question else {}
    conclusion = question.conclusion if question and question.status=='confirmed' else ''
    confirmed_at = (evidence.get('conclusion_confirmed_at') or question.created_at.isoformat()) if conclusion else ''
    baseline = set(evidence.get('clarification_source_keys', ())) if 'clarification_source_keys' in evidence else {
        key for time, key in row['evidence'] if time <= confirmed_at
    }
    first_run = next(iter(row['runs']), None)
    return {key: row[key] for key in ('id', 'description', 'target', 'reason', 'high_priority')} | {
        'reason': (question.reason if question else '') or row['reason'],
        'run_ids': [run.id for run in row['runs']],
        'first_run_id': first_run.id if first_run and all(q.created_at >= first_run.created_at for q in row['questions']) else None,
        'sources': list(reversed(list(row['sources'].values()))) if own else [],
        'focused': bool(evidence.get('clarification_focused')),
        'conclusion': conclusion,
        'conclusion_changed': bool(conclusion and any(key not in baseline for _, key in row['evidence'])),
        'previous_conclusions': list(dict.fromkeys(q.conclusion for q in row['questions'] if q.conclusion and q.conclusion != conclusion)),
        'question_id': question.id if own and question and not evidence.get('clarification_item_id') else None,
    }


def update_item(db, user, requirement, pack_id, row, data):
    question = saved_question(row)
    previous = question.conclusion if question and question.status=='confirmed' else ''
    conclusion = data.conclusion.strip() if data.conclusion is not None else None
    if conclusion is not None and not conclusion:
        raise HTTPException(422, '请填写澄清结论')
    if conclusion is not None and data.expected_conclusion != previous and conclusion != previous:
        raise HTTPException(409, '结论已更新，请刷新后核对')
    if not question:
        question = Question(owner_id=user.id, requirement_id=requirement.id, status='reference',
            description=row['description'], target=row['target'][:100], reason=row['reason'], category='需求缺口',
            evidence={'requirement_pack_id': pack_id, 'clarification_item_id': row['id']})
        db.add(question)
    evidence = {**question.evidence, 'requirement_pack_id': pack_id}
    if data.focused is not None:
        evidence['clarification_focused'] = data.focused
    if conclusion is not None:
        if conclusion != previous or row_record(row, True)['conclusion_changed']:
            evidence.update(conclusion_confirmed_at=now().isoformat(),
                            clarification_source_keys=sorted({key for _, key in row['evidence']}))
        question.status = 'confirmed'
        question.conclusion = conclusion
    question.evidence = evidence
    db.flush()
    audit(db, user, 'question.update_clarification_item', question.id, conclusion=conclusion, previous_conclusion=previous, focused=data.focused)
    db.commit()
