import base64,io,zipfile
from PIL import Image
from tests.api.test_workflows import project,run,conversation,chat

FIELDS=('style','composition','palette','lighting','characters','scene','camera','sequence','avoid','reference_prompt')
def reference(client):
    out=io.BytesIO();Image.new('RGB',(40,20),'red').save(out,format='PNG')
    r=client.post('/api/style-references',json={'name':'测试画风','media_type':'image','frames':[{'at_seconds':0,'data_url':'data:image/png;base64,'+base64.b64encode(out.getvalue()).decode()}]})
    assert r.status_code==201,r.text
    item=r.json();analysis={f:'用户核查的'+f for f in FIELDS}
    item=client.patch(f"/api/style-references/{item['id']}",json={'base_version':1,'analysis':analysis,'confirmed':True}).json()
    return item

def test_confirmed_selection_is_frozen_and_deleted_source_invalidates(client):
    item=reference(client);p=project(client)
    selection=client.post(f"/api/projects/{p['id']}/style-references",json={'reference_ids':[item['id']],'facets':['style','composition']})
    assert selection.status_code==200,selection.text
    r=run(client,p)
    ctx=client.get(f"/api/runs/{r['id']}/context").json()
    assert ctx['style_reference_ids']==[item['id']]
    assert ctx['style_references_snapshot'][0]['features']=={'style':'用户核查的style','composition':'用户核查的composition'}
    assert client.delete(f"/api/style-references/{item['id']}").status_code==200
    assert client.get(f"/api/runs/{r['id']}/context").json()['valid'] is False
    assert client.post(f"/api/proposals/{r['proposal_id']}/apply",json={'base_revision':1}).status_code==409
    assert not client.get(f"/api/projects/{p['id']}/style-references").json()['reference_ids']

def test_backup_includes_reference_frames_and_restore(client,tmp_path):
    from scripts.photo_backup import restore_bundle
    item=reference(client)
    response=client.post('/api/backups');assert response.status_code==201,response.text
    download=client.get(f"/api/backups/{response.json()['id']}/download")
    path=tmp_path/'backup.zip';path.write_bytes(download.content)
    with zipfile.ZipFile(path) as archive:assert f"style-references/{item['id']}/0.jpg" in archive.namelist()
    restored=tmp_path/'restored';restore_bundle(path,restored,confirm=True)
    assert (restored/'style-references'/item['id']/'0.jpg').is_file()

def test_unconfirmed_reference_cannot_be_selected(client):
    item=reference(client);p=project(client)
    item=client.patch(f"/api/style-references/{item['id']}",json={'base_version':item['version'],'analysis':item['analysis'],'confirmed':False}).json()
    response=client.post(f"/api/projects/{p['id']}/style-references",json={'reference_ids':[item['id']],'facets':['style']})
    assert response.status_code==409,response.text
