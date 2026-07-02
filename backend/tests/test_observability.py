"""可观察性 / Logger 的属性测试与单元测试。

覆盖任务 6.2 / 6.3 / 6.4 / 6.5：
- Property 23：每个参与 Agent 产生完整日志（Req 6.4, 7.1）
- Property 24：路由日志字段完整（Req 7.2）
- Property 25：汇总 Token 等于各 Agent 输入输出之和（Req 7.3）
- 单元测试：模型调用失败时记失败日志并保留其他日志（Req 7.4）
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from app.core.observability import ObservabilityLogger

# 参与 Agent 的调用规格：(agent_name, model_name, input_tokens, output_tokens)
_agent_calls = st.lists(
    st.tuples(
        st.text(min_size=1, max_size=20),  # agent_name
        st.text(min_size=1, max_size=20),  # model_name
        st.integers(min_value=0, max_value=100_000),  # input_tokens
        st.integers(min_value=0, max_value=100_000),  # output_tokens
    ),
    min_size=1,
    max_size=10,
)


# ---------------------------------------------------------------------------
# Property 23: 每个参与 Agent 产生完整日志（Req 6.4, 7.1）
# ---------------------------------------------------------------------------


# Feature: glucose-meter-assistant, Property 23: 每个参与 Agent 产生完整日志
@given(session_id=st.text(min_size=1, max_size=12), calls=_agent_calls)
def test_property_23_each_agent_full_log(session_id, calls):
    """每个参与 Agent 恰产生一条含五字段的调用日志。"""
    logger = ObservabilityLogger()
    for agent_name, model_name, in_tok, out_tok in calls:
        logger.log_agent_invocation(
            session_id=session_id,
            agent_name=agent_name,
            model_name=model_name,
            input_tokens=in_tok,
            output_tokens=out_tok,
        )

    records = logger.get_agent_invocations(session_id)
    # 恰好每次调用产生一条日志。
    assert len(records) == len(calls)
    for rec, (agent_name, model_name, in_tok, out_tok) in zip(records, calls):
        assert rec.session_id == session_id
        assert rec.agent_name == agent_name
        assert rec.model_name == model_name
        assert rec.input_tokens == in_tok
        assert rec.output_tokens == out_tok


# ---------------------------------------------------------------------------
# Property 24: 路由日志字段完整（Req 7.2）
# ---------------------------------------------------------------------------


# Feature: glucose-meter-assistant, Property 24: 路由日志字段完整
@given(
    session_id=st.text(min_size=1, max_size=12),
    source_agent=st.text(min_size=1, max_size=20),
    target_agent=st.text(min_size=1, max_size=20),
    timestamp=st.floats(min_value=0.0, max_value=1e12, allow_nan=False),
)
def test_property_24_routing_log_fields(
    session_id, source_agent, target_agent, timestamp
):
    """一次分发产生的路由日志含 session / 源 / 目标 / 时间戳四字段。"""
    logger = ObservabilityLogger()
    record = logger.log_routing(
        session_id=session_id,
        source_agent=source_agent,
        target_agent=target_agent,
        timestamp=timestamp,
    )

    assert record.session_id == session_id
    assert record.source_agent == source_agent
    assert record.target_agent == target_agent
    assert record.timestamp == timestamp
    assert logger.get_routing_logs(session_id) == [record]


# ---------------------------------------------------------------------------
# Property 25: 汇总 Token 等于各 Agent 输入输出之和（Req 7.3）
# ---------------------------------------------------------------------------


# Feature: glucose-meter-assistant, Property 25: 汇总 Token 等于各 Agent 输入输出之和
@given(session_id=st.text(min_size=1, max_size=12), calls=_agent_calls)
def test_property_25_summary_token_sum(session_id, calls):
    """汇总日志 Token 总量恒等于所有 Agent 输入与输出 Token 之和。"""
    logger = ObservabilityLogger()
    for agent_name, model_name, in_tok, out_tok in calls:
        logger.log_agent_invocation(
            session_id=session_id,
            agent_name=agent_name,
            model_name=model_name,
            input_tokens=in_tok,
            output_tokens=out_tok,
        )

    summary = logger.log_summary(session_id)

    expected_in = sum(c[2] for c in calls)
    expected_out = sum(c[3] for c in calls)
    assert summary.total_input_tokens == expected_in
    assert summary.total_output_tokens == expected_out
    assert summary.total_tokens == expected_in + expected_out
    assert summary.agent_count == len(calls)


# Feature: glucose-meter-assistant, Property 25: 汇总 Token 等于各 Agent 输入输出之和
@given(
    session_id=st.text(min_size=1, max_size=12),
    other_session=st.text(min_size=1, max_size=12),
    calls=_agent_calls,
)
def test_property_25_summary_isolated_per_session(session_id, other_session, calls):
    """汇总仅统计目标 Session 的日志，不混入其他 Session。"""
    logger = ObservabilityLogger()
    for agent_name, model_name, in_tok, out_tok in calls:
        logger.log_agent_invocation(session_id, agent_name, model_name, in_tok, out_tok)
        # 向另一个 Session 也写入干扰日志。
        logger.log_agent_invocation(other_session, agent_name, model_name, 999, 999)

    summary = logger.log_summary(session_id)
    expected = sum(c[2] + c[3] for c in calls)
    # 当两个 session_id 相同时干扰日志也应计入；分别处理以保持不变量正确。
    if session_id == other_session:
        expected += len(calls) * (999 + 999)
    assert summary.total_tokens == expected


# ---------------------------------------------------------------------------
# 单元测试：失败日志保留其他记录（Req 7.4）
# ---------------------------------------------------------------------------


def test_model_failure_log_preserves_other_records():
    """记录模型失败日志时，已有的调用/路由/汇总日志均被保留（Req 7.4）。"""
    logger = ObservabilityLogger()
    session_id = "s1"

    logger.log_agent_invocation(session_id, "Router_Agent", "light", 10, 5)
    logger.log_routing(session_id, "Router_Agent", "Knowledge_Retrieval_Agent", 1.0)
    logger.log_summary(session_id)

    failure = logger.log_model_failure(
        session_id, "Knowledge_Retrieval_Agent", reason="provider timeout"
    )

    # 失败日志字段完整。
    assert failure.session_id == session_id
    assert failure.agent_name == "Knowledge_Retrieval_Agent"
    assert failure.reason == "provider timeout"

    # 其他日志记录被完整保留。
    assert len(logger.get_agent_invocations(session_id)) == 1
    assert len(logger.get_routing_logs(session_id)) == 1
    assert len(logger.get_summaries(session_id)) == 1
    assert len(logger.get_failures(session_id)) == 1
