"""Local-owner preferences and resumable navigation; never resumes model tasks."""
from typing import Literal
from pydantic import Field
from backend.schemas import Strict
from backend.store import DomainError

WORKSPACE_VIEWS={
    'video':frozenset(('story','timeline','checks','memory','history','runs','references','settings')),
    'photo':frozenset(('prompt','image','history','runs','settings')),
}

PREFERENCE_DEFAULTS={
    'theme':'light','reduce_motion':False,'solid_material':False,
    'photo_style':'写实摄影','photo_aspect_ratio':'1:1','photo_direction':'faithful',
    'video_performance_mode':'standard',
}

class PreferencesPatch(Strict):
    theme: Literal['light','dark'] | None = None
    reduce_motion: bool | None = None
    solid_material: bool | None = None
    photo_style: str | None = Field(default=None,min_length=1,max_length=200)
    photo_aspect_ratio: Literal['1:1','3:2','2:3'] | None = None
    photo_direction: Literal['faithful','cinematic','commercial'] | None = None
    video_performance_mode: Literal['standard','emotional_micro'] | None = None

class WorkspacePatch(Strict):
    project_id: str | None = Field(default=None,min_length=1,max_length=128)
    conversation_id: str | None = Field(default=None,min_length=1,max_length=128)
    view: str | None = Field(default=None,min_length=1,max_length=80)
    side: Literal['edit','chat'] | None = None

def read_preferences(store):
    record=store.get('preferences','owner',False) or {}
    # Public preferences are an explicit allowlist; configuration never joins here.
    return {key:record.get(key,value) for key,value in PREFERENCE_DEFAULTS.items()}

def workspace_default(product):
    return {'product':product,'project_id':None,'conversation_id':None,'view':'story' if product=='video' else 'prompt','side':'edit'}

def clean_workspace(store,product,state):
    result={**workspace_default(product),**state,'product':product}
    if result['view'] not in WORKSPACE_VIEWS[product]:result['view']=workspace_default(product)['view']
    project_id=result['project_id'];project=None
    if project_id:project=store.get('project' if product=='video' else 'photo_project',project_id,False)
    if project_id and not project:
        result.update(project_id=None,conversation_id=None)
    conversation_id=result['conversation_id']
    if conversation_id:
        c=store.get('conversation',conversation_id,False)
        if product!='video' or not project or not c or c['project_id']!=project_id:result['conversation_id']=None
    return {key:result[key] for key in workspace_default(product)}

def register_workspace_routes(app,store):
    @app.get('/api/preferences')
    def preferences():return read_preferences(store)

    @app.patch('/api/preferences')
    def update_preferences(body:PreferencesPatch):
        with store.tx():
            data=read_preferences(store);data.update(body.model_dump(exclude_none=True))
            store.put('preferences',{'id':'owner','owner_id':'local-owner',**data});return data

    @app.get('/api/workspace-state/{product}')
    def workspace(product:Literal['video','photo']):
        with store.tx():
            saved=store.get('workspace_state',product,False) or {}
            state=clean_workspace(store,product,saved)
            store.put('workspace_state',{'id':product,'owner_id':'local-owner',**state});return state

    @app.patch('/api/workspace-state/{product}')
    def update_workspace(product:Literal['video','photo'],body:WorkspacePatch):
        with store.tx():
            saved=store.get('workspace_state',product,False) or {}
            state=clean_workspace(store,product,saved);changes=body.model_dump(exclude_unset=True)
            for key in ('view','side'):
                if changes.get(key,False) is None:changes.pop(key)
            if 'project_id' in changes and changes['project_id']!=state['project_id'] and 'conversation_id' not in changes:changes['conversation_id']=None
            if changes.get('view',state['view']) not in WORKSPACE_VIEWS[product]:raise DomainError('INVALID_VIEW','此产品不支持该工作区视图',422)
            candidate={**state,**changes};project_id=candidate['project_id'];conversation_id=candidate['conversation_id']
            if project_id and not store.get('project' if product=='video' else 'photo_project',project_id,False):raise DomainError('INVALID_REFERENCE','工作区项目不存在或不属于此产品',422)
            if conversation_id:
                c=store.get('conversation',conversation_id,False)
                if product!='video' or not project_id or not c or c['project_id']!=project_id:raise DomainError('INVALID_REFERENCE','工作区会话不属于当前视频项目',422)
            store.put('workspace_state',{'id':product,'owner_id':'local-owner',**candidate});return candidate
