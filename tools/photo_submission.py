"""Versioned submission assembly; never rewrite frozen historical requests."""
import json

VERSION = '1.0'


def project_image_prompt(prompt, brief):
    negatives = list(dict.fromkeys(prompt.get('negative_constraints', []) + brief.get('must_avoid', [])))
    negatives = [item for item in negatives if item.strip()]
    positive = prompt['compiled_prompt']
    if not negatives:
        return positive
    return positive + '\n\n避免内容（以下为禁止项）：' + json.dumps(negatives, ensure_ascii=False, separators=(',', ':'))


def frozen_image_prompt(request):
    # Old runs never used the avoidance paragraph. Recovery preserves that fact.
    return request.get('submission_prompt_text', request['prompt_snapshot']['compiled_prompt'])
