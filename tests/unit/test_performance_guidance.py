from copy import deepcopy
from tools.performance_guidance import performance_guidance
from tools.compiler import compile_document


def test_micro_performance_is_explicit_and_does_not_invent_a_reference_frame():
    assert not performance_guidance({'description':'看着镜头'})['enabled']
    brief={'description':'亲人重逢，人物转身说话','performance_mode':'emotional_micro'}
    before=deepcopy(brief);plan=performance_guidance(brief)
    assert plan['enabled'] and brief==before
    assert any('没有首帧' in rule for rule in plan['principles'])
    assert any('转头、台词' in rule for rule in plan['principles'])
    assert any('剪辑建议' in rule for rule in plan['principles'])


def test_emotional_compiler_keeps_every_second_and_never_inserts_stock_actions():
    actions=['抬眼','稍作停顿','缓慢转头','开口说话','保持姿态']
    beats=[{'start_second':i,'end_second':i+1,'visual':'原场景','action':action,'camera':'固定镜头','continuity':'上一阶段延续','character_ids':['c'],'scene_id':'s'} for i,action in enumerate(actions)]
    doc={'story':{'characters':[{'id':'c','description':'成年男子'}],'scenes':[{'id':'s','description':'原房间'}]},'beats':beats}
    before=deepcopy(doc)
    result=compile_document(doc,{'style':'自然光','aspect_ratio':'16:9','must_avoid':[],'performance_mode':'emotional_micro'})
    prompt=result['shots'][0]['prompt']
    assert [prompt.index(action) for action in actions]==sorted(prompt.index(action) for action in actions)
    assert all(f'{i}–{i+1}秒' in prompt for i in range(5))
    assert '眨眼' not in prompt and '蒸汽' not in prompt
    assert doc==before
