"""Deletion scopes resolved inside the database must match the former in-memory filtering."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from tortoise import connections

from models.ai_task import AiTask
from services.creation_objects import (
    asset_task_ids, chapter_task_ids, ensure_task_scope_indexes, project_task_ids)

pytestmark = pytest.mark.asyncio


async def seed(params):
    return await AiTask.create(task_type=7, status=4, request_params=params)


def ids(*tasks):
    return {str(task.id) for task in tasks}


async def test_scope_indexes_are_created_once_and_every_scope_branch_uses_one(monkeypatch):
    await ensure_task_scope_indexes()
    connection = connections.get("default")
    created = await connection.execute_query_dict(
        "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'ai_tasks' AND name LIKE 'idx_ai_tasks_scope_%'")
    assert len(created) == 9
    await ensure_task_scope_indexes()
    assert len(await connection.execute_query_dict(
        "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'ai_tasks' AND name LIKE 'idx_ai_tasks_scope_%'")) == 9

    broken = await seed({'chapter_id': 912})
    await connection.execute_script(f"UPDATE ai_tasks SET request_params = '{{bad' WHERE id = '{broken.id}'")
    # A text novel id equals its number for project scopes only; the chapter filter needs the number.
    text_novel = await seed({'novel_id': '903', 'story_recheck_sources': [{'chapter_id': 912}]})
    queries, run = [], connection.execute_query_dict

    async def record(query, params=()):
        queries.append((query, params))
        return await run(query, params)

    monkeypatch.setattr(connection, "execute_query_dict", record)
    chapter = SimpleNamespace(id=912, novel_id=903)
    assert await chapter_task_ids({'abc'}, chapter, {7}, {9}, {4}) == []
    assert await project_task_ids(903, {905}, {906}, {907}) == [str(text_novel.id)]
    assert await asset_task_ids(907, 902) == []
    for query, params in queries:
        detail = " | ".join(row["detail"] for row in await run("EXPLAIN QUERY PLAN " + query, params))
        assert "SCAN ai_tasks" not in detail and "SCAN tasks" not in detail, detail
    used = {detail.split("USING INDEX ")[1].split(" ")[0] for detail in (
        row["detail"] for row in await run("EXPLAIN QUERY PLAN " + queries[0][0], queries[0][1]))
        if "USING INDEX idx_ai_tasks_scope_" in detail}
    assert {"idx_ai_tasks_scope_chapter_id", "idx_ai_tasks_scope_novel_id_text"} <= used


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


async def seed_reference(params, status=4):
    return await AiTask.create(task_type=2, status=status, request_params=params)


async def test_asset_scope_follows_the_variant_filter():
    asset = await seed_reference({'asset_id': 7})
    variant = await seed_reference({'asset_id': 7, 'variant_id': 2})
    other_variant = await seed_reference({'asset_id': 7, 'variant_id': 3})
    assert await seed({'asset_id': '7'})  # text never equals a number in Python
    assert await seed({'asset_id': 8})

    assert set(await asset_task_ids(7, None)) == ids(asset, variant, other_variant)
    assert await asset_task_ids(7, 2) == [str(variant.id)]
    assert await asset_task_ids(9, None) == []


async def test_asset_scope_keeps_reference_history_and_active_tasks_only():
    reference = await seed_reference({'asset_id': 7})
    active_reference = await seed_reference({'asset_id': 7}, status=2)
    active_other_type = await AiTask.create(task_type=7, status=2, request_params={'asset_id': 7})
    await seed({'asset_id': 7})  # finished non-reference history is left alone
    other_variant_active = await seed_reference({'asset_id': 7, 'variant_id': 3}, status=1)

    assert set(await asset_task_ids(7, None)) == ids(reference, active_reference, active_other_type, other_variant_active)
    assert await asset_task_ids(7, 2) == []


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
