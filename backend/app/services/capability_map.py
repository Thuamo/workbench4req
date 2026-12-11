import io
import json
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException
from openpyxl import load_workbook
from openpyxl.styles import Alignment
from pydantic import Field, field_validator
from sqlalchemy import select

from ..models import Document, DocumentVersion, KnowledgeBase, uid
from ..schemas import Strict
from ..security import audit, base_allowed, can_version, digest, write_lock
from .deletion import active_filter, is_deleted
from .files import blob, isolated_parse, store, validate
from .knowledge_consolidation import Input, TARGET_BASE
from .requirement_packs import lock_requirement, pack_for, pack_sources


MAP_SHEET = '能力条目'
MAP_HEADERS = ('能力编号', '能力路径', '模块', '能力说明', '依赖规则')
HISTORY_SHEET = '需求沉淀记录'
HISTORY_HEADERS = ('需求编号', '需求包', '操作', *MAP_HEADERS, '来源资料与定位')
CHANGE_LABELS = {'add': '新增能力', 'update': '更新规则', 'dependency': '补充依赖'}


def cell_text(value):
    return ' '.join(str(value).split()) if value is not None else ''


def path_key(path):
    return ' › '.join(cell_text(part).casefold() for part in path.replace('>', '›').replace('＞', '›').split('›'))


def capability_id(path):
    return 'CAP-' + digest(path_key(path))[:12].upper()


@dataclass
class Capability:
    id: str
    path: str
    module: str
    description: str
    dependency: str
    locator: str


def map_target(db, user):
    docs = db.execute(select(Document, KnowledgeBase).join(KnowledgeBase).where(
        KnowledgeBase.name==TARGET_BASE, Document.title.contains('能力地图'), active_filter('document', Document.id)
    )).all()
    visible = [(doc, base) for doc, base in docs if base_allowed(base, user)]
    if len(visible) != 1:
        return None
    doc, base = visible[0]
    version = db.get(DocumentVersion, doc.current_version_id) if doc.current_version_id else None
    if not doc.current_version_id:
        drafts = db.scalars(select(DocumentVersion).where(DocumentVersion.document_id==doc.id,
            DocumentVersion.status=='draft', DocumentVersion.parse_status=='ready').order_by(DocumentVersion.created_at, DocumentVersion.id))
        version = next((item for item in drafts if not item.provenance.get('capability_map_update')
                        and not item.provenance.get('knowledge_consolidation') and item.filename.lower().endswith('.xlsx')
                        and can_version(db, item, user)), None)
    if version and version.parse_status=='ready' and version.filename.lower().endswith('.xlsx') and can_version(db, version, user):
        return Input(doc, version, base.name)


def workbook_entries(workbook):
    if MAP_SHEET in workbook.sheetnames:
        rows = workbook[MAP_SHEET].values
        if tuple(next(rows, ()))[:len(MAP_HEADERS)] != MAP_HEADERS:
            raise HTTPException(422, '能力条目工作表的表头与模板不一致')
        return [Capability(*(cell_text(value) for value in row[:5]), f'{MAP_SHEET} / 第 {index} 行')
                for index, row in enumerate(rows, 2) if len(row)>=5 and row[0] and row[1]]
    entries = {}
    for sheet in workbook:
        rows = sheet.values
        headers = {cell_text(value): index for index, value in enumerate(next(rows, ())) if value}
        if '功能点' not in headers or '模块' not in headers:
            continue
        inherited = {}
        for index, row in enumerate(rows, 2):
            data = {name: cell_text(row[col]) for name, col in headers.items() if col < len(row)}
            for name in ('业务环节', '模块'):
                if data.get(name):
                    inherited[name] = data[name]
            function = data.get('功能点')
            if not function:
                continue
            path = ' › '.join(dict.fromkeys(part for part in (inherited.get('业务环节'), inherited.get('模块'), function) if part))
            key = capability_id(path)
            dependency = '；'.join(data[name] for name in ('依赖/规则', '系统交互') if data.get(name))
            entries.setdefault(key, Capability(key, path, inherited.get('模块', ''), data.get('简要描述', ''),
                                               dependency, f'{sheet.title} / 第 {index} 行'))
    return list(entries.values())


def map_catalog(target):
    with blob(target.version.file_hash).open('rb') as stream:
        workbook = load_workbook(stream, read_only=True, data_only=True)
        try:
            entries = workbook_entries(workbook)
            rules = []
            for sheet in workbook:
                rows = sheet.values
                headers = {cell_text(value): index for index, value in enumerate(next(rows, ())) if value}
                if not {'模块', '规则'}.issubset(headers):
                    continue
                for index, row in enumerate(rows, 2):
                    data = {name: cell_text(row[col]) for name, col in headers.items() if col < len(row)}
                    if data.get('规则'):
                        name = ' › '.join(filter(None, [data.get('模块'), data.get('判断')])) or '依赖规则'
                        rules.append((name, data['规则'], f'{sheet.title} / 第 {index} 行'))
            return entries, rules
        finally:
            workbook.close()


class MapEdit(Strict):
    action: Literal['add', 'update', 'dependency']
    capability_id: str = Field(default='', max_length=80)
    path: str = Field(default='', max_length=500)
    module: str = Field(default='', max_length=200)
    text: str = Field(min_length=1, max_length=1800)
    source_version_id: str
    locator: str = Field(default='', max_length=300)

    @field_validator('text')
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError('请填写变更内容')
        return value.strip()


class MapDraft(Strict):
    baseline_id: str
    edits: list[MapEdit] = Field(min_length=1, max_length=50)


def draft_sources(db, user, requirement, pack_id):
    return {version.id: (doc, version) for doc, version in pack_sources(db, requirement, pack_id, user)
            if version.parse_status=='ready'}


def draft_options(db, user, requirement, pack):
    target = map_target(db, user)
    if not target:
        raise HTTPException(422, '请在业务领域知识库准备一份可访问、已解析的能力地图 Excel 作为基线')
    return {'target': {**target.describe(), 'status': target.version.status},
            'capabilities': [{'id': entry.id, 'path': entry.path, 'module': entry.module, 'description': entry.description,
                              'dependency': entry.dependency} for entry in map_catalog(target)[0]],
            'sources': [{'id': version.id, 'title': doc.title, 'label': version.label} for doc, version in
                        draft_sources(db, user, requirement, pack.id).values()]}


def prepare_edits(edits, entries, source_versions):
    changes, seen, updated = [], set(), set()
    existing_paths = {path_key(entry.path) for entry in entries.values()}
    for edit in edits:
        source = source_versions.get(edit.source_version_id)
        if not source or (edit.locator and source[1].blocks and not any(block.get('locator')==edit.locator for block in source[1].blocks)):
            raise HTTPException(422, '请选择当前需求包的资料版本及有效来源位置')
        doc, version = source
        if edit.action=='add':
            path = cell_text(edit.path)
            if not path or path_key(path) in existing_paths:
                raise HTTPException(422, '新增能力须填写唯一能力路径，已有能力请选择更新规则')
            key = capability_id(path)
        else:
            key = edit.capability_id
            if key not in entries:
                raise HTTPException(422, '请选择当前地图中的已有能力')
        identity = (key, edit.action, edit.text, edit.source_version_id, edit.locator)
        if identity in seen:
            continue
        seen.add(identity)
        if edit.action=='add':
            if key in entries:
                entries[key].description = append_lines(entries[key].description, edit.text)
            else:
                entries[key] = Capability(key, path, cell_text(edit.module), edit.text, '', '')
        elif edit.action=='update':
            entries[key].description = append_lines(entries[key].description, edit.text) if key in updated else edit.text
            updated.add(key)
        else:
            entries[key].dependency = append_lines(entries[key].dependency, edit.text)
        entry = entries[key]
        changes.append((edit.action, entry, edit.text, {
            'document_id': doc.id, 'document_version_id': version.id, 'title': doc.title, 'version': version.label,
            'locator': edit.locator or '文档正文', 'content_hash': digest(version.content),
        }))
    return changes


def append_lines(previous, new):
    return '\n'.join(dict.fromkeys(part for part in (*previous.splitlines(), *new.splitlines()) if part))


def append_text(sheet, values):
    sheet.append(values)
    for cell in sheet[sheet.max_row]:
        cell.data_type = 's'
        cell.alignment = Alignment(vertical='top', wrap_text=True)


def create_workbook(target, entries, changes, number, pack_name):
    with blob(target.version.file_hash).open('rb') as stream:
        workbook = load_workbook(stream)
        try:
            if MAP_SHEET in workbook.sheetnames:
                sheet = workbook[MAP_SHEET]
                sheet.delete_rows(1, sheet.max_row)
                append_text(sheet, MAP_HEADERS)
            else:
                sheet = workbook.create_sheet(MAP_SHEET)
                append_text(sheet, MAP_HEADERS)
            for entry in entries.values():
                append_text(sheet, (entry.id, entry.path, entry.module, entry.description, entry.dependency))
            if HISTORY_SHEET in workbook.sheetnames:
                history = workbook[HISTORY_SHEET]
                if tuple(cell.value for cell in history[1]) != HISTORY_HEADERS:
                    raise HTTPException(422, '需求沉淀记录工作表的表头与模板不一致')
            else:
                history = workbook.create_sheet(HISTORY_SHEET)
                append_text(history, HISTORY_HEADERS)
            for action, entry, text, source in changes:
                reference = f"{source['title']} · {source['version']} / {source['locator']}"
                append_text(history, (number, pack_name, CHANGE_LABELS[action], entry.id, entry.path, entry.module,
                                      text if action!='dependency' else '', text if action=='dependency' else '', reference))
            for table, widths in ((sheet, (23, 45, 22, 68, 50)), (history, (18, 24, 18, 23, 40, 22, 62, 54, 48))):
                table.freeze_panes = 'B2'
                table.auto_filter.ref = table.dimensions
                for column, width in zip('ABCDEFGHI', widths):
                    table.column_dimensions[column].width = width
            workbook.active = sheet
            output = io.BytesIO()
            workbook.save(output)
            return output.getvalue()
        finally:
            workbook.close()


def save_map_draft(db, user, requirement_id, pack_id, data):
    write_lock(db)
    requirement = lock_requirement(db, user, requirement_id)
    pack = pack_for(db, requirement.id, pack_id)
    target = map_target(db, user)
    if not target or target.version.id != data.baseline_id:
        raise HTTPException(409, '能力地图基线已变化，请重新打开沉淀草稿')
    db.scalar(select(Document.id).where(Document.id==target.document.id).with_for_update())
    db.refresh(target.document)
    if target.document.current_version_id and target.document.current_version_id != target.version.id:
        raise HTTPException(409, '能力地图基线已变化，请重新打开沉淀草稿')
    entries = {entry.id: entry for entry in map_catalog(target)[0]}
    changes = prepare_edits(data.edits, entries, draft_sources(db, user, requirement, pack.id))
    sources = [change[3] for change in changes]
    signature = digest(json.dumps([requirement.id, pack.id, data.model_dump(), sources], ensure_ascii=False, sort_keys=True))
    label = '能力沉淀-' + signature[:12]
    variants = list(db.scalars(select(DocumentVersion).where(DocumentVersion.document_id==target.document.id,
        DocumentVersion.label.startswith(label)).order_by(DocumentVersion.created_at.desc(), DocumentVersion.id)))
    for existing in variants:
        if (existing.creator_id==user.id and existing.status in ('draft','pending_review','in_review','approved')
                and existing.provenance.get('capability_map_update', {}).get('signature')==signature):
            return Input(target.document, existing, target.base_name).describe()
    if variants:
        label += '-' + uid()[:8]
    content = create_workbook(target, entries, changes, requirement.number, pack.name)
    filename = validate(content, target.version.filename)
    file_hash = store(content)
    parsed = isolated_parse(file_hash, filename)
    version = DocumentVersion(document_id=target.document.id, parent_id=target.version.id, creator_id=user.id,
        label=label, filename=filename, file_hash=file_hash, content=parsed['content'], blocks=parsed['blocks'],
        warnings=parsed['warnings'], parse_status='ready', content_hash=digest(parsed['content']),
        change_note=f'{requirement.number} · {pack.name} · {len(changes)} 项能力地图更新',
        provenance={'capability_map_update': {'requirement_id': requirement.id, 'pack_id': pack.id, 'signature': signature,
                                             'baseline_hash': target.version.file_hash},
                    'sources': sources})
    db.add(version)
    db.flush()
    draft = Input(target.document, version, target.base_name).describe()
    audit(db, user, 'knowledge.capability_map_draft', version.id, requirement_id=requirement.id, pack_id=pack.id,
          baseline_id=target.version.id, changes=len(changes))
    db.commit()
    return draft


def validate_map_publication(db, document, version):
    change = version.provenance.get('capability_map_update')
    if not change:
        return
    baseline = db.get(DocumentVersion, version.parent_id)
    if (not baseline or baseline.file_hash!=change['baseline_hash']
            or (document.current_version_id and document.current_version_id!=version.parent_id)):
        raise HTTPException(409, '能力地图基线已变化，请基于当前地图重新生成草稿')
    destination = db.get(KnowledgeBase, document.base_id)
    for reference in version.provenance['sources']:
        source = db.get(DocumentVersion, reference['document_version_id'])
        source_doc = db.get(Document, source.document_id) if source else None
        origin = db.get(KnowledgeBase, source_doc.base_id) if source_doc else None
        if (not origin or not origin.enabled or is_deleted(db, 'document', source_doc.id)
                or source.status not in ('published','superseded') or source.publish_status!='published'
                or digest(source.content)!=reference['content_hash']
                or (not origin.public and (destination.public or not set(destination.member_ids).issubset(origin.member_ids)))):
            raise HTTPException(422, '提交能力地图审核前，请使用已发布且授权范围覆盖业务领域知识库的来源版本')
