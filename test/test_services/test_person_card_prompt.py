"""角色设定卡提示词：任务模板精简、角色只用结构化字段、固定 16:9。"""
import json

import pytest

from prompts.creation_standards import render_asset_design
from prompts.reference import is_complete_reference_prompt
from prompts.skill_pack import SkillSnapshot, snapshot_skills
from prompts.text_tasks import render_asset_fields

DESIGN = '当代中国中年男性，高精度3D半写实国漫CG，暖米白纯背景，无文字水印。'


def _contract(language):
    return json.loads(SkillSnapshot.model_validate(snapshot_skills()).read('asset_contract'))[language]


def _fields(language, omitted=()):
    return {field: f'{field}设定' for field in _contract(language)['person']['fields'] if field not in omitted}


@pytest.mark.parametrize('language, design, omitted', [
    ('zh', DESIGN, ('时代基底', '耳饰', '头身比')),
    ('en', 'A middle-aged man, warm beige background.', ('Era', 'Ear accessories', 'Head-to-body ratio')),
])
def test_person_card_uses_plain_structured_fields_only(language, design, omitted):
    snapshot = SkillSnapshot.model_validate(snapshot_skills())
    fields = _fields(language)
    expected = '\n'.join(f'{name}：{value}' for name, value in fields.items()
                        if name not in omitted[1:])
    for prompt in (
        render_asset_design(design, fields, 'person', snapshot, language, '9:16'),
        render_asset_fields(design, fields, _contract(language)['person'], '9:16', 'person'),
    ):
        task, heading, body = prompt.split('\n\n')
        assert task == _contract(language)['person']['task']
        assert '16:9' in task and '{' not in task
        assert heading == _contract(language)['person']['heading']
        assert body == expected
        assert design.split('，')[0] not in prompt and '**' not in prompt
        assert omitted[1] not in prompt and omitted[2] not in prompt
        assert omitted[0] in prompt
        assert is_complete_reference_prompt(prompt)


def test_person_without_structured_fields_keeps_free_text_design():
    snapshot = SkillSnapshot.model_validate(snapshot_skills())
    prompt = render_asset_design(DESIGN, {}, 'person', snapshot, 'zh', '16:9')
    assert prompt.split('\n\n') == [_contract('zh')['person']['task'], '角色描述：', DESIGN]


def test_scene_and_props_keep_marked_fields_and_free_text():
    snapshot = SkillSnapshot.model_validate(snapshot_skills())
    for kind in ('scene', 'item'):
        specification = _contract('zh')[kind]
        fields = {field: f'{field}设定' for field in specification['fields']}
        prompt = render_asset_design('自由描述', fields, kind, snapshot, 'zh', '16:9')
        assert '自由描述' in prompt
        assert all(f'**{field}**：{field}设定' in prompt for field in specification['fields'])


def test_complete_person_prompt_with_current_task_is_returned_unchanged():
    snapshot = SkillSnapshot.model_validate(snapshot_skills())
    existing = _contract('zh')['person']['task'] + '\n\n角色描述：\n黑衣少年'
    assert render_asset_design(existing, {'脸型': '清瘦'}, 'person', snapshot, 'zh', '16:9') == existing
