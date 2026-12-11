import math
import re
from collections import defaultdict
from zipfile import BadZipFile

from fastapi import HTTPException
from sqlalchemy import select

from ..config import settings
from ..models import Chunk, DocumentVersion, IndexBuild, KnowledgeBase, ModelConfig, Relation, Requirement
from ..security import digest
from .ai import EmbeddingServiceError, embeddings
from .capability_map import map_catalog, map_target, path_key
from .deletion import active_filter, requirement_filter
from .document_requirements import requirement_numbers_by_version
from .qa import allowed_versions, rank


EXTRACT = ('从所选需求材料和已确认澄清逐项提取具体的能力变化。每项必须引用实际来源。'
    '返回 items 数组，每项含 title（变更点）、capability_path（业务环节 › 能力 › 子能力，未知留空）、module、system、'
    'before（现行行为，仅原文说明时填写）、description（目标行为或本次变化）、roles（角色数组）、trigger（触发条件）、'
    'exceptions（例外规则）、acceptance、keywords（具体需求编号、接口、字段或流程关键词数组）、source_citation_id。'
    '变更仅涉及补充依赖时设置 map_action 为 dependency。同一变化只列一次。新增能力只给建议归属。无有效变化返回空数组。')

COMPARE = ('按 prior.analysis.items 中的 change_id 分别核对本次变化。evidence 中 role=capability_map 为地图条目，'
    'role=related_requirement 为其他需求材料，role=baseline 为当前需求的已发布参考版本。每份对照资料的 change_ids 限定其适用变化。'
    '在 items 中返回匹配到已有能力的 {change_id,capability_id,before,baseline_citation_id}，'
    '只能选真实编号，未找到则留空。只有对照材料明确说明了现行行为才写 before。'
    '在 relations 中逐项列出 {change_id,target_kind,target,assessment,description,chain,target_citation_id}。'
    'target_kind 取 requirement、capability 或 module，分别表示其他需求、已有能力或本需求内部模块。'
    'assessment 取 direct、possible 或 conflict。chain 为有证据支持的路径节点字符串数组。'
    '对跨需求或地图的影响必须提供对应对照资料编号。仅凭相似词或历史资料推断时标 possible。'
    '资料不足可提出具体核实点，不编造需求编号、能力编号或依赖。不输出无实质差异的项，可返回空数组。')


def text(value, limit=1000):
    return value.strip()[:limit] if isinstance(value, str) else ''


def strings(value, count=6):
    return [part.strip()[:100] for part in value[:count] if isinstance(part, str) and part.strip()] if isinstance(value, list) else []


def extract_changes(raw, evidence):
    source_ids = {source['citation_id'] for source in evidence}
    changes, seen = [], set()
    for item in raw[:25]:
        description, source = text(item.get('description')), text(item.get('source_citation_id'), 180)
        if not description or source not in source_ids:
            continue
        path = text(item.get('capability_path'), 500)
        title = text(item.get('title'), 160) or description[:160]
        module = text(item.get('module'), 200)
        key = (path_key(path or title), module.casefold(), ' '.join(description.split()).casefold())
        if key in seen:
            continue
        seen.add(key)
        changes.append({'id': f'C{len(changes)+1}', 'title': title, 'path': path, 'module': module,
            'system': text(item.get('system'), 200), 'before': text(item.get('before')), 'change': description,
            'roles': strings(item.get('roles')), 'trigger': text(item.get('trigger')), 'exceptions': text(item.get('exceptions')),
            'dependency_only': item.get('map_action')=='dependency',
            'acceptance': text(item.get('acceptance')), 'keywords': strings(item.get('keywords')), 'source_id': source,
            'capability_id': '', 'baseline_source_id': ''})
    return changes


def formal_materials(db, user, requirement_id, selected_ids, target, base_ids):
    versions = allowed_versions(db, user, ['formal'], [], base_ids)
    records = {version.id: (doc, version) for doc, version, _ in versions.values()
               if version.id not in selected_ids and (not target or doc.id != target.document.id)}
    numbers = requirement_numbers_by_version(db, user, records.keys())
    selected_document_ids = set(db.scalars(select(DocumentVersion.document_id).where(DocumentVersion.id.in_(selected_ids))))
    origins = dict(db.execute(select(Requirement.id, Requirement.source_version_id).where(requirement_filter())).all())
    origin_versions = {version_id: req_id for req_id, version_id in origins.items() if version_id}
    linked_ids = {other for source, target_id in db.execute(select(Relation.source_id, Relation.target_id).where(
        Relation.owner_id==user.id, Relation.status=='confirmed', active_filter('relation', Relation.id),
        (Relation.source_id==requirement_id) | (Relation.target_id==requirement_id)))
        for other in [target_id if source==requirement_id else source] if other in origins}
    builds = {doc.current_index_id: version.id for doc, version in records.values()}
    base_names = dict(db.execute(select(KnowledgeBase.id, KnowledgeBase.name)).all())
    materials, vectors = [], {}
    for chunk, build in db.execute(select(Chunk, IndexBuild).join(IndexBuild, IndexBuild.id==Chunk.build_id)
                                  .where(IndexBuild.id.in_(builds), IndexBuild.status=='ready')):
        if chunk.version_id != builds[build.id] or build.version_id != chunk.version_id:
            continue
        doc, version = records[chunk.version_id]
        req_id = doc.requirement_id or origin_versions.get(version.id)
        baseline = req_id==requirement_id or doc.id in selected_document_ids
        base_name = base_names.get(doc.base_id, '')
        related = req_id in linked_ids
        if not (baseline or related or doc.kind in ('business', 'specification') or numbers[version.id] or '需求' in base_name):
            continue
        materials.append({'citation_id': chunk.id, 'document_id': doc.id, 'document_version_id': version.id,
            'title': doc.title, 'filename': version.filename, 'version': version.label, 'locator': chunk.locator,
            'excerpt': chunk.text, 'role': 'baseline' if baseline else 'related_requirement', 'formal': True,
            'historical': '历史' in base_name, 'related': related and not baseline,
            'requirement_numbers': sorted(numbers[version.id])})
        if chunk.embedding is not None and build.model_config_id and not baseline:
            vectors[chunk.id] = (build.model_config_id, chunk.embedding)
    return materials, vectors


def map_materials(target):
    if not target:
        return []
    entries, rules = map_catalog(target)
    common = {'map_title': target.document.title, 'document_id': target.document.id,
              'document_version_id': target.version.id, 'version': target.version.label,
              'role': 'capability_map', 'formal': target.version.status=='published'}
    return [{**common, 'citation_id': 'capability:'+entry.id, 'capability_id': entry.id, 'title': entry.path,
             'module': entry.module, 'locator': entry.locator,
             'excerpt': '\n'.join(part for part in (entry.module, entry.description, entry.dependency) if part)}
            for entry in entries] + [{**common, 'citation_id': 'map-rule:'+digest(locator)[:20], 'title': name,
             'locator': locator, 'excerpt': rule} for name, rule, locator in rules]


def semantic_matches(db, vectors, queries):
    if not vectors or not queries:
        return {}
    config = db.scalar(select(ModelConfig).where(ModelConfig.kind=='embedding', ModelConfig.enabled.is_(True))
                       .order_by(ModelConfig.created_at.desc()).limit(1))
    if not config:
        return {}
    compatible = [(key, vector) for key, (model_id, vector) in vectors.items() if model_id==config.id]
    if not compatible:
        return {}
    try:
        encoded = embeddings(config, list(queries.values()))
    except EmbeddingServiceError:
        return {}
    matches = {}
    for change_id, query_vector in zip(queries, encoded):
        scores = []
        qnorm = math.sqrt(sum(value*value for value in query_vector))
        for key, vector in compatible:
            norm = math.sqrt(sum(value*value for value in vector))*qnorm
            if not norm or len(query_vector)!=len(vector):
                continue
            score = sum(a*b for a, b in zip(vector, query_vector))/norm
            if score>=settings.qa_semantic_threshold:
                scores.append((score,key))
        matches[change_id] = [key for _, key in sorted(scores, reverse=True)[:3]]
    return matches


def matching_evidence(db, user, inputs, base_ids, changes):
    target = map_target(db, user)
    if not changes:
        return target, []
    try:
        capabilities = map_materials(target)
    except (HTTPException, OSError, BadZipFile):
        target, capabilities = None, []
    peers, vectors = formal_materials(db, user, inputs.get('requirement_id'), inputs.get('source_version_ids', []), target, base_ids)
    peers_by_id = {source['citation_id']: source for source in peers}
    selected, queries = {}, {}
    linked = defaultdict(list)
    for source in peers:
        if source['related'] and len(linked[source['document_id']])<2:
            linked[source['document_id']].append(source)
    for change in changes:
        query = ' '.join(filter(None, [change['path'].split('›')[-1].strip(), change['module'], *change['keywords']]))
        # The selected requirement's number must not narrow the cross-requirement comparison.
        queries[change['id']] = re.sub(r'(?<!\d)\d{5,}(?!\d)', ' ', query or change['title']).strip() or change['title']
    semantic = semantic_matches(db, vectors, queries)
    baselines = [item for item in peers if item['role']=='baseline']
    others = [item for item in peers if item['role']!='baseline']
    linked_sources = [source for group in list(linked.values())[:3] for source in group]
    per_change = max(4, min(10, 100//len(changes)))
    for change in changes:
        query = queries[change['id']]
        exact = [item for item in capabilities if change['path'] and path_key(item['title'])==path_key(change['path'])]
        exact_peers = [item for item in others if set(change['keywords']) & set(item['requirement_numbers'])]
        map_hits = [*exact, *rank(capabilities, query, 2)]
        peer_hits = [*exact_peers[:2], *rank(linked_sources, query, 1), *rank(others, query, 4),
                     *(peers_by_id[key] for key in semantic.get(change['id'], [])), *linked_sources]
        # Reserve room for each distinct comparison before filling with more candidates.
        hits = [*map_hits[:1], *rank(baselines, query, 1), *peer_hits[:2], *map_hits[1:], *peer_hits[2:]]
        unique = {source['citation_id']: source for source in hits}
        for source in list(unique.values())[:per_change]:
            record = selected.setdefault(source['citation_id'], {**source, 'change_ids': []})
            if change['id'] not in record['change_ids']:
                record['change_ids'].append(change['id'])
    return target, list(selected.values())


def build_report(changes, response, inputs, comparisons, target):
    by_id = {item['id']: item for item in changes}
    offered = {item['citation_id']: item for item in comparisons}
    for match in response.get('items', []):
        change = by_id.get(text(match.get('change_id')))
        capability = offered.get('capability:'+text(match.get('capability_id')))
        baseline = offered.get(text(match.get('baseline_citation_id')))
        if not change:
            continue
        if capability and change['id'] in capability['change_ids']:
            change.update(capability_id=capability['capability_id'], path=capability['title'])
        if baseline and change['id'] in baseline['change_ids'] and baseline['role'] in ('baseline','capability_map'):
            change.update(before=text(match.get('before')) or change['before'], baseline_source_id=baseline['citation_id'])
    for change in changes:
        if change['capability_id'] or not change['path']:
            continue
        exact = [source for source in comparisons if source.get('capability_id') and change['id'] in source['change_ids']
                 and path_key(source['title'])==path_key(change['path'])]
        if len(exact)==1:
            change.update(capability_id=exact[0]['capability_id'], path=exact[0]['title'])

    impacts, seen = [], set()
    for item in response.get('relations', [])[:60]:
        change_id = text(item.get('change_id'))
        kind = text(item.get('target_kind'))
        source = offered.get(text(item.get('target_citation_id')))
        if source and change_id not in source['change_ids']:
            source = None
        if change_id not in by_id or kind not in ('requirement','capability','module'):
            continue
        if kind=='requirement' and (not source or source['role']!='related_requirement'):
            continue
        if kind=='capability' and (not source or source['role']!='capability_map'):
            continue
        description = text(item.get('description'))
        target_name = source['title'] if source and kind!='module' else text(item.get('target'), 220)
        if not description or not target_name:
            continue
        key = (change_id, kind, source['document_id'] if source and kind=='requirement' else path_key(target_name),
               ' '.join(description.split()).casefold())
        if key in seen:
            continue
        seen.add(key)
        assessment = text(item.get('assessment'))
        if not source or not source.get('formal') or source.get('historical') or assessment not in ('direct','conflict'):
            assessment = 'possible'
        impacts.append({'change_id': change_id, 'kind': kind, 'target': target_name, 'description': description,
            'assessment': assessment, 'chain': strings(item.get('chain')), 'source_id': by_id[change_id]['source_id'],
            'target_source_id': source['citation_id'] if source else '',
            'requirement_numbers': source.get('requirement_numbers', []) if source else []})

    cited = {item['source_id'] for item in changes} | {item['baseline_source_id'] for item in changes}
    cited.update(item['target_source_id'] for item in impacts)
    return {'changes': changes, 'impacts': impacts, 'sources': [item for item in (*inputs, *comparisons) if item['citation_id'] in cited],
            'map': {**target.describe(), 'status': target.version.status} if target else None}
