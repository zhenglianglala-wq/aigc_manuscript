"""Local physical-process writing plan. Does not observe pixels or solve dynamics."""
import json
import re
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _rules():
    return json.loads((Path(__file__).resolve().parents[1]/'prompts/physics.json').read_text())


def physics_guidance(brief, medium='photo', instruction='', document=None):
    if medium not in ('photo','video'):
        raise ValueError('Unsupported medium')
    rules=_rules()
    # Route across every beat, not just the first second. Camera prose is
    # excluded from mechanism matching to avoid confusing pan with dynamics.
    text=' '.join([brief.get('description',''), ' '.join(brief.get('must_include',[])), instruction])
    if document:
        text+=' '+' '.join(b.get('visual','')+' '+b.get('action','') for b in document.get('beats',[]))
    mechanisms=[]
    for item in rules['mechanisms']:
        match=re.search(item['match'],text,re.I)
        if match:
            mechanisms.append({k:item[k] for k in ('id','name','law','write','question')})
            mechanisms[-1]['trigger']=match.group(0)
    temporal=('照片只选择一个可见动作阶段，不在单张图里强塞完整的起跳、飞行和落地；速度和加速度通常无法由单张照片确认。'
              if medium=='photo' else
              '视频在已有时长内描述初态、原因/接触、响应和后续状态，阶段顺序完整且不凭空加戏；只要求同一连续镜头内的时序，剪辑/跳时是例外。')
    return {'version':rules['version'],'medium':medium,'mechanisms':mechanisms,
            'principles':list(rules['principles']), 'temporal_policy':temporal,
            'output_contract':('在现有照片字段中写可见证据，新增假设放assumptions，不新增Schema字段。'
                               if medium=='photo' else
                               '初始设定写story；逐秒visual/action/continuity写已有实体的原因和响应。重写保留锁定字段及范围，不修改已确认story，不新增Schema字段。'),
            'verification_status':'not_visually_verified',
            'scope':'本地物理写作指导与人工核查问题；关键词路由，不是物理仿真或视觉验证。'}


def physics_review(brief, text, medium='photo'):
    # Inspect the actual candidate, not the ideal brief, for relevant review
    # questions. No pass/fail is inferred from the presence of physics words.
    plan=physics_guidance({'description':text,'must_include':[]},medium)
    return {'version':plan['version'],'verification_status':plan['verification_status'],
            'questions':[{'id':m['id'],'label':m['name'],'trigger':m['trigger'],'question':m['question']}
                         for m in plan['mechanisms']],
            'temporal_policy':plan['temporal_policy'],'scope':plan['scope']}
