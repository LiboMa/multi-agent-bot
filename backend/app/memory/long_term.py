"""长期记忆（SQLite）——Glucometer_Profile 的持久化与召回。

本模块实现 Memory_Manager 的长期记忆部分，使用 Python 标准库 ``sqlite3``
将用户已确认的血糖仪型号（:class:`~app.core.models.GlucometerProfile`）
持久化到本地文件，并在跨会话（Session）之间召回与注入。

关联需求：
- Req 5.2：用户确认型号后，将其作为 Glucometer_Profile 持久化到本地长期记忆。
- Req 5.3：持久化失败时，保留当前 Session 内已确认的型号，并返回持久化失败提示。
- Req 5.4：新 Session 开始且长期记忆存在 Profile 时，注入到当前对话上下文。
- Req 5.5：长期记忆已存在型号时复用，不再重复询问基础型号信息。
- Req 5.6：用户确认的新型号与已存 Profile 不同时，以新型号覆盖更新（后写覆盖）。

设计要点：
- 以 ``user_key`` 为主键，写入采用 UPSERT 语义实现"后写覆盖"（last-write-wins）。
- 持久化失败不会丢失本轮已在 Session 内确认的型号；调用方通过
  :class:`PersistResult` 判断是否需要向用户返回持久化失败提示。
"""

from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

from app.core.models import GlucometerProfile, SessionContext

#: 持久化失败时向用户返回的统一提示文本（Req 5.3）。
PERSISTENCE_FAILURE_MESSAGE = (
    "血糖仪型号已在本次会话中记录，但保存到长期记忆失败，"
    "下次会话可能需要重新确认型号。"
)

_TABLE_NAME = "glucometer_profile"

_CREATE_TABLE_SQL = f"""
CREATE TABLE IF NOT EXISTS {_TABLE_NAME} (
    user_key   TEXT PRIMARY KEY,
    model_name TEXT NOT NULL,
    updated_at REAL NOT NULL
)
"""

#: 以 user_key 为主键的 UPSERT：已存在则覆盖 model_name 与 updated_at（Req 5.6）。
_UPSERT_SQL = f"""
INSERT INTO {_TABLE_NAME} (user_key, model_name, updated_at)
VALUES (?, ?, ?)
ON CONFLICT(user_key) DO UPDATE SET
    model_name = excluded.model_name,
    updated_at = excluded.updated_at
"""

_SELECT_SQL = (
    f"SELECT user_key, model_name, updated_at FROM {_TABLE_NAME} "
    f"WHERE user_key = ?"
)


class LongTermMemoryError(Exception):
    """长期记忆相关错误的基类。"""


class ProfilePersistenceError(LongTermMemoryError):
    """Glucometer_Profile 持久化失败（Req 5.3）。

    调用方可捕获此异常，或改用 :meth:`LongTermMemory.confirm_model` 获得
    不抛出、而以 :class:`PersistResult` 表达失败的接口。
    """


@dataclass
class PersistResult:
    """一次型号确认/持久化的结果（Req 5.2、5.3）。

    属性：
        profile: 本轮确认的型号档案（无论持久化成功与否均可用于 Session 内保留）。
        persisted: 是否成功写入长期记忆。
        message: 当 ``persisted`` 为 ``False`` 时的持久化失败提示；成功时为 ``None``。
    """

    profile: GlucometerProfile
    persisted: bool
    message: Optional[str] = None


class LongTermMemory:
    """基于 SQLite 的长期记忆存储。

    使用标准库 ``sqlite3``，以 ``user_key`` 为主键存储血糖仪型号档案。
    每次操作使用独立连接，避免跨线程共享连接的限制，适配本地 Demo 场景。
    """

    def __init__(self, db_path: str) -> None:
        """初始化长期记忆存储并确保数据表存在。

        参数：
            db_path: SQLite 数据库文件路径。父目录若不存在将被创建。
                传入 ``":memory:"`` 可用于测试（进程内内存库）。

        说明：
            对 ``":memory:"`` 内存库，每个新连接都会得到一个**独立**的空库，
            因此必须持有单一长生命周期连接，才能让 schema 与后续写入/读取
            共享同一份数据。对文件库则采用按操作开/关连接的方式，避免跨线程
            共享连接的限制。
        """
        self._db_path = db_path
        self._shared_conn: Optional[sqlite3.Connection] = None
        if db_path == ":memory:":
            # 内存库：单连接常驻，保证 schema 与数据在同一份内存库内。
            self._shared_conn = sqlite3.connect(
                db_path, check_same_thread=False
            )
        else:
            parent = Path(db_path).expanduser().parent
            parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    # ------------------------------------------------------------------
    # 内部工具
    # ------------------------------------------------------------------

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """提供一个事务性连接上下文。

        - 内存库：复用常驻连接，退出时提交（失败回滚），但不关闭连接。
        - 文件库：每次开新连接，退出时提交并关闭，避免连接泄漏。
        """
        if self._shared_conn is not None:
            conn = self._shared_conn
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        else:
            conn = sqlite3.connect(self._db_path)
            try:
                with conn:
                    yield conn
            finally:
                conn.close()

    def _init_schema(self) -> None:
        try:
            with self._connect() as conn:
                conn.execute(_CREATE_TABLE_SQL)
        except sqlite3.Error as exc:  # pragma: no cover - 依赖底层 IO 失败
            raise ProfilePersistenceError(
                f"初始化长期记忆存储失败：{exc}"
            ) from exc

    # ------------------------------------------------------------------
    # 写入（持久化 / 覆盖更新）
    # ------------------------------------------------------------------

    def save(self, profile: GlucometerProfile) -> None:
        """持久化（或覆盖更新）一条 Glucometer_Profile（Req 5.2、5.6）。

        以 ``user_key`` 为主键执行 UPSERT，实现后写覆盖（last-write-wins）。

        异常：
            ProfilePersistenceError: 底层 SQLite 写入失败（Req 5.3）。
        """
        try:
            with self._connect() as conn:
                conn.execute(
                    _UPSERT_SQL,
                    (profile.user_key, profile.model_name, profile.updated_at),
                )
        except sqlite3.Error as exc:
            raise ProfilePersistenceError(
                f"持久化 Glucometer_Profile 失败（user_key={profile.user_key!r}）：{exc}"
            ) from exc

    # 语义别名：save 即 upsert（后写覆盖）。
    upsert = save

    def confirm_model(
        self,
        session: SessionContext,
        user_key: str,
        model_name: str,
        updated_at: Optional[float] = None,
    ) -> PersistResult:
        """确认并持久化用户型号，同时保证 Session 内型号不丢失。

        流程（Req 5.2、5.3、5.6）：
        1. 构造 :class:`GlucometerProfile` 并**先**写入 ``session.profile``
           （即便随后持久化失败，Session 内也保留已确认型号）。
        2. 尝试持久化到 SQLite；成功返回 ``persisted=True``。
        3. 持久化失败时**不抛出**，返回 ``persisted=False`` 并附带失败提示，
           Session 内型号保持不变。

        参数：
            session: 当前会话上下文，其 ``profile`` 将被就地更新。
            user_key: 用户键（长期记忆主键）。
            model_name: 用户确认的血糖仪型号。
            updated_at: 更新时间戳；缺省时取当前时间。

        返回：
            :class:`PersistResult`，描述本轮确认的档案与持久化结果。
        """
        profile = GlucometerProfile(
            user_key=user_key,
            model_name=model_name,
            updated_at=time.time() if updated_at is None else updated_at,
        )
        # 先保留在 Session 内，确保持久化失败也不丢失（Req 5.3）
        session.profile = profile

        try:
            self.save(profile)
        except ProfilePersistenceError:
            return PersistResult(
                profile=profile,
                persisted=False,
                message=PERSISTENCE_FAILURE_MESSAGE,
            )
        return PersistResult(profile=profile, persisted=True)

    # ------------------------------------------------------------------
    # 读取（召回 / 复用判定）
    # ------------------------------------------------------------------

    def recall(self, user_key: str) -> Optional[GlucometerProfile]:
        """按 ``user_key`` 召回已持久化的 Glucometer_Profile（Req 5.2）。

        返回：
            命中时返回 :class:`GlucometerProfile`，否则返回 ``None``。
        """
        try:
            with self._connect() as conn:
                row = conn.execute(_SELECT_SQL, (user_key,)).fetchone()
        except sqlite3.Error as exc:  # pragma: no cover - 依赖底层 IO 失败
            raise LongTermMemoryError(
                f"召回 Glucometer_Profile 失败（user_key={user_key!r}）：{exc}"
            ) from exc
        if row is None:
            return None
        return GlucometerProfile(
            user_key=row[0], model_name=row[1], updated_at=row[2]
        )

    def has_profile(self, user_key: str) -> bool:
        """长期记忆中是否已存在该用户的型号（Req 5.5 复用判定）。

        调用方可据此决定是否跳过"询问基础型号"的步骤。
        """
        return self.recall(user_key) is not None

    # ------------------------------------------------------------------
    # 注入（新 Session 上下文注入）
    # ------------------------------------------------------------------

    def inject_into_session(
        self, session: SessionContext, user_key: str
    ) -> bool:
        """将已存在的 Glucometer_Profile 注入到会话上下文（Req 5.4、5.5）。

        当长期记忆存在该用户的档案时，将其写入 ``session.profile``，使新
        Session 可直接复用型号而无需重复询问。

        参数：
            session: 目标会话上下文，其 ``profile`` 可能被就地更新。
            user_key: 用户键。

        返回：
            若注入了已存在的档案返回 ``True``；长期记忆中无档案返回 ``False``。
        """
        profile = self.recall(user_key)
        if profile is None:
            return False
        session.profile = profile
        return True
