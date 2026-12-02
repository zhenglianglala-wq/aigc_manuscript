"""Local CPU embeddings only. Never send text to a paid/remote endpoint."""
import asyncio
from collections import OrderedDict
import hashlib
import importlib.util
import ipaddress
import math
import os
import re
import shutil
from pathlib import Path
import threading
from urllib.parse import urlparse
import httpx
from backend.store import DomainError

DEFAULT_MODEL='BAAI/bge-small-zh-v1.5'
MAX_CACHE_BYTES=500*1024*1024
_query_cache=OrderedDict()
_cache_lock=threading.RLock()
_model_lock=threading.RLock()
_models={}
_last_error=None
_ready_provider=None


def unavailable(message):
 return DomainError('SEMANTIC_UNAVAILABLE',message,503,True)


def local_url(value):
 try:
  p=urlparse(value);port=p.port or 11434
 except (ValueError,TypeError):raise unavailable('本地嵌入服务地址格式无效')
 try:loopback=ipaddress.ip_address(p.hostname).is_loopback
 except ValueError:loopback=p.hostname=='localhost'
 if p.scheme!='http' or not loopback or p.username or p.password or p.query or p.fragment or p.path not in ('','/'):
  raise unavailable('嵌入服务仅允许本机 HTTP loopback 地址；远程服务未获授权')
 host='127.0.0.1' if p.hostname=='localhost' else f'[{p.hostname}]' if ':' in p.hostname else p.hostname
 return f'http://{host}:{port}'


def configured(store=None):
 provider=os.environ.get('EMBEDDING_MODE') or 'fastembed'
 if provider not in ('fastembed','ollama','disabled'):raise unavailable('EMBEDDING_MODE 必须为 fastembed、ollama 或 disabled')
 model=os.environ.get('EMBEDDING_MODEL') or (DEFAULT_MODEL if provider=='fastembed' else 'embeddinggemma')
 base=local_url(os.environ.get('EMBEDDING_BASE_URL') or 'http://127.0.0.1:11434') if provider=='ollama' else None
 root=Path(store.path if store is not None else os.environ.get('DATA_DIR') or Path(__file__).resolve().parents[1]/'data')
 return {'provider':provider,'model':model,'base_url':base,'cache_dir':str(root/'embedding-models')}


def model_identity(config):
 identity=f"{config['provider']}:{config['model']}"
 return f"{identity}@{config['digest']}" if config.get('digest') else identity


def _provider_key(config):
 return model_identity(config),config.get('base_url')


def _ollama_name(name):
 name=name.removeprefix('registry.ollama.ai/').removeprefix('library/')
 return name if ':' in name.rsplit('/',1)[-1] else name+':latest'


async def _ollama_digest(client,config):
 name=_ollama_name(config['model'])
 tag=name.rsplit(':',1)[-1].lower()
 if tag=='cloud' or tag.endswith('-cloud'):
  raise unavailable('Ollama 云模型不能用于本地创作记忆')
 try:
  response=await client.get(local_url(config['base_url'])+'/api/tags')
  response.raise_for_status()
  models=response.json()['models']
  matches=[entry for entry in models if isinstance(entry,dict) and
           isinstance(entry.get('model') or entry.get('name'),str) and
           _ollama_name(entry.get('model') or entry['name'])==name]
 except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
  raise unavailable('无法验证本机 Ollama 模型，请确认服务已启动') from exc
 if len(matches)!=1:
  raise unavailable('本机 Ollama 中没有唯一匹配的已安装模型')
 model=matches[0]
 if model.get('remote_host') or model.get('remote_model'):
  raise unavailable('Ollama 云模型不能用于本地创作记忆')
 digest=model.get('digest')
 if not isinstance(digest,str) or not re.fullmatch(r'(?:sha256:)?[0-9a-fA-F]{64}',digest):
  raise unavailable('本机 Ollama 未返回有效的模型内容摘要')
 return digest.removeprefix('sha256:').lower()


async def resolve_model(config):
 """Freeze the identity of a mutable Ollama tag before comparing vectors."""
 if config['provider']!='ollama':
  return config
 async with httpx.AsyncClient(timeout=5,trust_env=False,follow_redirects=False) as client:
  digest=await _ollama_digest(client,config)
 return {**config,'digest':digest}


def validate_vector(value):
 if not isinstance(value,(list,tuple)) or not 1<=len(value)<=4096:raise unavailable('嵌入模型返回的向量维度无效')
 if any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) for x in value):raise unavailable('嵌入向量含无效数值')
 norm=math.sqrt(sum(x*x for x in value))
 if not math.isfinite(norm) or norm<=0:raise unavailable('嵌入向量不能为零向量')
 return [float(x)/norm for x in value]


def cache_bytes(directory):
 root=Path(directory)
 return sum(p.stat().st_size for p in root.rglob('*') if p.is_file() and not p.is_symlink()) if root.exists() else 0


def _fastembed(text,config,query):
 cache_root=Path(config['cache_dir'])
 os.environ.setdefault('HF_HOME',str(cache_root/'hf-home'))
 os.environ.setdefault('HF_XET_CACHE',str(cache_root/'hf-xet'))
 os.environ.setdefault('HF_HUB_DISABLE_XET','1')
 try:
  from fastembed import TextEmbedding
 except ImportError as exc:raise unavailable('未安装 fastembed，本地中文语义模型不可用') from exc
 key=(config['model'],config['cache_dir'])
 with _model_lock:
  if key not in _models:
   supported=next((m for m in TextEmbedding.list_supported_models() if m['model']==config['model']),None)
   if not supported or float(supported.get('size_in_GB',10))>.45:raise unavailable('请选择 fastembed 支持且小于450MB的本地嵌入模型')
   directory=Path(config['cache_dir']);directory.mkdir(parents=True,exist_ok=True)
   model_dir=directory/hashlib.sha256(config['model'].encode()).hexdigest()[:16]
   new_cache=not model_dir.exists()
   if new_cache and cache_bytes(directory)+int(float(supported.get('size_in_GB',.1))*1024**3)>MAX_CACHE_BYTES:raise unavailable('嵌入模型缓存将超过500MiB上限')
   if cache_bytes(directory)>MAX_CACHE_BYTES:raise unavailable('嵌入模型缓存已超过500MiB上限，请清理缓存')
   estimate=int(float(supported.get('size_in_GB',.1))*1024**3)
   if shutil.disk_usage(directory).free<(estimate if new_cache else 0)+64*1024*1024:raise unavailable('本地磁盘剩余空间不足以下载嵌入模型')
   from backend.storage import check_data_capacity
   from types import SimpleNamespace
   local_storage=SimpleNamespace(path=directory.parent,lock=_model_lock)
   check_data_capacity(local_storage,estimate if new_cache else 0)
   try:instance=TextEmbedding(model_name=config['model'],cache_dir=str(model_dir),threads=min(4,os.cpu_count() or 1),providers=['CPUExecutionProvider'])
   except Exception:
    if new_cache:shutil.rmtree(model_dir,ignore_errors=True)
    raise
   if cache_bytes(directory)>MAX_CACHE_BYTES:
    if new_cache:shutil.rmtree(model_dir,ignore_errors=True)
    raise unavailable('模型缓存超过500MiB上限，请清理后重试')
   try:check_data_capacity(local_storage)
   except DomainError:
    if new_cache:shutil.rmtree(model_dir,ignore_errors=True)
    raise
   # Keep one active CPU model; changing config cannot grow RAM indefinitely.
   _models.clear();_models[key]=instance
  instance=_models[key]
  # A long episode must not lose its ending through the model's token window.
  chunks=[text[i:i+350] for i in range(0,len(text),300)] if len(text)>400 else [text]
  rows=list(instance.query_embed(chunks)) if query and hasattr(instance,'query_embed') else list(instance.embed(chunks))
  result=sum(rows)/len(rows)
  return result.tolist()


async def _embed_provider(text,config,query):
 if config['provider']=='fastembed':return await asyncio.to_thread(_fastembed,text,config,query)
 if config['provider']=='ollama':
  base=local_url(config['base_url'])
  async with httpx.AsyncClient(timeout=60,trust_env=False,follow_redirects=False) as client:
   digest=await _ollama_digest(client,config)
   if digest!=config.get('digest'):
    raise unavailable('Ollama 模型版本已改变，请重试语义检索')
   response=await client.post(base+'/api/embed',json={'model':config['model'],'input':text,'truncate':False,'keep_alive':'5m'})
   if response.status_code!=200:raise unavailable('本地 Ollama 嵌入服务未就绪，请确认服务和模型已安装')
   vectors=response.json().get('embeddings')
   if not isinstance(vectors,list) or len(vectors)!=1:raise unavailable('本地嵌入服务返回格式无效')
   if await _ollama_digest(client,config)!=digest:
    raise unavailable('Ollama 模型在嵌入期间已改变，请重试语义检索')
   return vectors[0]
 raise unavailable('语义检索已显式停用')


async def embed_text(text,config=None,query=False):
 global _last_error,_ready_provider
 config=config or configured()
 if not isinstance(text,str) or not text.strip():raise unavailable('语义检索需要非空文本')
 if len(text)>16000:raise unavailable('嵌入文本超过16000字符上限')
 digest=hashlib.sha256(text.encode()).hexdigest()
 key=(*_provider_key(config),digest,bool(query))
 if query:
  with _cache_lock:
   cached=_query_cache.get(key)
   if cached:
    _query_cache.move_to_end(key);return {**cached,'vector':cached['vector'][:],'cache_hit':True}
 try:
  vector=validate_vector(await _embed_provider(text,config,query))
 except DomainError as exc:_last_error=(_provider_key(config),exc.message);raise
 except Exception as exc:
  message='本地嵌入模型运行失败，请检查模型下载与本地服务'
  _last_error=(_provider_key(config),message)
  raise unavailable(message) from exc
 _last_error=None;_ready_provider=_provider_key(config)
 result={'vector':vector,'model':model_identity(config),'dimension':len(vector),'provider':config['provider'],'content_hash':digest,'resource':'local_cpu','paid':False,'cache_hit':False}
 if query:
  with _cache_lock:
   _query_cache[key]=result
   while len(_query_cache)>128:_query_cache.popitem(last=False)
 return {**result,'vector':vector[:]}


def provider_status(config):
 key=_provider_key(config)
 error=_last_error[1] if _last_error and _last_error[0]==key else None
 loaded=key==_ready_provider and not error
 installed=importlib.util.find_spec('fastembed') is not None if config['provider']=='fastembed' else True
 return {'provider':config['provider'],'model':model_identity(config),'enabled':config['provider']!='disabled','installed':installed,'loaded':loaded,'available':loaded,'status':'disabled' if config['provider']=='disabled' else 'ready' if loaded else 'not_loaded','cache_bytes':cache_bytes(config['cache_dir']),'cache_limit_bytes':MAX_CACHE_BYTES,'query_cache_entries':len(_query_cache),'query_cache_limit':128,'error':error,'resource':'local_cpu','paid':False}
