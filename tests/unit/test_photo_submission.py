from tools.photo_submission import project_image_prompt, frozen_image_prompt


def test_project_submission_preserves_boundaries_and_does_not_mutate_positive():
    p={'compiled_prompt':'球底接触地面。','negative_constraints':['人物','手','引号"与\n换行']}
    b={'must_avoid':['人物','Logo']}
    actual=project_image_prompt(p,b)
    assert actual=='球底接触地面。\n\n避免内容（以下为禁止项）：["人物","手","引号\\\"与\\n换行","Logo"]'
    assert p['compiled_prompt']=='球底接触地面。'
    assert p['negative_constraints']==['人物','手','引号"与\n换行']


def test_frozen_submission_and_legacy_recovery_never_recompile():
    snapshot={'compiled_prompt':'  原文\n不要人物  ','negative_constraints':['新增禁止项']}
    legacy={'prompt_snapshot':snapshot,'brief_snapshot':{'must_avoid':['后来改变']}}
    assert frozen_image_prompt(legacy)=='  原文\n不要人物  '
    assert frozen_image_prompt({**legacy,'submission_prompt_text':'冻结提交'})=='冻结提交'
    assert project_image_prompt({'compiled_prompt':'主体','negative_constraints':[]},{})=='主体'
