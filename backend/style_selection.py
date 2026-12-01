"""Explicit selection of confirmed reference features for each workspace."""
from typing import Literal
from pydantic import BaseModel,Field,ConfigDict
from backend.store import DomainError,now

FACETS=('style','composition','palette','lighting','characters','scene','camera','sequence')
class Selection(BaseModel):
    model_config=ConfigDict(extra='forbid')
    reference_ids:list[str]=Field(default_factory=list,max_length=3)
    facets:list[Literal['style','composition','palette','lighting','characters','scene','camera','sequence']]=Field(default_factory=lambda:['style','composition'],max_length=8)


def selection_id(product,project_id):return product+':'+project_id


def build_style_snapshot(store,product,project_id):
    selection=store.get('style_selection',selection_id(product,project_id),False)
    if not selection:return []
    budget=6000;out=[]
    for rid in selection['reference_ids']:
        ref=store.get('style_reference',rid,False)
        if not ref or not ref.get('confirmed') or not ref.get('analysis'):continue
        features={}
        for facet in selection['facets']:
            text=ref['analysis'].get(facet,'')[:min(1000,budget)]
            if text:features[facet]=text;budget-=len(text)
        if features:out.append({'id':ref['id'],'version':ref['version'],'name':ref['name'],'features':features})
    return out


def register_style_selection_routes(app,store):
    def project(product,pid):return store.get('project' if product=='video' else 'photo_project',pid)
    def read(product,pid):
        project(product,pid)
        saved=store.get('style_selection',selection_id(product,pid),False) or {'reference_ids':[],'facets':['style','composition']}
        # Deleted and unconfirmed sources are omitted from the editable selection.
        return {'reference_ids':[rid for rid in saved['reference_ids'] if (store.get('style_reference',rid,False) or {}).get('confirmed')],'facets':saved['facets']}
    def write(product,pid,body):
        with store.tx():
            project(product,pid)
            ids=list(dict.fromkeys(body.reference_ids))
            for rid in ids:
                ref=store.get('style_reference',rid)
                if not ref.get('confirmed') or not ref.get('analysis'):raise DomainError('REFERENCE_CONFIRM_REQUIRED','请先编辑并确认参考分析',409)
            store.put('style_selection',{'id':selection_id(product,pid),'project_id':pid if product=='video' else None,'photo_project_id':pid if product=='photo' else None,'reference_ids':ids,'facets':list(dict.fromkeys(body.facets)),'updated_at':now()})
            return read(product,pid)
    @app.get('/api/projects/{project_id}/style-references')
    def video_read(project_id:str):return read('video',project_id)
    @app.post('/api/projects/{project_id}/style-references')
    def video_write(project_id:str,body:Selection):return write('video',project_id,body)
    @app.get('/api/photo-projects/{project_id}/style-references')
    def photo_read(project_id:str):return read('photo',project_id)
    @app.post('/api/photo-projects/{project_id}/style-references')
    def photo_write(project_id:str,body:Selection):return write('photo',project_id,body)
