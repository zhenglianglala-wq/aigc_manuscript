import json
from copy import deepcopy
from pathlib import Path
import pytest
from tools.physics_guidance import physics_guidance,physics_review
from tools.compiler import compile_document


CASES=[
    ('跑者跃过水坑，短暂双脚离地',['support_gravity','newton_motion','fluids']),
    ('木块浮在水面',['support_gravity','fluids']),
    ('吊灯由钢索悬吊',['support_gravity']),
    ('直升机悬停',['support_gravity']),
    ('玻璃杯碰撞后破碎',['contact_collision','materials','optics']),
    ('布料被风吹起',['materials']),
    ('透明杯中的冰融化',['materials','optics','thermal']),
    ('小球在地面弹跳',['newton_motion','contact_collision']),
]


@pytest.mark.parametrize('text,expected',CASES)
def test_mechanisms_route_without_declaring_visual_success(text,expected):
    b={'description':text};before=deepcopy(b)
    plan=physics_guidance(b)
    assert set(expected)<={m['id'] for m in plan['mechanisms']}
    assert b==before and plan['verification_status']=='not_visually_verified'
    assert 'score' not in plan and 'valid' not in plan


def test_static_and_temporal_guidance_differ_and_scan_later_beats():
    brief={'description':'一个实验'}
    doc={'beats':[{'visual':'桌面','action':'等待'},{'visual':'玻璃杯','action':'碰撞后碎裂'}]}
    before=deepcopy(doc)
    photo=physics_guidance(brief,'photo')
    video=physics_guidance(brief,'video',document=doc)
    assert '单张' in photo['temporal_policy']
    assert '剪辑' in video['temporal_policy']
    assert 'contact_collision' in {m['id'] for m in video['mechanisms']}
    assert doc==before


def test_surreal_and_stylized_intent_is_not_rewritten():
    for description in ('反重力城市汽车悬浮','水彩画中跑者跳跃'):
        b={'description':description};p=physics_guidance(b,'video')
        assert b['description']==description
        assert any('保留例外' in x for x in p['principles'])
    with pytest.raises(ValueError):physics_guidance({},'audio')


def test_review_uses_actual_text_and_retains_unknown_status():
    report=physics_review({'description':'跳跃'},'纯色标题')
    assert report['questions']==[]
    report=physics_review({},'玻璃反射光')
    assert 'optics' in {q['id'] for q in report['questions']}
    assert report['verification_status']=='not_visually_verified'
    assert 'valid' not in report and 'score' not in report


def test_collision_export_keeps_impulse_and_every_phase_without_smoothing():
    beats=[{'start_second':i,'end_second':i+1,'scene_id':'table','character_ids':[],
            'visual':'小球','action':a,'camera':'固定镜头','continuity':c}
           for i,(a,c) in enumerate([('滚向木板','球在左侧'),('碰撞后突然反弹','接触木板后向左'),('小球减速','摩擦造成减速')])]
    doc=compile_document({'story':{},'beats':beats},{'prompt_profile':'motion_first_image_to_video','must_avoid':[]})
    prompt=doc['shots'][0]['prompt']
    assert prompt.index('滚向')<prompt.index('突然反弹')<prompt.index('减速')
    assert '接触木板后向左' in prompt
    assert '动作平稳连续' not in prompt and '运动衔接自然' not in prompt
    assert doc['shots'][0]['profile_version']=='1.3'
