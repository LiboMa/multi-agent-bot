"""SQLite 长期记忆的属性测试与单元测试。

覆盖任务 5.2 / 5.3 / 5.4 / 5.5：
- Property 18：血糖仪型号持久化往返（Req 5.2）
- Property 19：新 Session 注入已存型号（Req 5.4）
- Property 20：型号更新遵循后写覆盖（Req 5.6）
- 单元测试：持久化失败保留型号（Req 5.3）与已存型号复用（Req 5.5）
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from app.core.models import SessionContext
from app.memory.long_term import (
    PERSISTENCE_FAILURE_MESSAGE,
    LongTermMemory,
    ProfilePersistenceError,
)

# 非空、去除首尾空白后仍非空的型号名 / 用户键。
_names = st.text(min_size=1, max_size=30).map(lambda s: s.strip()).filter(
    lambda s: s != ""
)


def _fresh_store(tmp_path_factory) -> LongTermMemory:
    """构造一个基于临时文件的长期记忆存储。"""
    db_path = tmp_path_factory.mktemp("ltm") / "profiles.db"
    return LongTermMemory(str(db_path))


# ---------------------------------------------------------------------------
# Property 18: 血糖仪型号持久化往返（Req 5.2）
# ---------------------------------------------------------------------------


# Feature: glucose-meter-assistant, Property 18: 血糖仪型号持久化往返
@given(user_key=_names, model_name=_names)
def test_property_18_persist_round_trip(tmp_path_factory, user_key, model_name):
    """任意确认型号：持久化后 recall 得到相同型号。"""
    store = _fresh_store(tmp_path_factory)
    session = SessionContext(session_id="s1")

    result = store.confirm_model(session, user_key=user_key, model_name=model_name)
    assert result.persisted is True

    recalled = store.recall(user_key)
    assert recalled is not None
    assert recalled.user_key == user_key
    assert recalled.model_name == model_name


# ---------------------------------------------------------------------------
# Property 19: 新 Session 注入已存型号（Req 5.4）
# ---------------------------------------------------------------------------


# Feature: glucose-meter-assistant, Property 19: 新 Session 注入已存型号
@given(user_key=_names, model_name=_names)
def test_property_19_new_session_injection(tmp_path_factory, user_key, model_name):
    """已存在于长期记忆的型号：新 Session 注入后上下文包含该型号。"""
    store = _fresh_store(tmp_path_factory)
    # 先在一个会话中持久化型号。
    store.confirm_model(
        SessionContext(session_id="old"), user_key=user_key, model_name=model_name
    )

    # 新会话注入。
    new_session = SessionContext(session_id="new")
    injected = store.inject_into_session(new_session, user_key)

    assert injected is True
    assert new_session.profile is not None
    assert new_session.profile.model_name == model_name


# Feature: glucose-meter-assistant, Property 19: 新 Session 注入已存型号
@given(user_key=_names)
def test_property_19_injection_absent_when_no_profile(tmp_path_factory, user_key):
    """长期记忆无该用户档案时不注入且返回 False。"""
    store = _fresh_store(tmp_path_factory)
    new_session = SessionContext(session_id="new")
    assert store.inject_into_session(new_session, user_key) is False
    assert new_session.profile is None


# ---------------------------------------------------------------------------
# Property 20: 型号更新遵循后写覆盖（Req 5.6）
# ---------------------------------------------------------------------------


# Feature: glucose-meter-assistant, Property 20: 型号更新遵循后写覆盖
@given(
    user_key=_names,
    first=_names,
    second=_names,
)
def test_property_20_last_write_wins(tmp_path_factory, user_key, first, second):
    """先后确认两个型号：recall 恒得到最后写入的型号。"""
    store = _fresh_store(tmp_path_factory)
    session = SessionContext(session_id="s1")

    store.confirm_model(session, user_key=user_key, model_name=first, updated_at=1.0)
    store.confirm_model(session, user_key=user_key, model_name=second, updated_at=2.0)

    recalled = store.recall(user_key)
    assert recalled is not None
    assert recalled.model_name == second


# ---------------------------------------------------------------------------
# 单元测试：持久化失败保留型号（Req 5.3）
# ---------------------------------------------------------------------------


class _FailingLongTermMemory(LongTermMemory):
    """强制 save 失败的长期记忆，用于模拟持久化失败（Req 5.3）。"""

    def save(self, profile):  # type: ignore[override]
        raise ProfilePersistenceError("模拟磁盘写入失败")


def test_persistence_failure_preserves_session_profile(tmp_path_factory):
    """持久化失败：保留 Session 内已确认型号并返回持久化失败提示。"""
    db_path = tmp_path_factory.mktemp("ltm") / "p.db"
    store = _FailingLongTermMemory(str(db_path))
    session = SessionContext(session_id="s1")

    result = store.confirm_model(session, user_key="u1", model_name="GlucoA")

    assert result.persisted is False
    assert result.message == PERSISTENCE_FAILURE_MESSAGE
    # Session 内型号仍保留（不因持久化失败而丢失）。
    assert session.profile is not None
    assert session.profile.model_name == "GlucoA"


# ---------------------------------------------------------------------------
# 单元测试：已存型号复用（Req 5.5）
# ---------------------------------------------------------------------------


def test_existing_profile_is_reused_without_reasking(tmp_path_factory):
    """长期记忆已存型号：has_profile 为真，可据此跳过重复询问。"""
    store = _fresh_store(tmp_path_factory)
    store.confirm_model(
        SessionContext(session_id="s1"), user_key="u1", model_name="GlucoA"
    )

    assert store.has_profile("u1") is True
    assert store.has_profile("unknown_user") is False
