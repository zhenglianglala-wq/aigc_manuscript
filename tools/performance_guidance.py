"""Opt-in micro-performance plan; references are examples, not model instructions."""
import json
from pathlib import Path
from functools import lru_cache

@lru_cache(maxsize=1)
def _rules():
    return json.loads((Path(__file__).resolve().parents[1]/'prompts/performance.json').read_text())

def performance_guidance(brief):
    enabled=brief.get('performance_mode','standard')=='emotional_micro'
    rules=_rules()
    return {'version':rules['version'],'enabled':enabled,'mode':brief.get('performance_mode','standard'),
            'principles':rules['principles'] if enabled else [],
            'output_contract':'使用现有story/visual/action/camera/continuity字段；关系和创作补充进入assumptions，不新增字段。',
            'scope':'可选人物情绪短镜头写作方法；未运行视频模型，不保证表演或时间精度。'}
