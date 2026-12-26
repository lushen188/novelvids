"""Shared object lifecycle and ordering for page actions and agent transactions."""

from utils.messages import localized_message

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
import json
import re

from tortoise import connections
from tortoise.expressions import F
from tortoise.query_utils import Prefetch
from tortoise.transactions import in_transaction
from tortoise.timezone import localtime

from models.ai_task import AiTask
from models.asset import Asset
from models.asset_variant import AssetVariant
from models.chapter import Chapter
from models.novel import Novel
from models.scene import Scene
from models.video import Video
from utils.enums import AiTaskTypeEnum, TaskStatusEnum


OBJECT_MODELS = {"asset": Asset, "variant": AssetVariant, "scene": Scene, "chapter": Chapter, "project": Novel}
ACTIVE_TASK_STATUSES = [TaskStatusEnum.pending, TaskStatusEnum.queued, TaskStatusEnum.running]

# Every task row carries a large request_params document, so deletion scopes are
# resolved by SQLite instead of loading the whole table into memory. The scope
# expressions are indexed by ensure_task_scope_indexes(); SQLite only uses such an
# index while the query spells the expression exactly as it was indexed.
_SCOPE_PATHS = ("novel_id", "chapter_id", "scene_id", "video_id", "export_id", "asset_id", "variant_id")
_LINK_PATHS = ("parent_task_id", "origin_run_id")


def _matches(expression: str, values) -> tuple[str, list]:
    """A chunked IN over any SQL expression; an empty value set matches nothing."""
    values = list(values)
    if not values:
        return "0", []
    chunks = [values[index:index + 900] for index in range(0, len(values), 900)]
    return " OR ".join(f"({expression}) IN ({','.join('?' * len(chunk))})" for chunk in chunks), values


def _json_value(path: str, *, text: bool = False) -> str:
    """A request_params value compared the way Python equality treats it.

    Plain values only match numbers; ``text`` compares the string form, so stored
    numbers and strings of the same digits both match, as ``str()`` does in Python.
    An index expression has to reject malformed documents itself, so no scope
    clause relies on another clause being evaluated first.
    """
    value = f"json_extract(request_params, '$.{path}')"
    if text:
        return f"CAST(CASE WHEN json_valid(request_params) THEN {value} END AS TEXT)"
    return (f"CASE WHEN json_valid(request_params) AND json_type(request_params, '$.{path}') "
            f"IN ('integer', 'real', 'true') THEN {value} END")


def _link_value(path: str) -> str:
    """A parent link in its string form, as the in-memory filter compares ``str()`` values."""
    return _json_value(path, text=True)


async def ensure_task_scope_indexes() -> None:
    """Index the request_params values that deletion scopes filter on (SQLite only)."""
    connection = connections.get("default")
    if connection.capabilities.dialect != "sqlite":
        return
    columns = {row["name"] for row in await connection.execute_query_dict("PRAGMA table_info(ai_tasks)")}
    if "request_params" not in columns:
        return
    existing = {row["name"] for row in await connection.execute_query_dict(
        "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'ai_tasks'")}
    # Built one at a time: creating an index on a large table holds the write lock.
    indexes = [(path, _link_value(path)) for path in _LINK_PATHS]
    indexes += [(path, _json_value(path, text=path == "novel_id")) for path in _SCOPE_PATHS]
    for path, expression in indexes:
        name = f"idx_ai_tasks_scope_{path}" + ("_text" if path == "novel_id" else "")
        if name not in existing:
            await connection.execute_script(f'CREATE INDEX IF NOT EXISTS "{name}" ON "ai_tasks" ({expression})')


async def _task_ids(query: str, params: list) -> list[str] | None:
    """Run a scope query inside SQLite; other databases return None for in-memory filtering."""
    connection = connections.get("default")
    if connection.capabilities.dialect != "sqlite":
        return None
    return [row["id"] for row in await connection.execute_query_dict(query, params)]


def _parts(expression: str, values) -> list[tuple[str, list]]:
    """An indexed IN clause per chunk of values; an empty value set yields no clause."""
    values = list(values)
    chunks = [values[index:index + 900] for index in range(0, len(values), 900)]
    return [(f"({expression}) IN ({','.join('?' * len(chunk))})", chunk) for chunk in chunks]


def _matches(expression: str, values) -> tuple[str, list]:
    """A chunked IN over any SQL expression; an empty value set matches nothing."""
    parts = _parts(expression, values)
    return " OR ".join(clause for clause, _ in parts) or "0", [value for _, chunk in parts for value in chunk]


def _union(parts: list[tuple[str, list]]) -> tuple[str, list]:
    """A query selecting the rows of any clause; each branch can use its own index."""
    return " UNION ".join(f'SELECT "id" FROM "ai_tasks" WHERE {clause}' for clause, _ in parts), \
        [value for _, chunk in parts for value in chunk]


async def chapter_task_ids(task_ids, chapter, scene_ids, video_ids, export_ids) -> list[str] | None:
    """Database form of ``creative_deletion._chapter_task`` for one chapter."""
    # One branch per indexed scope: a single OR over them would scan the whole table.
    parts = [part for expression, values in (
        ('"id"', {str(value) for value in task_ids if value is not None}),
        (_json_value("chapter_id"), {chapter.id}),
        (_json_value("scene_id"), scene_ids),
        (_json_value("video_id"), video_ids),
        (_json_value("export_id"), export_ids),
    ) for part in _parts(expression, values)]
    # Story rechecks belong to the chapter's project; the text match uses the index and
    # the numeric match keeps the strict equality of the in-memory filter.
    sources = "json_each(CASE WHEN json_valid(request_params) THEN request_params END, '$.story_recheck_sources')"
    parts.append((f"{_json_value('novel_id', text=True)} = ? AND {_json_value('novel_id')} = ? AND EXISTS "
                  f"(SELECT 1 FROM {sources} step WHERE step.type = 'object' "
                  f"AND json_extract(step.value, '$.chapter_id') = ?)", [str(chapter.novel_id), chapter.novel_id, chapter.id]))
    query, params = _union(parts)
    return await _task_ids(query, params)


async def asset_task_ids(asset_id: int, variant_id=None) -> list[str] | None:
    """Ids of the tasks that generated one asset, or one of its variants."""
    clauses, params = [], []
    scopes = [("asset_id", asset_id)]
    if variant_id is not None:
        scopes.append(("variant_id", variant_id))
    for path, value in scopes:
        clause, values = _matches(_json_value(path), {value})
        clauses.append(clause)
        params += values
    # Only reference-image history is cleaned and only active tasks are cancelled.
    clauses.append(f'("task_type" = ? OR "status" IN ({",".join("?" * len(ACTIVE_TASK_STATUSES))}))')
    params += [AiTaskTypeEnum.reference_image.value, *(status.value for status in ACTIVE_TASK_STATUSES)]
    return await _task_ids(f'SELECT "id" FROM "ai_tasks" WHERE {" AND ".join(clauses)}', params)


async def project_task_ids(novel_id: int, chapter_ids, scene_ids, asset_ids) -> list[str] | None:
    """Ids of a project's tasks, extended with every descendant run of those tasks."""
    parts = [part for expression, values in (
        (_json_value("novel_id", text=True), {str(novel_id)}),
        (_json_value("chapter_id"), chapter_ids),
        (_json_value("scene_id"), scene_ids),
        (_json_value("asset_id"), asset_ids),
    ) for part in _parts(expression, values)]
    anchors, params = _union(parts)
    # Children are looked up through the parent-link indexes, so a request_params
    # document is only parsed for the rows a branch has already selected.
    children = " UNION ".join(
        f'SELECT "tasks"."id" FROM related, "ai_tasks" "tasks" WHERE {_link_value(path)} = related."id"'
        for path in _LINK_PATHS)
    query = f'WITH RECURSIVE related("id") AS ({anchors} UNION {children}) SELECT "id" FROM related'
    return await _task_ids(query, params)


class CreationNameConflict(ValueError):
    """A creation collision is a resolvable business state, not a model retry."""

    def __init__(self, kind: str, target):
        self.existing = {'kind': kind, 'id': target.id,
                         'name': target.canonical_name if kind == 'asset' else target.name,
                         'state': 'archived' if target.deleted_at else 'active'}
        super().__init__('同名设定已存在；已移除的对象不能通过创建操作覆盖')

    def result(self) -> dict:
        return {'status': 'needs_resolution', 'reason': 'name_conflict', 'existing': self.existing,
                'saved': False, 'message': '同名对象已移除，请告知用户选择恢复原对象或换名创建；无需重复查询活动目录。'
                if self.existing['state'] == 'archived' else '同名对象已存在，请读取并使用现有对象；不要重复创建。'}


@asynccontextmanager
async def project_write(novel_id: int, *, include_deleted: bool = False):
    """Serialize dependent writes on PostgreSQL and acquire SQLite's write lock."""
    async with in_transaction() as connection:
        projects = Novel.with_deleted() if include_deleted else Novel.all()
        changed = await projects.filter(id=novel_id).using_db(connection).update(updated_at=F("updated_at"))
        if not changed:
            raise ValueError(localized_message('项目不存在'))
        yield connection


class CreationObjects:
    def __init__(self, novel_id: int):
        self.novel_id = novel_id

    @staticmethod
    async def recovery_version(target) -> str:
        values = {name: getattr(target, name) for name in target._meta.db_fields
                  if name not in {'deleted_at', 'updated_at', 'sequence', 'metadata'}}
        # Fresh use_tz objects use UTC; database reads use the configured local timezone.
        # Match the existing persisted-row representation to preserve issued versions.
        values = {name: localtime(value) if isinstance(value, datetime) and value.tzinfo else value
                  for name, value in values.items()}
        values['metadata'] = {key: value for key, value in (target.metadata or {}).items() if key != '_removal'}
        if isinstance(target, Scene):
            # Include archived bindings too: restoring must not hide a removed
            # dependency or silently accept a historical relation being changed.
            values['asset_ids'] = await Asset.with_deleted().filter(scenes__id=target.id).order_by('id').values_list('id', flat=True)
        return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()

    async def get(self, kind: str, object_id: int, *, include_deleted: bool = False):
        model = OBJECT_MODELS.get(kind)
        if model is None:
            raise ValueError(localized_message('不支持的创作对象'))
        if kind == "project":
            if object_id != self.novel_id:
                raise ValueError(localized_message('当前项目内不存在该对象，或对象已被移除'))
            query = Novel.with_deleted() if include_deleted else Novel.all()
            target = await query.filter(id=self.novel_id).first()
            if target is None:
                raise ValueError(localized_message('当前项目内不存在该对象，或对象已被移除'))
            return target
        query = model.with_deleted() if include_deleted and kind != "chapter" else model.all()
        scope = {"chapter__novel_id": self.novel_id} if kind == "scene" else (
            {"asset__novel_id": self.novel_id, "asset__deleted_at__isnull": True} if kind == "variant" else {"novel_id": self.novel_id})
        target = await query.filter(id=object_id, **scope).first()
        if target is None:
            raise ValueError(localized_message('当前项目内不存在该对象，或对象已被移除'))
        return target

    async def chapter(self, chapter_id: int) -> Chapter:
        chapter = await Chapter.get_or_none(id=chapter_id, novel_id=self.novel_id)
        if chapter is None:
            raise ValueError(localized_message('章节不属于当前项目'))
        return chapter

    async def active_assets(self, asset_ids: list[int]) -> list[Asset]:
        if len(asset_ids) != len(set(asset_ids)):
            raise ValueError(localized_message('不能重复绑定同一设定'))
        assets = await Asset.filter(id__in=asset_ids, novel_id=self.novel_id)
        if len(assets) != len(asset_ids):
            raise ValueError(localized_message('引用设定不存在、已移除或不属于当前项目'))
        return assets

    async def create_setting(self, values: dict) -> Asset:
        existing = await Asset.with_deleted().filter(novel_id=self.novel_id, asset_type=values['asset_type'], canonical_name=values['canonical_name']).first()
        if existing:
            raise CreationNameConflict('asset', existing)
        created = await Asset.create(novel_id=self.novel_id, **values)
        await created.refresh_from_db()
        return created

    async def create_variant(self, asset_id: int, values: dict) -> AssetVariant:
        await self.get('asset', asset_id)
        existing = await AssetVariant.with_deleted().filter(asset_id=asset_id, name=values['name']).first()
        if existing:
            raise CreationNameConflict('variant', existing)
        created = await AssetVariant.create(asset_id=asset_id, **values)
        await created.refresh_from_db()
        return created

    @staticmethod
    def rename_reference_values(fields: dict, old: str, new: str, *, variant: str | None = None) -> dict:
        # Asset renames include its qualified variant references. Variant renames
        # match the complete parent#variant token; prose and similar names stay intact.
        pattern = re.compile(r'@\{' + re.escape(old) + (r'(?=[#}])' if variant is None else r'\}'))
        replacement = '@{' + new + ('}' if variant is not None else '')
        def rewrite(value):
            if isinstance(value, str):
                return pattern.sub(lambda _: replacement, value)
            if isinstance(value, list):
                return [rewrite(item) for item in value]
            if isinstance(value, dict):
                return {key: rewrite(item) for key, item in value.items()}
            return value
        return {key: rewrite(value) for key, value in fields.items() if key in {'prompt', 'prompt_params', 'description'} and rewrite(value) != value}

    async def bind_assets(self, scene: Scene, asset_ids: list[int]) -> None:
        assets = await self.active_assets(asset_ids)
        await scene.assets.clear()
        if assets:
            await scene.assets.add(*assets)

    async def validate_variant_bindings(self, asset_ids: list[int], bindings: dict):
        if not isinstance(bindings, dict):
            raise ValueError(localized_message('形态绑定格式无效'))
        from services.video.asset_resolver import variant_selection_ids
        for raw_asset_id, selection in bindings.items():
            try:
                asset_id = int(raw_asset_id)
                identifiers = variant_selection_ids(selection)
            except (ValueError, TypeError):
                raise ValueError(localized_message('形态绑定标识无效')) from None
            await self.active_assets([asset_id])
            if asset_id not in asset_ids:
                raise ValueError(localized_message('绑定形态不存在、已移除或不属于出镜设定'))
            for variant_id in identifiers:
                if variant_id is not None and not await AssetVariant.filter(
                    id=variant_id, asset_id=asset_id, asset__novel_id=self.novel_id, asset__deleted_at__isnull=True).exists():
                    raise ValueError(localized_message('绑定形态不存在、已移除或不属于出镜设定'))

    async def _ordered(self, chapter_id: int) -> list[Scene]:
        await self.chapter(chapter_id)
        return await Scene.filter(chapter_id=chapter_id).order_by("sequence", "id")

    @staticmethod
    async def _resequence(scenes: list[Scene]) -> None:
        changed = [(scene, index) for index, scene in enumerate(scenes, 1) if scene.sequence != index]
        # Negative IDs reserve distinct slots for both archived rows and moves.
        # All active public positions are positive and contiguous after the transaction.
        for scene, _ in changed:
            await Scene.filter(id=scene.id).update(sequence=-scene.id)
        for scene, index in changed:
            await Scene.filter(id=scene.id).update(sequence=index, updated_at=datetime.now(timezone.utc))
            scene.sequence = index

    @staticmethod
    def _insert_position(scenes: list[Scene], after_id: int | None) -> int:
        if after_id is None:
            return len(scenes)
        if after_id == 0:
            return 0
        for index, scene in enumerate(scenes):
            if scene.id == after_id:
                return index + 1
        raise ValueError(localized_message('插入位置的分镜不在当前章节，或已被移除'))

    async def create_scene(self, chapter_id: int, *, after_id: int | None, values: dict) -> Scene:
        scenes = await self._ordered(chapter_id)
        position = self._insert_position(scenes, after_id)
        # Use an unoccupied active position before shifting the complete order.
        scene = await Scene.create(chapter_id=chapter_id, sequence=max([s.sequence for s in scenes], default=0) + 1, **values)
        scenes.insert(position, scene)
        await self._resequence(scenes)
        await scene.refresh_from_db()
        return scene

    async def move_scene(self, scene: Scene, *, after_id: int | None) -> None:
        if after_id == scene.id:
            raise ValueError(localized_message('不能把分镜移动到自身之后'))
        scenes = [item for item in await self._ordered(scene.chapter_id) if item.id != scene.id]
        scenes.insert(self._insert_position(scenes, after_id), scene)
        await self._resequence(scenes)
        await scene.refresh_from_db()

    async def ensure_idle(self, kind: str, target, *, current_storyboard_task=None) -> None:
        if kind == 'project':
            for task in await AiTask.filter(status__in=ACTIVE_TASK_STATUSES, task_type=AiTaskTypeEnum.project_analysis):
                if (task.request_params or {}).get('novel_id') == self.novel_id:
                    raise ValueError(localized_message('项目分析任务仍在执行中'))
            return
        if kind == 'chapter':
            for task in await AiTask.filter(status__in=ACTIVE_TASK_STATUSES, task_type__in=[AiTaskTypeEnum.extraction, AiTaskTypeEnum.storyboard]):
                if (task.request_params or {}).get('chapter_id') == target.id:
                    raise ValueError(localized_message('本集仍有任务执行中'))
            return
        if kind == "scene" and await Video.filter(scene_id=target.id, status__in=ACTIVE_TASK_STATUSES).exists():
            raise ValueError(localized_message('该分镜仍有生成任务，请先停止或等待完成'))
        task_types = [AiTaskTypeEnum.reference_image, AiTaskTypeEnum.storyboard] if kind != "scene" else [AiTaskTypeEnum.video, AiTaskTypeEnum.storyboard]
        # Request JSON has different schemas across existing task types. Only
        # inspect active generation tasks and never copy credentials into errors.
        tasks = await AiTask.filter(status__in=ACTIVE_TASK_STATUSES, task_type__in=task_types).values('id', 'task_type', 'request_params')
        for task in tasks:
            if current_storyboard_task and task['id'] == current_storyboard_task.id and task['task_type'] == AiTaskTypeEnum.storyboard.value and current_storyboard_task.request_params.get('chapter_id') == getattr(target, 'chapter_id', None):
                continue
            params = task['request_params'] or {}
            if kind == 'scene':
                matches = params.get('scene_id') == target.id or (
                    task['task_type'] == AiTaskTypeEnum.storyboard and params.get('chapter_id') == target.chapter_id)
            else:
                matches = params.get('asset_id') == (target.asset_id if kind == 'variant' else target.id)
                if task['task_type'] == AiTaskTypeEnum.storyboard and params.get('novel_id') == self.novel_id:
                    matches = True
            if matches:
                raise ValueError(localized_message('该对象仍有生成任务，请先停止或等待完成'))

    async def variant_references(self, variant: AssetVariant) -> list[Scene]:
        scenes = await Scene.filter(assets__id=variant.asset_id, chapter__novel_id=self.novel_id).only(
            'id', 'chapter_id', 'sequence', 'description', 'metadata').prefetch_related(
                Prefetch('chapter', Chapter.all().only('id', 'number')))
        result = []
        for scene in scenes:
            selected = (scene.metadata or {}).get('asset_variant_ids') or {}
            explicit = selected.get(str(variant.asset_id), selected.get(variant.asset_id))
            from services.video.asset_resolver import variant_selection_ids
            bound = str(variant.asset_id) in selected or variant.asset_id in selected
            if (bound and variant.id in variant_selection_ids(explicit)) or (not bound and scene.chapter.number in (variant.chapter_numbers or [])):
                result.append(scene)
        return result

    async def archive(self, kind: str, object_id: int, *, current_storyboard_task=None) -> dict:
        """Called under project_write. Retain rows, media and archived relations."""
        target = await self.get(kind, object_id)
        await self.ensure_idle(kind, target, current_storyboard_task=current_storyboard_task)
        snapshot: dict = {'content_version': await self.recovery_version(target)}
        if kind == 'asset':
            if await Scene.filter(assets__id=target.id).exists():
                raise ValueError(localized_message('设定仍被分镜引用，请先明确并处理引用范围'))
            variants = await AssetVariant.filter(asset_id=target.id)
            snapshot['variant_ids'] = [variant.id for variant in variants]
            snapshot['variant_versions'] = {str(variant.id): await self.recovery_version(variant) for variant in variants}
        elif kind == 'variant':
            if await self.variant_references(target):
                raise ValueError(localized_message('该形态仍被分镜引用，请先调整对应分镜的形态绑定'))
        else:
            snapshot['sequence'] = target.sequence
            ordered = await self._ordered(target.chapter_id)
            index = next(index for index, scene in enumerate(ordered) if scene.id == target.id)
            snapshot['after_id'] = ordered[index - 1].id if index else 0
        now = datetime.now(timezone.utc)
        snapshot['deleted_at'] = now.isoformat()
        values = {'deleted_at': now, 'updated_at': now}
        values['metadata'] = {**(target.metadata or {}), '_removal': snapshot}
        if kind == 'scene':
            values['sequence'] = -target.id
        await type(target).filter(id=target.id).update(**values)
        if kind == 'asset':
            await AssetVariant.filter(asset_id=target.id).update(deleted_at=now, updated_at=now)
        if kind == 'scene':
            await self._resequence(await self._ordered(target.chapter_id))
        return snapshot

    async def restore(self, kind: str, object_id: int, snapshot: dict | None = None):
        target = await self.get(kind, object_id, include_deleted=True)
        snapshot = snapshot or (target.metadata or {}).get('_removal')
        if not snapshot or 'deleted_at' not in snapshot:
            raise ValueError(localized_message('对象没有可恢复的删除记录'))
        if target.deleted_at is None:
            raise ValueError(localized_message('对象已有后续恢复，不能覆盖'))
        if target.deleted_at.astimezone(timezone.utc).isoformat() != snapshot['deleted_at']:
            raise ValueError(localized_message('对象已有后续删除操作，不能覆盖'))
        if snapshot.get('content_version') and await self.recovery_version(target) != snapshot['content_version']:
            raise ValueError(localized_message('已移除对象的内容或引用已有后续修改，不能直接恢复覆盖'))
        if kind == 'asset':
            variants = await AssetVariant.with_deleted().filter(id__in=snapshot['variant_ids'], asset_id=target.id)
            if len(variants) != len(snapshot['variant_ids']):
                raise ValueError(localized_message('关联形态已有后续修改，不能直接恢复覆盖'))
            for variant in variants:
                expected = (snapshot.get('variant_versions') or {}).get(str(variant.id))
                if variant.deleted_at != target.deleted_at or (expected and expected != await self.recovery_version(variant)):
                    raise ValueError(localized_message('关联形态已有后续修改，不能直接恢复覆盖'))
        if kind == 'scene':
            scenes = await self._ordered(target.chapter_id)
            position = self._insert_position(scenes, snapshot['after_id'])
            # Archived scene bindings must still resolve to active assets.
            rows = await target.assets.all()
            archived_ids = await Asset.with_deleted().filter(scenes__id=target.id, deleted_at__not_isnull=True).values_list('id', flat=True)
            if archived_ids:
                raise ValueError(localized_message('分镜引用的设定已移除，请先恢复设定'))
            await self.active_assets([asset.id for asset in rows])
            await self.validate_variant_bindings([asset.id for asset in rows], (target.metadata or {}).get('asset_variant_ids') or {})
        now = datetime.now(timezone.utc)
        metadata = {key: value for key, value in (target.metadata or {}).items() if key != '_removal'}
        await type(target).with_deleted().filter(id=target.id).update(deleted_at=None, updated_at=now, metadata=metadata)
        if kind == 'asset':
            await AssetVariant.with_deleted().filter(id__in=snapshot['variant_ids'], asset_id=target.id,
                deleted_at__in=[target.deleted_at, target.deleted_at.astimezone(timezone.utc)]).update(deleted_at=None, updated_at=now)
        if kind == 'scene':
            target.deleted_at = None
            scenes.insert(position, target)
            await self._resequence(scenes)
        await target.refresh_from_db()
        return target
