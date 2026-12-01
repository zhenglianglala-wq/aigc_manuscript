"""Version-bound episode retrieval; network/model work always precedes DB writes."""
import hashlib
import math
import os
from backend.store import DomainError,now
from tools.embeddings import configured,embed_text,provider_status


def body_hash(memory):return hashlib.sha256(memory.get('content','').encode()).hexdigest()


def eligible(memory,owner,project_id):
 return bool(memory and memory.get('owner_id','local-owner')==owner and memory.get('status')=='confirmed' and memory.get('memory_type')=='episode' and memory.get('content','').strip() and (memory.get('scope')=='user' or memory.get('scope')=='project' and memory.get('project_id')==project_id))


def episodes(store,project_id):
 owner=store.project(project_id).get('owner_id','local-owner')
 return [m for m in store.list('memory') if eligible(m,owner,project_id)]


def index_record(store,memory_id):
 if hasattr(store,'get_embedding'):return store.get_embedding(memory_id)
 if hasattr(store,'upsert_embedding'):
  # PG adapter exposes SQL metadata lookup separately from ranked retrieval.
  getter=getattr(store,'embedding_record',None)
  if getter:return getter(memory_id)
 return store.get('memory_embedding',memory_id,False)


async def index_memory(store,memory):
 """Call in a background job, outside tx. Commit only the still-current body."""
 if getattr(store.conn,'in_transaction',False):raise DomainError('SEMANTIC_TRANSACTION','嵌入计算不能在数据库事务内执行',500)
 identifier=memory['id'];live=store.get('memory',identifier,False)
 if not eligible(live,memory.get('owner_id','local-owner'),memory.get('project_id')):
  with store.tx():
   if hasattr(store,'delete_embedding'):store.delete_embedding(identifier)
   else:store.delete('memory_embedding',identifier)
  return {'status':'removed','id':identifier}
 config=configured(store)
 if config['provider']=='disabled':return {'status':'skipped','id':identifier}
 vector=await embed_text(live['content'],config=config,query=False)
 record={'id':identifier,'owner_id':live.get('owner_id','local-owner'),'scope':live['scope'],'project_id':live.get('project_id'),'memory_version':live['version'],'content_hash':body_hash(live),'model':vector['model'],'dimension':vector['dimension'],'vector':vector['vector'],'updated_at':now()}
 with store.tx():
  current=store.get('memory',identifier,False)
  if not current or current.get('version')!=live['version'] or body_hash(current)!=record['content_hash'] or not eligible(current,record['owner_id'],record['project_id']):return {'status':'stale','id':identifier}
  if hasattr(store,'upsert_embedding'):store.upsert_embedding(record)
  else:store.put('memory_embedding',record)
 return {'status':'indexed','id':identifier,'model':record['model'],'dimension':record['dimension'],'version':record['memory_version']}


async def prepare_query(store,project_id,focus):
 if not episodes(store,project_id):return None
 config=configured(store)
 if config['provider']=='disabled':return None
 if not focus.strip():focus=store.project(project_id).get('brief',{}).get('description','')
 return await embed_text(focus,config=config,query=True)


def threshold():
 try:value=float(os.environ.get('EMBEDDING_MIN_SCORE') or '.55')
 except ValueError:raise DomainError('SEMANTIC_UNAVAILABLE','EMBEDDING_MIN_SCORE 必须是0至1之间的数值',503)
 if not math.isfinite(value) or not 0<=value<=1:raise DomainError('SEMANTIC_UNAVAILABLE','EMBEDDING_MIN_SCORE 必须是0至1之间的数值',503)
 return value


def retrieve_episodes(store,project_id,focus,limit=5,prepared_query=None):
 """Synchronous transaction-safe selection from an already frozen query vector."""
 owner=store.project(project_id).get('owner_id','local-owner');limit=max(0,min(int(limit),5))
 metadata={'status':'empty','method':'cosine','model':None,'dimension':None,'threshold':threshold(),'matched':[],'resource':'local_cpu','paid':False}
 live={m['id']:m for m in episodes(store,project_id)}
 if not live or limit==0:return [],metadata
 if configured(store)['provider']=='disabled':return [],{**metadata,'status':'skipped','reason':'EMBEDDING_MODE=disabled'}
 if not prepared_query:raise DomainError('SEMANTIC_UNAVAILABLE','语义查询尚未在事务外准备，不能使用关键词替代',503,True)
 q=prepared_query;metadata.update(status='ready',model=q['model'],dimension=q['dimension'],query_cache_hit=q.get('cache_hit',False))
 if hasattr(store,'search_embeddings'):
  candidates=store.search_embeddings(q['vector'],q['model'],q['dimension'],owner,project_id,limit=200)
 else:
  candidates=[]
  for record in store.list('memory_embedding'):
   if record.get('model')!=q['model'] or record.get('dimension')!=q['dimension'] or record.get('owner_id')!=owner:continue
   if record.get('scope')!='user' and record.get('project_id')!=project_id:continue
   vector=record['vector'];denom=math.sqrt(sum(x*x for x in vector)*sum(x*x for x in q['vector']))
   if denom:candidates.append({**record,'score':sum(a*b for a,b in zip(vector,q['vector']))/denom})
  candidates.sort(key=lambda row:(-row['score'],row['id']))
 selected=[]
 for record in candidates:
  memory=live.get(record['id'])
  if not memory or memory['version']!=record['memory_version'] or body_hash(memory)!=record['content_hash'] or record['score']<metadata['threshold']:continue
  selected.append({**memory,'semantic_score':record['score'],'semantic_version':memory['version'],'content_hash':record['content_hash']})
  metadata['matched'].append({'id':memory['id'],'score':record['score'],'version':memory['version'],'reason':'cosine_similarity','model':q['model']})
  if len(selected)>=limit:break
 return selected,metadata


async def prepare_retrieval(store,project_id,focus):
 memories=episodes(store,project_id)
 if not memories:return [],{'status':'empty','method':'cosine','matched':[],'model':None,'dimension':None,'paid':False,'resource':'local_cpu'}
 config=configured(store)
 if config['provider']=='disabled':return [],{'status':'skipped','reason':'EMBEDDING_MODE=disabled','method':'cosine','matched':[],'model':None,'dimension':None,'paid':False,'resource':'local_cpu'}
 expected=config['provider']+':'+config['model']
 for memory in memories:
  record=index_record(store,memory['id'])
  if not record or record.get('model')!=expected or record.get('memory_version')!=memory['version'] or record.get('content_hash')!=body_hash(memory):await index_memory(store,memory)
 frozen=await prepare_query(store,project_id,focus)
 return retrieve_episodes(store,project_id,focus,prepared_query=frozen)


def semantic_status(store):
 config=configured(store);state=provider_status(config)
 memories=[m for m in store.list('memory') if m.get('status')=='confirmed' and m.get('memory_type')=='episode']
 indexed=0
 for memory in memories:
  record=index_record(store,memory['id'])
  if record and record.get('model')==state['model'] and record.get('memory_version')==memory['version'] and record.get('content_hash')==body_hash(memory):indexed+=1
 return {**state,'confirmed_episodes':len(memories),'indexed':indexed,'pending':len(memories)-indexed,'threshold':threshold(),'limit':5}


async def reindex_memories(store):
 results=[]
 for memory in store.list('memory'):
  if memory.get('status')=='confirmed' and memory.get('memory_type')=='episode':results.append(await index_memory(store,memory))
 return {'results':results,'status':semantic_status(store)}
