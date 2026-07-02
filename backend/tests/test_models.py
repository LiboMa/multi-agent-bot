"""核心数据模型结构约束的单元测试（任务 2.2）。

覆盖引用结构（Req 2.4）、报告四部分（Req 4.2）、短期记忆上限（Req 5.1）等
结构约束的边界与错误情况。
"""

from __future__ import annotations

import pytest

from app.core.models import (
    ConsultationReport,
    ConversationTurn,
    GlucometerProfile,
    Intent,
    SessionContext,
    SourceCitation,
)


# ---------------------------------------------------------------------------
# SourceCitation（Req 2.4）：file_name 非空，且 page/section 至少其一非空
# ---------------------------------------------------------------------------


def test_source_citation_valid_with_page():
    citation = SourceCitation(doc_id="d1", file_name="manual.pdf", page=12)
    assert citation.page == 12


def test_source_citation_valid_with_section():
    citation = SourceCitation(doc_id="d1", file_name="manual.pdf", section="4.2 校准")
    assert citation.section == "4.2 校准"


@pytest.mark.parametrize("bad_name", ["", "   "])
def test_source_citation_rejects_empty_file_name(bad_name):
    with pytest.raises(ValueError):
        SourceCitation(doc_id="d1", file_name=bad_name, page=1)


def test_source_citation_rejects_missing_page_and_section():
    with pytest.raises(ValueError):
        SourceCitation(doc_id="d1", file_name="manual.pdf")


def test_source_citation_rejects_blank_section_without_page():
    with pytest.raises(ValueError):
        SourceCitation(doc_id="d1", file_name="manual.pdf", section="   ")


# ---------------------------------------------------------------------------
# ConversationTurn：role 必须为 user / system
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("role", ["user", "system"])
def test_conversation_turn_valid_roles(role):
    turn = ConversationTurn(role=role, content="hi", timestamp=1.0)
    assert turn.role == role


@pytest.mark.parametrize("role", ["assistant", "", "USER", "bot"])
def test_conversation_turn_rejects_invalid_role(role):
    with pytest.raises(ValueError):
        ConversationTurn(role=role, content="hi", timestamp=1.0)


# ---------------------------------------------------------------------------
# GlucometerProfile：user_key 与 model_name 非空
# ---------------------------------------------------------------------------


def test_glucometer_profile_valid():
    profile = GlucometerProfile(user_key="u1", model_name="GlucoA", updated_at=1.0)
    assert profile.model_name == "GlucoA"


@pytest.mark.parametrize(
    "user_key,model_name",
    [("", "GlucoA"), ("   ", "GlucoA"), ("u1", ""), ("u1", "  ")],
)
def test_glucometer_profile_rejects_empty_fields(user_key, model_name):
    with pytest.raises(ValueError):
        GlucometerProfile(user_key=user_key, model_name=model_name, updated_at=1.0)


# ---------------------------------------------------------------------------
# SessionContext：短期记忆上限常量为 20（Req 5.1）
# ---------------------------------------------------------------------------


def test_session_context_max_turns_is_20():
    assert SessionContext.MAX_TURNS == 20


def test_session_context_defaults_are_empty():
    session = SessionContext(session_id="s1")
    assert session.turns == []
    assert session.qa_entries == []
    assert session.profile is None


# ---------------------------------------------------------------------------
# ConsultationReport（Req 4.2）：四部分均非空
# ---------------------------------------------------------------------------


def _valid_report_kwargs():
    return dict(
        session_id="s1",
        questions=["如何校准？"],
        advice_points=["按说明书 4.2 节操作"],
        citations=[SourceCitation(doc_id="d1", file_name="m.pdf", page=1)],
        disclaimer="本系统不构成医疗诊断，建议异常时咨询医生。",
    )


def test_consultation_report_valid():
    report = ConsultationReport(**_valid_report_kwargs())
    assert report.questions and report.advice_points and report.citations


@pytest.mark.parametrize("empty_field", ["questions", "advice_points", "citations"])
def test_consultation_report_rejects_empty_list_parts(empty_field):
    kwargs = _valid_report_kwargs()
    kwargs[empty_field] = []
    with pytest.raises(ValueError):
        ConsultationReport(**kwargs)


@pytest.mark.parametrize("blank", ["", "   "])
def test_consultation_report_rejects_blank_disclaimer(blank):
    kwargs = _valid_report_kwargs()
    kwargs["disclaimer"] = blank
    with pytest.raises(ValueError):
        ConsultationReport(**kwargs)


# ---------------------------------------------------------------------------
# Intent 枚举：五元集合
# ---------------------------------------------------------------------------


def test_intent_enum_has_exactly_five_members():
    assert {i.value for i in Intent} == {
        "usage_guidance",
        "troubleshooting",
        "numeric_interpretation",
        "chit_chat",
        "out_of_scope",
    }
