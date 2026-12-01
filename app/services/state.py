import ast
import copy
import json
import os
import sqlite3
import threading
import time
from abc import ABC, abstractmethod
from itertools import islice

from loguru import logger
from redis.exceptions import ResponseError

from app.config import config
from app.models import const
from app.utils import utils


_PATCH_EXISTING_TASK_SCRIPT = """
-- Match discovery/get_task ownership checks inside the same atomic operation.
-- Other services and our queue may share this database or reuse a deleted key.
if redis.call("TYPE", KEYS[1]).ok ~= "hash" then
    return 0
end
if redis.call("HGET", KEYS[1], "task_id") ~= KEYS[1] then
    return 0
end

for index = 1, #ARGV, 2 do
    redis.call("HSET", KEYS[1], ARGV[index], ARGV[index + 1])
end

return 1
"""


_DELETE_OWNED_TASK_SCRIPT = """
if redis.call("TYPE", KEYS[1]).ok ~= "hash" then
    return 0
end
if redis.call("HGET", KEYS[1], "task_id") ~= KEYS[1] then
    return 0
end

return redis.call("DEL", KEYS[1])
"""


# Base class for state management
class BaseState(ABC):
    @abstractmethod
    def update_task(self, task_id: str, state: int, progress: int = 0, **kwargs):
        pass

    @abstractmethod
    def get_task(self, task_id: str):
        pass

    @abstractmethod
    def get_all_tasks(self, page: int, page_size: int):
        pass

    @abstractmethod
    def list_task_ids(self, scan_count: int = 100) -> list[str]:
        """获取一次遍历中的任务 ID，供启动恢复等全量操作使用。"""
        pass

    @abstractmethod
    def patch_task(self, task_id: str, **kwargs) -> bool:
        """只更新已有任务的指定字段；任务不存在时返回 False。"""
        pass


# Memory state management
class MemoryState(BaseState):
    def __init__(self):
        self._tasks = {}
        self._lock = threading.RLock()

    def get_all_tasks(self, page: int, page_size: int):
        start = (page - 1) * page_size
        end = start + page_size
        with self._lock:
            total = len(self._tasks)
            tasks = [
                copy.deepcopy(task)
                for task in islice(self._tasks.values(), start, end)
            ]
        return tasks, total

    def list_task_ids(self, scan_count: int = 100) -> list[str]:
        with self._lock:
            return list(self._tasks)

    def update_task(
        self,
        task_id: str,
        state: int = const.TASK_STATE_PROCESSING,
        progress: int = 0,
        **kwargs,
    ):
        progress = int(progress)
        if progress > 100:
            progress = 100

        with self._lock:
            self._tasks[task_id] = {
                # Keep fields from earlier pipeline stages, matching Redis
                # HSET updates. A progress-only update must not erase the
                # WebUI subject or diagnostic details already stored.
                **self._tasks.get(task_id, {}),
                "task_id": task_id,
                "state": state,
                "progress": progress,
                **copy.deepcopy(kwargs),
            }

    def get_task(self, task_id: str):
        with self._lock:
            task = self._tasks.get(task_id, None)
            return copy.deepcopy(task) if task is not None else None

    def patch_task(self, task_id: str, **kwargs) -> bool:
        # 异步发布只应补充发布状态，不能覆盖已经保存的视频、字幕等结果。
        # 在同一把锁内完成存在性判断和字段合并，也可避免任务删除后
        # 被后台线程重建。
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return False
            task.update(copy.deepcopy(kwargs))
            return True

    def delete_task(self, task_id: str):
        with self._lock:
            self._tasks.pop(task_id, None)


# SQLite persistent state management (default for single-node deployments)
class SqliteState(BaseState):
    """Thread-safe WAL-mode SQLite task state shared by WebUI, API, and CLI.

    Provides crash recovery and persistent task history without requiring Redis.
    """

    def __init__(self, db_path: str | None = None):
        self._db_path = db_path or os.path.join(
            utils.storage_dir(create=True), "tasks.db"
        )
        parent = os.path.dirname(os.path.abspath(self._db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            self._db_path,
            timeout=10.0,
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    state INTEGER NOT NULL,
                    progress INTEGER NOT NULL,
                    updated_at REAL NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_tasks_updated_at ON tasks(updated_at DESC, task_id ASC)"
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @staticmethod
    def _encode_payload(data: dict) -> str:
        return json.dumps(data, ensure_ascii=False, default=str)

    @staticmethod
    def _decode_payload(raw: str) -> dict:
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except (TypeError, ValueError):
            return {}

    def get_all_tasks(self, page: int, page_size: int):
        page = max(1, int(page))
        page_size = max(1, int(page_size))
        offset = (page - 1) * page_size
        with self._lock:
            total_row = self._conn.execute("SELECT COUNT(*) FROM tasks").fetchone()
            total = int(total_row[0]) if total_row else 0
            rows = self._conn.execute(
                """
                SELECT payload FROM tasks
                ORDER BY updated_at DESC, task_id ASC
                LIMIT ? OFFSET ?
                """,
                (page_size, offset),
            ).fetchall()
        tasks = [self._decode_payload(row["payload"]) for row in rows]
        return tasks, total

    def list_task_ids(self, scan_count: int = 100) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT task_id FROM tasks ORDER BY task_id ASC"
            ).fetchall()
        return [str(row["task_id"]) for row in rows]

    def update_task(
        self,
        task_id: str,
        state: int = const.TASK_STATE_PROCESSING,
        progress: int = 0,
        **kwargs,
    ):
        progress = int(progress)
        if progress > 100:
            progress = 100
        now = time.time()
        with self._lock:
            existing_row = self._conn.execute(
                "SELECT payload FROM tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            existing = (
                self._decode_payload(existing_row["payload"])
                if existing_row is not None
                else {}
            )
            merged = {
                **existing,
                "task_id": task_id,
                "state": state,
                "progress": progress,
                **copy.deepcopy(kwargs),
            }
            self._conn.execute(
                """
                INSERT INTO tasks (task_id, state, progress, updated_at, payload)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    state = excluded.state,
                    progress = excluded.progress,
                    updated_at = excluded.updated_at,
                    payload = excluded.payload
                """,
                (task_id, int(state), progress, now, self._encode_payload(merged)),
            )
            self._conn.commit()

    def get_task(self, task_id: str):
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
        if row is None:
            return None
        return self._decode_payload(row["payload"])

    def patch_task(self, task_id: str, **kwargs) -> bool:
        if not kwargs:
            return False
        now = time.time()
        with self._lock:
            row = self._conn.execute(
                "SELECT state, progress, payload FROM tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            if row is None:
                return False
            merged = self._decode_payload(row["payload"])
            merged.update(copy.deepcopy(kwargs))
            new_state = int(merged.get("state", row["state"]))
            new_progress = int(merged.get("progress", row["progress"]))
            self._conn.execute(
                """
                UPDATE tasks
                SET state = ?, progress = ?, updated_at = ?, payload = ?
                WHERE task_id = ?
                """,
                (
                    new_state,
                    new_progress,
                    now,
                    self._encode_payload(merged),
                    task_id,
                ),
            )
            self._conn.commit()
            return True

    def delete_task(self, task_id: str):
        with self._lock:
            self._conn.execute("DELETE FROM tasks WHERE task_id = ?", (task_id,))
            self._conn.commit()

    def recover_interrupted_tasks(self) -> int:
        """Mark tasks left in PROCESSING from a previous crashed process as FAILED."""
        now = time.time()
        recovered = 0
        with self._lock:
            rows = self._conn.execute(
                "SELECT task_id, payload FROM tasks WHERE state = ?",
                (const.TASK_STATE_PROCESSING,),
            ).fetchall()
            for row in rows:
                payload = self._decode_payload(row["payload"])
                payload["state"] = const.TASK_STATE_FAILED
                payload.setdefault(
                    "error",
                    "Task interrupted by server restart; you can retry or resume it.",
                )
                self._conn.execute(
                    """
                    UPDATE tasks
                    SET state = ?, updated_at = ?, payload = ?
                    WHERE task_id = ?
                    """,
                    (
                        const.TASK_STATE_FAILED,
                        now,
                        self._encode_payload(payload),
                        row["task_id"],
                    ),
                )
                recovered += 1
            if recovered:
                self._conn.commit()
        return recovered

    def prune_expired_tasks(self, max_age_days: int) -> list[str]:
        """Delete completed/failed records older than *max_age_days* and return their IDs."""
        if max_age_days <= 0:
            return []
        cutoff = time.time() - max_age_days * 86400
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT task_id FROM tasks
                WHERE updated_at < ? AND state != ?
                """,
                (cutoff, const.TASK_STATE_PROCESSING),
            ).fetchall()
            expired_ids = [str(row["task_id"]) for row in rows]
            if expired_ids:
                placeholders = ",".join("?" for _ in expired_ids)
                self._conn.execute(
                    f"DELETE FROM tasks WHERE task_id IN ({placeholders})",
                    expired_ids,
                )
                self._conn.commit()
        return expired_ids


# Redis state management
class RedisState(BaseState):
    """
    Redis-backed task state.

    Trust boundary: Redis is expected to be private to this application. Task
    values are written by MoneyPrinterTurbo and converted back from strings for
    compatibility with existing state records. Do not expose this Redis database
    to untrusted writers without replacing deserialization with a stricter
    schema-based format.
    """

    def __init__(self, host="localhost", port=6379, db=0, password=None):
        import redis

        self._redis = redis.StrictRedis(host=host, port=port, db=db, password=password)

    def get_all_tasks(self, page: int, page_size: int):
        start = (page - 1) * page_size
        end = start + page_size
        # 每一页都以同一套确定性顺序切片，而不是依赖 SCAN 的返回顺序。
        # 这仍不是并发增删任务时的事务快照；无索引时优先保证静态任务集
        # 的分页正确性，并让 total 统计去重后的任务键。
        task_ids = self.list_task_ids(scan_count=page_size)
        tasks = []
        for task_id in task_ids[start:end]:
            task = self.get_task(task_id)
            if task is not None:
                tasks.append(task)
        return tasks, len(task_ids)

    def list_task_ids(self, scan_count: int = 100) -> list[str]:
        """Return only this application's task hashes from a possibly shared DB."""
        task_keys = set()
        cursor = 0
        while True:
            # Redis 数据库中除了任务 Hash，还可能存在 RedisTaskManager 使用的
            # List 队列。只扫描 Hash 可以避免对队列执行 HGETALL 时触发
            # WRONGTYPE。COUNT 是扫描工作量提示，不保证每批返回的数量。
            cursor, keys = self._redis.scan(
                cursor,
                count=scan_count,
                _type="HASH",
            )
            # Redis db 0 may also contain hashes belonging to other services.
            # Check the task marker in one pipelined round trip per SCAN batch;
            # exposing all HASH keys here can leak their fields through /tasks.
            candidates = [key for key in dict.fromkeys(keys) if key not in task_keys]
            if candidates:
                with self._redis.pipeline(transaction=False) as pipeline:
                    for key in candidates:
                        pipeline.hget(key, "task_id")
                    # A key can change type after SCAN. Isolate that row instead
                    # of letting one WRONGTYPE abort the whole task listing.
                    embedded_ids = pipeline.execute(raise_on_error=False)
                for key, embedded_id in zip(candidates, embedded_ids):
                    if isinstance(embedded_id, ResponseError):
                        if str(embedded_id).startswith("WRONGTYPE"):
                            continue
                        raise embedded_id
                    if embedded_id == key:
                        task_keys.add(key)
            if cursor == 0:
                break
        # 按任务键排序不依赖 Hash 扫描顺序；不额外维护索引，也不改变旧任务。
        return [key.decode("utf-8") for key in sorted(task_keys)]

    def update_task(
        self,
        task_id: str,
        state: int = const.TASK_STATE_PROCESSING,
        progress: int = 0,
        **kwargs,
    ):
        progress = int(progress)
        if progress > 100:
            progress = 100

        fields = {
            "task_id": task_id,
            "state": state,
            "progress": progress,
            **kwargs,
        }

        # One HSET writes the whole task state atomically. Separate commands
        # could expose a new state with the previous progress or result fields
        # to readers, and leave a partially updated record on network failure.
        self._redis.hset(
            task_id,
            mapping={
                field: self._serialize_field(field, value)
                for field, value in fields.items()
            },
        )
        ttl = int(config.app.get("redis_task_ttl_seconds", 0) or 0)
        if ttl > 0:
            self._redis.expire(task_id, ttl)

    def get_task(self, task_id: str):
        try:
            task_data = self._redis.hgetall(task_id)
        except ResponseError as exc:
            # Arbitrary task IDs can name the application's List queue or
            # another service's non-hash key. Those are not task records.
            if str(exc).startswith("WRONGTYPE"):
                return None
            raise
        # An API caller may ask for any Redis key by name. Require the same
        # marker as list_task_ids before returning a hash's contents.
        if not task_data or task_data.get(b"task_id") != task_id.encode("utf-8"):
            return None

        task = {
            key.decode("utf-8"): (
                value.decode("utf-8")
                if key == b"task_id"
                else self._convert_to_original_type(value)
            )
            for key, value in task_data.items()
        }
        return task

    def patch_task(self, task_id: str, **kwargs) -> bool:
        if not kwargs:
            return False

        arguments = []
        for field, value in kwargs.items():
            arguments.extend((field, self._serialize_field(field, value)))

        # EXISTS 和 HSET 如果分成两条命令，后台发布线程与删除请求并发时，
        # HSET 可能在删除后重新创建一条残缺任务。Lua 脚本由 Redis 原子执行，
        # 可以保证任务不存在时不写入，且不会改变现有字段之外的数据。
        updated = self._redis.eval(
            _PATCH_EXISTING_TASK_SCRIPT,
            1,
            task_id,
            *arguments,
        )
        return bool(updated)

    def delete_task(self, task_id: str):
        # 调用方读取任务后还会清理目录，同名键可能在这段时间被其它服务复用。
        # 在一次 Lua 操作内检查类型、任务标记并删除，避免检查与删除之间的竞态。
        self._redis.eval(_DELETE_OWNED_TASK_SCRIPT, 1, task_id)

    @staticmethod
    def _serialize_field(field, value):
        # Quote strings so literal_eval cannot turn a subject like "2026" or
        # an error like "None" into an integer/None. Keep the ownership marker
        # raw: task discovery compares its bytes directly against the Redis key.
        if isinstance(value, str) and field != "task_id":
            return repr(value)
        return str(value)

    @staticmethod
    def _convert_to_original_type(value):
        """
        Convert values written by this application back to common Python types.

        Prefer strict JSON decoding first, falling back to ``ast.literal_eval``
        only for legacy Python-repr task records already stored in Redis.
        """
        value_str = value.decode("utf-8")

        if value_str and value_str[0] in ('"', "[", "{"):
            try:
                return json.loads(value_str)
            except ValueError:
                pass

        try:
            # Compatibility fallback for legacy repr-encoded strings/lists.
            return ast.literal_eval(value_str)
        except (ValueError, SyntaxError):
            pass

        if value_str.isdigit():
            return int(value_str)
        return value_str


def _create_default_state() -> BaseState:
    if config.app.get("enable_redis", False):
        return RedisState(
            host=config.app.get("redis_host", "localhost"),
            port=config.app.get("redis_port", 6379),
            db=config.app.get("redis_db", 0),
            password=config.app.get("redis_password", None),
        )
    backend = str(config.app.get("state_backend", "sqlite") or "sqlite").strip().lower()
    if backend == "memory":
        return MemoryState()
    try:
        return SqliteState()
    except OSError as exc:
        logger.warning(
            f"failed to initialize SqliteState, falling back to MemoryState: {exc}"
        )
        return MemoryState()


# Global state
state: BaseState = _create_default_state()
