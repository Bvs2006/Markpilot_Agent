"""Persistent SQLite checkpointer for LangGraph state across restarts."""

from __future__ import annotations

import random
import sqlite3
import threading
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    DeltaChannelHistory,
    PendingWrite,
    get_checkpoint_id,
    writes_sort_key,
)

from app.config import get_settings


class SQLiteCheckpointSaver(BaseCheckpointSaver[str]):
    """Persistent SQLite-backed checkpoint saver implementing LangGraph BaseCheckpointSaver."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        super().__init__()
        resolved = Path(db_path or get_settings().checkpoint_db_path)
        resolved.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = str(resolved)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._init_tables()

    def _init_tables(self) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS checkpoints (
                    thread_id TEXT NOT NULL,
                    checkpoint_ns TEXT NOT NULL DEFAULT '',
                    checkpoint_id TEXT NOT NULL,
                    parent_checkpoint_id TEXT,
                    type TEXT NOT NULL,
                    checkpoint BLOB NOT NULL,
                    metadata_type TEXT NOT NULL,
                    metadata BLOB NOT NULL,
                    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS checkpoint_blobs (
                    thread_id TEXT NOT NULL,
                    checkpoint_ns TEXT NOT NULL DEFAULT '',
                    channel TEXT NOT NULL,
                    version TEXT NOT NULL,
                    type TEXT NOT NULL,
                    blob BLOB,
                    PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS checkpoint_writes (
                    thread_id TEXT NOT NULL,
                    checkpoint_ns TEXT NOT NULL DEFAULT '',
                    checkpoint_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    idx INTEGER NOT NULL,
                    channel TEXT NOT NULL,
                    type TEXT NOT NULL,
                    value BLOB NOT NULL,
                    task_path TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
                )
                """
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _load_blobs(
        self, thread_id: str, checkpoint_ns: str, versions: ChannelVersions
    ) -> dict[str, Any]:
        result: dict[str, Any] = {}
        with self._lock:
            for channel, ver in versions.items():
                row = self._conn.execute(
                    """
                    SELECT type, blob FROM checkpoint_blobs
                    WHERE thread_id = ? AND checkpoint_ns = ? AND channel = ? AND version = ?
                    """,
                    (thread_id, checkpoint_ns, channel, str(ver)),
                ).fetchone()
                if not row or row[0] == "empty":
                    continue
                result[channel] = self.serde.loads_typed((row[0], row[1]))
        return result

    def _ordered_writes(
        self, thread_id: str, checkpoint_ns: str, checkpoint_id: str
    ) -> list[tuple[str, str, tuple[str, bytes], str]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT task_id, idx, channel, type, value, task_path
                FROM checkpoint_writes
                WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?
                """,
                (thread_id, checkpoint_ns, checkpoint_id),
            ).fetchall()
        items = [
            ((row[0], row[1]), (row[0], row[2], (row[3], row[4]), row[5]))
            for row in rows
        ]
        items.sort(key=lambda item: writes_sort_key(item[1][3], *item[0]))
        return [item[1] for item in items]

    def get_delta_channel_history(
        self, *, config: RunnableConfig, channels: Sequence[str]
    ) -> Mapping[str, DeltaChannelHistory]:
        if not channels:
            return {}
        thread_id = config["configurable"]["thread_id"]
        checkpoint_ns = config["configurable"].get("checkpoint_ns", "")
        checkpoint_id = get_checkpoint_id(config)
        with self._lock:
            if not checkpoint_id:
                row = self._conn.execute(
                    """
                    SELECT checkpoint_id FROM checkpoints
                    WHERE thread_id = ? AND checkpoint_ns = ?
                    ORDER BY checkpoint_id DESC LIMIT 1
                    """,
                    (thread_id, checkpoint_ns),
                ).fetchone()
                checkpoint_id = row[0] if row else ""

            target_row = self._conn.execute(
                """
                SELECT parent_checkpoint_id FROM checkpoints
                WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?
                """,
                (thread_id, checkpoint_ns, checkpoint_id),
            ).fetchone()
            chain: list[str] = []
            current = target_row[0] if target_row else None
            while current is not None:
                row = self._conn.execute(
                    """
                    SELECT parent_checkpoint_id FROM checkpoints
                    WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?
                    """,
                    (thread_id, checkpoint_ns, current),
                ).fetchone()
                if row is None:
                    break
                chain.append(current)
                current = row[0]

        collected_by_ch: dict[str, list[PendingWrite]] = {c: [] for c in channels}
        seed_by_ch: dict[str, Any] = {}
        remaining: set[str] = set(channels)

        for cp_id in chain:
            if not remaining:
                break
            with self._lock:
                cp_row = self._conn.execute(
                    """
                    SELECT type, checkpoint FROM checkpoints
                    WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?
                    """,
                    (thread_id, checkpoint_ns, cp_id),
                ).fetchone()
            ckpt = self.serde.loads_typed((cp_row[0], cp_row[1])) if cp_row else None
            terminated_here: set[str] = set()
            blob_value_by_ch: dict[str, Any] = {}

            if ckpt is not None:
                versions = ckpt.get("channel_versions", {})
                for ch in remaining:
                    ver = versions.get(ch)
                    if ver is None:
                        continue
                    with self._lock:
                        blob_row = self._conn.execute(
                            """
                            SELECT type, blob FROM checkpoint_blobs
                            WHERE thread_id = ? AND checkpoint_ns = ? AND channel = ? AND version = ?
                            """,
                            (thread_id, checkpoint_ns, ch, str(ver)),
                        ).fetchone()
                    if not blob_row or blob_row[0] == "empty":
                        continue
                    blob_value_by_ch[ch] = self.serde.loads_typed((blob_row[0], blob_row[1]))
                    terminated_here.add(ch)

            for tid, ch, serialized, _ in reversed(self._ordered_writes(thread_id, checkpoint_ns, cp_id)):
                if ch not in remaining:
                    continue
                collected_by_ch[ch].append((tid, ch, self.serde.loads_typed(serialized)))

            for ch in terminated_here:
                seed_by_ch[ch] = blob_value_by_ch[ch]
                remaining.discard(ch)

        result: dict[str, DeltaChannelHistory] = {}
        for ch in channels:
            entry_h: DeltaChannelHistory = {"writes": list(reversed(collected_by_ch[ch]))}
            if ch in seed_by_ch:
                entry_h["seed"] = seed_by_ch[ch]
            result[ch] = entry_h
        return result

    async def aget_delta_channel_history(
        self, *, config: RunnableConfig, channels: Sequence[str]
    ) -> Mapping[str, DeltaChannelHistory]:
        return self.get_delta_channel_history(config=config, channels=channels)

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        thread_id: str = config["configurable"]["thread_id"]
        checkpoint_ns: str = config["configurable"].get("checkpoint_ns", "")
        checkpoint_id = get_checkpoint_id(config)

        with self._lock:
            if checkpoint_id:
                row = self._conn.execute(
                    """
                    SELECT checkpoint_id, type, checkpoint, metadata_type, metadata, parent_checkpoint_id
                    FROM checkpoints
                    WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?
                    """,
                    (thread_id, checkpoint_ns, checkpoint_id),
                ).fetchone()
                out_config = config
            else:
                row = self._conn.execute(
                    """
                    SELECT checkpoint_id, type, checkpoint, metadata_type, metadata, parent_checkpoint_id
                    FROM checkpoints
                    WHERE thread_id = ? AND checkpoint_ns = ?
                    ORDER BY checkpoint_id DESC LIMIT 1
                    """,
                    (thread_id, checkpoint_ns),
                ).fetchone()
                out_config = None

        if not row:
            return None

        cp_id, cp_type, cp_bytes, meta_type, meta_bytes, parent_cp_id = row
        if out_config is None:
            out_config = {
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": cp_id,
                }
            }
        checkpoint_: Checkpoint = self.serde.loads_typed((cp_type, cp_bytes))
        writes = self._ordered_writes(thread_id, checkpoint_ns, cp_id)
        return CheckpointTuple(
            config=out_config,
            checkpoint={
                **checkpoint_,
                "channel_values": self._load_blobs(
                    thread_id, checkpoint_ns, checkpoint_["channel_versions"]
                ),
            },
            metadata=self.serde.loads_typed((meta_type, meta_bytes)),
            pending_writes=[(tid, ch, self.serde.loads_typed(val)) for tid, ch, val, _ in writes],
            parent_config=(
                {
                    "configurable": {
                        "thread_id": thread_id,
                        "checkpoint_ns": checkpoint_ns,
                        "checkpoint_id": parent_cp_id,
                    }
                }
                if parent_cp_id
                else None
            ),
        )

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        query = """
            SELECT thread_id, checkpoint_ns, checkpoint_id, type, checkpoint,
                   metadata_type, metadata, parent_checkpoint_id
            FROM checkpoints
            WHERE 1=1
        """
        params: list[Any] = []
        if config:
            query += " AND thread_id = ?"
            params.append(config["configurable"]["thread_id"])
            if "checkpoint_ns" in config["configurable"]:
                query += " AND checkpoint_ns = ?"
                params.append(config["configurable"]["checkpoint_ns"])
            if cp_id := get_checkpoint_id(config):
                query += " AND checkpoint_id = ?"
                params.append(cp_id)
        if before and (before_cp_id := get_checkpoint_id(before)):
            query += " AND checkpoint_id < ?"
            params.append(before_cp_id)
        query += " ORDER BY checkpoint_id DESC"

        with self._lock:
            rows = self._conn.execute(query, params).fetchall()

        remaining = limit
        for row in rows:
            thread_id, checkpoint_ns, cp_id, cp_type, cp_bytes, meta_type, meta_bytes, parent_cp_id = row
            metadata = self.serde.loads_typed((meta_type, meta_bytes))
            if filter and not all(metadata.get(k) == v for k, v in filter.items()):
                continue
            if remaining is not None:
                if remaining <= 0:
                    break
                remaining -= 1

            checkpoint_: Checkpoint = self.serde.loads_typed((cp_type, cp_bytes))
            writes = self._ordered_writes(thread_id, checkpoint_ns, cp_id)
            yield CheckpointTuple(
                config={
                    "configurable": {
                        "thread_id": thread_id,
                        "checkpoint_ns": checkpoint_ns,
                        "checkpoint_id": cp_id,
                    }
                },
                checkpoint={
                    **checkpoint_,
                    "channel_values": self._load_blobs(
                        thread_id, checkpoint_ns, checkpoint_["channel_versions"]
                    ),
                },
                metadata=metadata,
                parent_config=(
                    {
                        "configurable": {
                            "thread_id": thread_id,
                            "checkpoint_ns": checkpoint_ns,
                            "checkpoint_id": parent_cp_id,
                        }
                    }
                    if parent_cp_id
                    else None
                ),
                pending_writes=[(tid, ch, self.serde.loads_typed(val)) for tid, ch, val, _ in writes],
            )

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        c = checkpoint.copy()
        thread_id = config["configurable"]["thread_id"]
        checkpoint_ns = config["configurable"].get("checkpoint_ns", "")
        values: dict[str, Any] = c.pop("channel_values")  # type: ignore[misc]

        cp_type, cp_bytes = self.serde.dumps_typed(c)
        meta_type, meta_bytes = self.serde.dumps_typed(metadata)
        parent_cp_id = config["configurable"].get("checkpoint_id")

        with self._lock, self._conn:
            for k, v in new_versions.items():
                if k in values:
                    b_type, b_bytes = self.serde.dumps_typed(values[k])
                else:
                    b_type, b_bytes = ("empty", b"")
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO checkpoint_blobs
                    (thread_id, checkpoint_ns, channel, version, type, blob)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (thread_id, checkpoint_ns, k, str(v), b_type, b_bytes),
                )

            self._conn.execute(
                """
                INSERT OR REPLACE INTO checkpoints
                (thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, type, checkpoint, metadata_type, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (thread_id, checkpoint_ns, checkpoint["id"], parent_cp_id, cp_type, cp_bytes, meta_type, meta_bytes),
            )

        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint["id"],
            }
        }

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        thread_id = config["configurable"]["thread_id"]
        checkpoint_ns = config["configurable"].get("checkpoint_ns", "")
        checkpoint_id = config["configurable"]["checkpoint_id"]
        with self._lock, self._conn:
            for idx, (channel, value) in enumerate(writes):
                write_idx = WRITES_IDX_MAP.get(channel, idx)
                if write_idx >= 0:
                    existing = self._conn.execute(
                        """
                        SELECT 1 FROM checkpoint_writes
                        WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ? AND task_id = ? AND idx = ?
                        """,
                        (thread_id, checkpoint_ns, checkpoint_id, task_id, write_idx),
                    ).fetchone()
                    if existing:
                        continue
                v_type, v_bytes = self.serde.dumps_typed(value)
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO checkpoint_writes
                    (thread_id, checkpoint_ns, checkpoint_id, task_id, idx, channel, type, value, task_path)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (thread_id, checkpoint_ns, checkpoint_id, task_id, write_idx, channel, v_type, v_bytes, task_path),
                )

    def delete_thread(self, thread_id: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM checkpoints WHERE thread_id = ?", (thread_id,))
            self._conn.execute("DELETE FROM checkpoint_blobs WHERE thread_id = ?", (thread_id,))
            self._conn.execute("DELETE FROM checkpoint_writes WHERE thread_id = ?", (thread_id,))

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        return self.get_tuple(config)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        for item in self.list(config, filter=filter, before=before, limit=limit):
            yield item

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return self.put(config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        return self.put_writes(config, writes, task_id, task_path)

    async def adelete_thread(self, thread_id: str) -> None:
        return self.delete_thread(thread_id)

    def get_next_version(self, current: str | None, channel: None) -> str:
        if current is None:
            current_v = 0
        elif isinstance(current, int):
            current_v = current
        else:
            current_v = int(current.split(".")[0])
        next_v = current_v + 1
        next_h = random.random()
        return f"{next_v:032}.{next_h:016}"
