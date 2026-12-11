from sqlalchemy import select
from app.db import SessionLocal
from app.models import DocumentVersion, KnowledgeItem, KnowledgeRevision, Requirement
from conftest import ready_source
from test_workbench import upload, publish


def test_confirmed_knowledge_revision_search_and_snapshot(setup):
    clients,base=setup
    member,admin=clients['member'][0],clients['admin'][0]
    version=upload(setup,text='业务规则来源：对处理记录保持追溯')
    publish(setup,version)
    data={'name':'处理追溯规则','kind':'business_rule','content':'知识检索专用术语甲：追溯原始状态','locator':version['blocks'][0]['locator'],'reason':'测试确认','source_version_id':version['id']}
    item=admin.post('/knowledge-bases/'+base+'/items',json=data)
    assert item.status_code==200,item.text
    snapshot=admin.post('/knowledge-bases/'+base+'/snapshots',json={'name':'知识固定测试'}).json()
    revision=admin.post('/knowledge-items/'+item.json()['id']+'/revisions',json={**data,'content':'知识检索专用术语乙：新知识修订'}).json()
    current=member.get('/search',params={'q':'知识检索专用术语乙'}).json()
    assert any(row.get('knowledge_revision_id')==revision['id'] for row in current)
    historical=member.get('/search',params={'q':'知识检索专用术语甲','snapshot_id':snapshot['id']}).json()
    assert any(row.get('knowledge_item_id')==item.json()['id'] and row['knowledge_revision_id']!=revision['id'] for row in historical)
    assert all(row.get('knowledge_revision_id')!=revision['id'] for row in historical)
    admin.post('/knowledge-items/'+item.json()['id']+'/deprecate')
    current=member.get('/search',params={'q':'知识检索专用术语乙'}).json()
    assert not any(row.get('knowledge_item_id')==item.json()['id'] for row in current)
    historical=member.get('/search',params={'q':'知识检索专用术语甲','snapshot_id':snapshot['id']}).json()
    assert any(row.get('knowledge_item_id')==item.json()['id'] for row in historical)


def test_knowledge_and_review_lists_show_requirement_numbers(setup):
    clients, base = setup
    member, _ = clients['member']
    reviewer, reviewer_id = clients['review_a']
    version_id = ready_source(setup)
    unlinked_version_id = ready_source(setup)
    with SessionLocal() as db:
        document_id = db.get(DocumentVersion, version_id).document_id
        unlinked_document_id = db.get(DocumentVersion, unlinked_version_id).document_id
        db.add(Requirement(owner_id=clients['other'][1], number='PRIVATE-100', title='私有需求', source_version_id=version_id))
        db.commit()

    direct = member.post('/requirements', json={'number': 'REQ-DIRECT', 'title': '文档归属'}).json()
    source = member.post('/requirements', json={
        'number': 'REQ-SOURCE', 'title': '需求来源', 'source_version_id': version_id,
    }).json()
    packed = member.post('/requirements', json={'number': 'REQ-PACK', 'title': '需求包关联'}).json()
    metadata = member.patch(f'/documents/{document_id}', json={
        'title': '需求资料', 'kind': 'business', 'requirement_id': direct['id'],
    })
    assert metadata.status_code == 200, metadata.text
    for requirement in (direct, packed):
        path = f"/requirements/{requirement['id']}"
        pack = member.post(path + '/packs', json={'name': '需求资料包'}).json()
        linked = member.post(f"{path}/packs/{pack['id']}/stages/clarification/documents", json={'version_ids': [version_id]})
        assert linked.status_code == 200, linked.text

    expected = [direct['number'], packed['number'], source['number']]
    documents = {doc['id']: doc['requirement_numbers'] for doc in member.get('/documents', params={'base_id': base}).json()}
    assert documents[document_id] == expected
    assert documents[unlinked_document_id] == []

    for submitted_id in (version_id, unlinked_version_id):
        response = member.post(f'/versions/{submitted_id}/submit', json={'reviewer_ids': [reviewer_id]})
        assert response.status_code == 200, response.text
    reviews = {row['version_id']: row['document']['requirement_numbers'] for row in reviewer.get('/reviews?scope=mine').json()}
    assert reviews == {version_id: expected, unlinked_version_id: []}
