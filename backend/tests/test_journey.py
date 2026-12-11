from datetime import datetime
from sqlalchemy import select
from app.db import SessionLocal
from app.models import AgentRun, Audit, Document, DocumentVersion, KnowledgeBase, RequirementContext, Question
from test_editing_workflow import fixture_run, start_protocol_run


def test_task_stays_independent_until_explicit_requirement_association(setup):
    member,run_id=start_protocol_run(setup)
    run=member.get('/agent-runs/'+run_id).json()
    assert run['requirement_id'] is None and member.get('/requirements').json()==[]
    assert member.get('/work-items').json()[0]['destination']=={'page':'task','id':run_id}
    with SessionLocal() as db:
        run=db.get(AgentRun,run_id);run.status='completed'
        run.result={'workflow':'specification','sections':[{'title':'正文','content':'测试正文'}],'analysis':{'items':[{'title':'原子功能','tags':{}}]}}
        db.commit()
    saved=member.post('/agent-runs/'+run_id+'/save',json={'base_id':setup[1],'title':'测试文档','label':'V1.0','content':'确认正文'})
    assert saved.status_code==200,saved.text
    assert saved.json()['requirement_id'] is None
    requirement=member.post('/requirements',json={'number':'BUSINESS-1','title':'明确的业务需求'}).json()
    parent_id=requirement['id']
    assert member.put('/processing-tasks/'+run_id+'/requirement',json={'requirement_id':parent_id,'expected_revision':1}).status_code==200
    child=member.post('/agent-runs/'+run_id+'/save-requirements',json={'selected_indices':[0],'confirm':True}).json()['requirements'][0]
    assert child['kind']=='detail' and child['parent_id']==parent_id
    workspace=member.get('/requirements/'+parent_id+'/workspace').json()
    assert workspace['requirement']['kind']=='business'
    assert workspace['children'][0]['id']==child['id']
    assert workspace['stage']['code']=='version_confirmed'
    assert setup[0]['other'][0].get('/requirements/'+parent_id+'/workspace').status_code==404
    assert setup[0]['other'][0].get('/work-items').json()==[]


def test_draft_revisions_block_other_tab_and_late_autosave(setup):
    member,base,run_id,_=fixture_run(setup)
    path='/agent-runs/'+run_id
    draft={'content':'本页编辑','base_id':base,'label':'V1.0','title':'并发编辑','expected_editor_revision':0}
    assert member.put(path+'/document-draft',json=draft).json()['revision']==1
    assert member.put(path+'/document-draft',json={**draft,'content':'旧页面覆盖'}).status_code==409
    assert member.post(path+'/save',json=draft).status_code==409
    assert member.get(path).json()['result']['editor_draft']['content']=='本页编辑'
    assert member.post(path+'/save',json={**draft,'expected_editor_revision':1}).status_code==200
    assert member.put(path+'/document-draft',json={**draft,'expected_editor_revision':1}).status_code==409
    assert 'editor_draft' not in member.get(path).json()['result']


def test_workspace_review_and_notification_destinations_are_authorized(setup):
    clients,_=setup
    member,base,run_id,requirement=fixture_run(setup)
    saved=member.post('/agent-runs/'+run_id+'/save',json={'base_id':base,'title':'审核动线','label':'V1.0','content':'确认正文'}).json()
    review=member.post('/versions/'+saved['id']+'/submit',json={'reviewer_ids':[clients['review_a'][1]],'note':'流程测试'})
    assert review.status_code==200,review.text
    workspace=member.get('/requirements/'+requirement['id']+'/workspace').json()
    assert workspace['stage']['code']=='reviewing'
    assert workspace['reviews'][0]['id']==review.json()['id']
    task=next(run for run in workspace['runs'] if run['id']==run_id)
    assert task['output_documents']==[{'document_id':saved['document_id'],'version_id':saved['id'],
                                      'title':'审核动线','label':'V1.0'}]
    reviewer=clients['review_a'][0]
    review_id=review.json()['id']
    item=next(item for item in reviewer.get('/work-items').json() if item['destination']['id']==review_id)
    assert item['stage']=='review_todo' and item['requirement_numbers']==[requirement['number']]
    assert item['requirements']==[{key:requirement[key] for key in ('id','number','title')}]
    assert item['updated_at']==item['created_at']
    notifications=reviewer.get('/notifications').json()
    assert any(n['destination'] and n['destination']['page'] in ('reviews','document') for n in notifications)
    assert clients['other'][0].get('/notifications').json()==[]
    if notifications:
        assert clients['other'][0].post('/notifications/'+notifications[0]['id']+'/read').status_code==404
    added=reviewer.post(f"/versions/{saved['id']}/comments",json={'quote':'确认正文','content':'请补全规则依据'})
    assert added.status_code==200,added.text
    dashboard=member.get('/dashboard').json()
    assert sum(dashboard['requirement_progress'].values())==1
    assert dashboard['activity'] and all(event['destination']['page']=='document' for event in dashboard['activity'])
    task_id=reviewer.get('/reviews/'+review_id).json()['tasks'][0]['id']
    assert reviewer.post('/review-tasks/'+task_id+'/decision',json={'decision':'returned','comment':'补全规则依据'}).status_code==200
    returned=next(item for item in member.get('/work-items').json() if item['stage']=='returned')
    assert returned['requirement_numbers']==[requirement['number']]
    assert returned['updated_at']>returned['created_at']
    assert returned['destination']=={'page':'reviews','id':review_id}


def test_home_knowledge_activity_respects_library_access_and_shows_the_first_publication(setup):
    clients,_=setup
    owner,owner_id=clients['member']
    reader=clients['other'][0]
    first_publication=datetime(2026,10,1,4)
    with SessionLocal() as db:
        public=KnowledgeBase(name='公开资料',public=True)
        private=KnowledgeBase(name='内部资料',public=False,member_ids=[owner_id])
        db.add_all([public,private])
        db.flush()

        def publish(base,title):
            doc=Document(owner_id=owner_id,base_id=base.id,title=title)
            db.add(doc)
            db.flush()
            version=DocumentVersion(document_id=doc.id,creator_id=owner_id,label='V1.0',filename='guide.txt',file_hash='test',
                                    status='published',publish_status='published')
            db.add(version)
            db.flush()
            doc.current_version_id=version.id
            return doc.id,version.id

        document_id,version_id=publish(public,'共享指引')
        publish(private,'内部指引')
        db.add(Document(owner_id=owner_id,base_id=public.id,title='未发布草稿'))
        db.add_all([Audit(action='version.publish',resource_id=version_id,created_at=stamp)
                    for stamp in (first_publication,datetime(2026,10,2,4))])
        db.commit()

    events=reader.get('/dashboard').json()['activity']
    assert len(events)==1 and events[0]['kind']=='publication'
    assert events[0]['created_at']==first_publication.isoformat()
    assert events[0]['destination']=={'page':'document','id':version_id,'document_id':document_id}
    assert {event['title'] for event in owner.get('/dashboard').json()['activity']}=={'共享指引','内部指引','未发布草稿'}


def test_changed_clarification_warns_without_overwriting_document(setup):
    member,base,run_id,requirement=fixture_run(setup)
    q=member.post('/clarification/questions',json={'description':'保存期限','category':'业务规则','requirement_id':requirement['id']}).json()
    saved=member.post('/agent-runs/'+run_id+'/save',json={'base_id':base,'title':'澄清追踪','label':'V1.0','content':'原确认正文'}).json()
    changed=member.patch('/clarification/questions/'+q['id'],json={'description':q['description'],'category':q['category'],'requirement_id':requirement['id'],'status':'confirmed','conclusion':'保留三年','evidence':{}})
    assert changed.status_code==200,changed.text
    workspace=member.get('/requirements/'+requirement['id']+'/workspace').json()
    assert workspace['needs_revision'] is True
    assert workspace['unresolved_questions']==0
    with SessionLocal() as db:
        assert db.get(DocumentVersion,saved['id']).content=='原确认正文'


def test_manual_state_cannot_claim_unpublished_document_is_published(setup):
    member=setup[0]['member'][0]
    assert member.post('/requirements',json={'number':'P-1','title':'非法发布','state':'published'}).status_code==422
    requirement=member.post('/requirements',json={'number':'P-1','title':'正常登记'}).json()
    assert member.patch('/requirements/'+requirement['id']+'?expected_revision=1',json={'number':'P-1','title':'非法编制','state':'specified'}).status_code==422
    assert member.patch('/requirements/'+requirement['id']+'?expected_revision=1',json={'number':'P-1','title':'正常确认','state':'confirmed'}).status_code==200
