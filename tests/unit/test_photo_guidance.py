from agents.photo_fixture import make_prompt
from tools.photo_guidance import scene_guidance
from workflows.photo import compile_photo_prompt


def brief(description, style='写实摄影'):
    return {'description': description, 'style': style, 'aspect_ratio': '1:1',
            'must_include': [], 'must_avoid': []}


def test_profiles_follow_actual_subject_and_keep_input_untouched():
    b=brief('一名成年女子双手抱橘猫，窗外街道清晰')
    before={**b,'must_include':list(b['must_include'])}
    g=scene_guidance(b)
    assert g['profiles']==['person']
    assert b==before
    assert scene_guidance(brief('银色金属瓶盖的香水瓶'))['profiles']==['material']
    assert 'motion' in scene_guidance(brief('成年人跨过积水，定格跃步瞬间'))['profiles']


def test_stylized_medium_does_not_receive_photography_default():
    g=scene_guidance(brief('咖啡杯海报，准确标题春日来信','扁平矢量插画'))
    assert 'typography' in g['profiles']
    assert not any('采用写实摄影时' in c for c in g['checks'])


def test_explicit_medium_in_brief_or_edit_overrides_default_routing():
    for b,instruction in ((brief('水彩插画海报'),''),(brief('咖啡杯'),'改为水彩插画')):
        assert not any('采用写实摄影时' in c for c in scene_guidance(b,instruction=instruction)['checks'])
    assert any('采用写实摄影时' in c for c in scene_guidance(brief('写实照片，不要动漫'))['checks'])


def test_compilation_cleans_boundaries_without_changing_title_or_style():
    b=brief('纯色背景，浅景深，标题“春日来信”')
    p=make_prompt(b)
    p.update(subject='一杯拿铁。',environment='纯色背景。',camera='浅景深。',
             details='标题准确为“春日来信”。')
    result=compile_photo_prompt(p,b)
    assert '。。' not in result['compiled_prompt']
    for field in ('subject','environment','camera','details'):
        assert result[field]==p[field]
    assert '纯色背景。' in result['compiled_prompt']
    assert '浅景深。' in result['compiled_prompt']
    assert '标题准确为“春日来信”。' in result['compiled_prompt']


def test_compiler_preserves_action_and_distinct_repeated_spatial_constraints():
    b=brief('跃步瞬间双脚离地，右手撑伞')
    p=make_prompt(b)
    p.update(subject=b['description'],composition='苹果在左，杯子在右',
             details='苹果在左，笔记本在右')
    result=compile_photo_prompt(p,b)['compiled_prompt']
    assert b['description'] in result
    assert '苹果在左，杯子在右' in result
    assert '苹果在左，笔记本在右' in result


def test_detail_policy_preserves_explicit_choices_and_limits_optional_additions():
    b=brief('柔和光，局部特写，仅一盏钢索悬挂灯，桌面留白')
    g=scene_guidance(b)
    assert g['version']=='1.2'
    assert '不默认添加' in g['detail_policy']['default']
    assert '不限制用户硬约束数量' in g['detail_policy']['selection']
    assert 'assumptions' in g['detail_policy']['additions']
    assert '裁切要求优先' in g['detail_policy']['framing']
    assert any('柔光' in c for c in g['checks'])
    assert b['description'].endswith('桌面留白')
