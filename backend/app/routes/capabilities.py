from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import AgentRun, DocumentVersion, Requirement, User
from ..security import can_version, current_user, owned
from ..services.capability_map import MapDraft, draft_options, save_map_draft
from ..services.deletion import ensure_active, is_deleted
from ..services.processing_tasks import readable_requirements, readable_tasks
from ..services.requirement_packs import pack_for


router = APIRouter(tags=['能力分析'], prefix='/requirements/{requirement_id}/packs/{pack_id}')


@router.get('/capability-analysis')
def capability_analysis(requirement_id: str, pack_id: str, run_id: str | None = None,
                        user: User=Depends(current_user), db: Session=Depends(get_db)):
    requirement = db.scalar(select(Requirement).where(Requirement.id==requirement_id, readable_requirements(user)))
    if not requirement:
        raise HTTPException(404, '业务需求不存在或无权限')
    pack = pack_for(db, requirement.id, pack_id)
    scope = func.coalesce(func.nullif(AgentRun.inputs['_requirement_pack_id'].as_string(), ''), requirement.id)
    query = readable_tasks(user, requirement.id).where(scope==pack.id, AgentRun.status=='completed',
                                                      AgentRun.inputs['_capability_analysis'].as_boolean().is_(True))
    runs = db.execute(query.with_only_columns(AgentRun.id, AgentRun.created_at)
                      .order_by(AgentRun.created_at.desc(), AgentRun.id)).all()
    selected_id = run_id or (runs[0][0] if runs else None)
    selected = db.scalar(query.where(AgentRun.id==selected_id)) if selected_id else None
    if run_id and not selected:
        raise HTTPException(404, '当前需求包没有该次能力分析')
    report = selected.result.get('capability_report') if selected else None
    if report:
        sources = []
        for source in report['sources']:
            version_id = source.get('document_version_id')
            version = db.get(DocumentVersion, version_id) if version_id else None
            if version_id and (not version or is_deleted(db,'document',version.document_id) or not can_version(db,version,user)):
                continue
            if not version_id and selected.owner_id != user.id:
                continue
            sources.append(source)
        allowed = {source['citation_id'] for source in sources}
        impacts = [item for item in report['impacts'] if not item['target_source_id'] or item['target_source_id'] in allowed]
        changes = [{**item, 'before': ''} if item['baseline_source_id'] and item['baseline_source_id'] not in allowed
                   else item for item in report['changes']]
        report = {**report, 'sources': sources, 'impacts': impacts, 'changes': changes}
        if report['map'] and selected.owner_id != user.id:
            version = db.get(DocumentVersion, report['map']['version_id'])
            if not version or is_deleted(db,'document',version.document_id) or not can_version(db,version,user):
                report['map'] = None
                report['changes'] = [{**item, 'path': '', 'capability_id': ''} if item['capability_id'] else item
                                     for item in report['changes']]
    return {'runs': [{'id': id, 'created_at': created_at} for id, created_at in runs], 'run_id': selected_id, 'report': report}


@router.get('/capability-draft')
def capability_draft_options(requirement_id: str, pack_id: str, user: User=Depends(current_user), db: Session=Depends(get_db)):
    requirement = owned(db.get(Requirement, requirement_id), user)
    ensure_active(db, 'requirement', requirement.id)
    return draft_options(db, user, requirement, pack_for(db, requirement.id, pack_id))


@router.post('/capability-draft')
def capability_draft(requirement_id: str, pack_id: str, data: MapDraft,
                     user: User=Depends(current_user), db: Session=Depends(get_db)):
    return save_map_draft(db, user, requirement_id, pack_id, data)
