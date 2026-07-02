"""短期记忆环形缓冲的属性测试（任务 4.2）。

- Property 17：短期记忆环形缓冲不变量（Req 5.1）
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from app.core.models import SessionContext
from app.memory.short_term import ShortTermMemory

MAX_TURNS = SessionContext.MAX_TURNS


# ---------------------------------------------------------------------------
# Property 17: 短期记忆环形缓冲不变量（Req 5.1）
# ---------------------------------------------------------------------------


# Feature: glucose-meter-assistant, Property 17: 短期记忆环形缓冲不变量
@given(
    contents=st.lists(
        st.text(min_size=0, max_size=30), min_size=0, max_size=60
    )
)
def test_property_17_ring_buffer_invariant(contents):
    """任意追加序列：长度不超过 20，且超出时恰好保留最近的 20 轮（丢弃最早）。"""
    session = SessionContext(session_id="s1")

    # 记录期望的完整追加序列（内容 + 递增时间戳），以便核对“保留最近 N 轮”。
    expected_sequence = []
    for idx, content in enumerate(contents):
        role = "user" if idx % 2 == 0 else "system"
        ShortTermMemory.add_turn(session, role, content, timestamp=float(idx))
        expected_sequence.append((role, content, float(idx)))

    # 不变量 1：长度绝不超过上限。
    assert len(session.turns) <= MAX_TURNS

    # 不变量 2：保留的恰为最近的 min(len, MAX_TURNS) 轮，按时间顺序（旧->新）。
    expected_tail = expected_sequence[-MAX_TURNS:]
    actual = [(t.role, t.content, t.timestamp) for t in session.turns]
    assert actual == expected_tail

    # 不变量 3：时间戳单调不减（最早的在头部，最新的在尾部）。
    timestamps = [t.timestamp for t in session.turns]
    assert timestamps == sorted(timestamps)


# Feature: glucose-meter-assistant, Property 17: 短期记忆环形缓冲不变量
@given(n=st.integers(min_value=0, max_value=100))
def test_property_17_length_capped(n):
    """追加 n 轮后长度恒为 min(n, MAX_TURNS)。"""
    session = SessionContext(session_id="s2")
    for idx in range(n):
        ShortTermMemory.add_turn(session, "user", f"m{idx}", timestamp=float(idx))
    assert len(session.turns) == min(n, MAX_TURNS)


def test_build_injection_includes_profile_and_recent_turns():
    """注入文本包含已确认型号与近期对话（injection 接口）。"""
    from app.core.models import GlucometerProfile

    session = SessionContext(session_id="s3")
    session.profile = GlucometerProfile(
        user_key="u1", model_name="GlucoA", updated_at=1.0
    )
    ShortTermMemory.add_turn(session, "user", "如何校准？", timestamp=1.0)
    ShortTermMemory.add_turn(session, "system", "见说明书 4.2 节", timestamp=2.0)

    text = ShortTermMemory.build_injection(session)
    assert "GlucoA" in text
    assert "如何校准？" in text
    assert "见说明书 4.2 节" in text


def test_build_injection_empty_session_returns_empty_string():
    """空会话且无型号时注入文本为空字符串。"""
    session = SessionContext(session_id="s4")
    assert ShortTermMemory.build_injection(session) == ""
