"""Deletion scopes resolved inside the database must match the former in-memory filtering."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from models.ai_task import AiTask
from services.creation_objects import asset_task_ids, chapter_task_ids, project_task_ids

pytestmark = pytest.mark.asyncio


async def seed(params):
    return await AiTask.create(task_type=7, status=4, request_params=params)


def ids(*tasks):
    return {str(task.id) for task in tasks}


async def test_chapter_scope_matches_the_former_in_memory_filter():
    chapter = SimpleNamespace(id=12, novel_id=3)
    named = await seed({'unrelated': True})
    by_chapter = await seed({'chapter_id': 12})
    text_chapter = await seed({'chapter_id': '12'})  # text never equals a number in Python
    by_scene = await seed({'scene_id': 7})
    by_video = await seed({'video_id': 9})
    by_export = await seed({'export_id': 4})
    by_recheck = await seed({'novel_id': 3, 'story_recheck_sources': [{'chapter_id': 13}, {'chapter_id': 12}]})
    other_novel = await seed({'novel_id': 4, 'story_recheck_sources': [{'chapter_id': 12}]})
    scalar_steps = await seed({'novel_id': 3, 'story_recheck_sources': ['12']})
    project_only = await seed({'novel_id': 3})
    await seed({})
    await seed({'chapter_id': 13})

    scope = (SimpleNamespace(id=12, novel_id=3), {7}, {9}, {4})
    assert set(await chapter_task_ids({named.id, None}, *scope)) == ids(
        named, by_chapter, by_scene, by_video, by_export, by_recheck)
    assert set(await chapter_task_ids(set(), SimpleNamespace(id=12, novel_id=3), set(), set(), set())) == ids(
        by_chapter, by_recheck)
    unmatched = {str(task.id) for task in (text_chapter, other_novel, scalar_steps, project_only)}
    assert not unmatched & set(await chapter_task_ids(set(), *scope))


async def test_asset_scope_follows_the_variant_filter():
    asset = await seed({'asset_id': 7})
    variant = await seed({'asset_id': 7, 'variant_id': 2})
    other_variant = await seed({'asset_id': 7, 'variant_id': 3})
    assert await seed({'asset_id': '7'})  # text never equals a number in Python
    assert await seed({'asset_id': 8})

    assert set(await asset_task_ids(7, None)) == ids(asset, variant, other_variant)
    assert await asset_task_ids(7, 2) == [str(variant.id)]
    assert await asset_task_ids(9, None) == []


async def test_project_scope_includes_every_descendant_run():
    root = await seed({'novel_id': 3})
    text_root = await seed({'novel_id': '3'})
    chapter_task = await seed({'chapter_id': 5})
    scene_task = await seed({'scene_id': 6})
    asset_task = await seed({'asset_id': 7})
    child = await seed({'parent_task_id': str(root.id)})
    grandchild = await seed({'origin_run_id': str(child.id)})
    run_child = await seed({'origin_run_id': str(chapter_task.id)})
    assert await seed({'novel_id': 4})
    assert await seed({'parent_task_id': str(uuid4())})
    asset_child = await seed({'parent_task_id': str(asset_task.id)})

    assert set(await project_task_ids(3, {5}, {6}, {7})) == ids(
        root, text_root, chapter_task, scene_task, asset_task, child, grandchild, run_child, asset_child)
    assert await project_task_ids(103, set(), set(), set()) == []
