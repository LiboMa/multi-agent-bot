"""短期记忆环形缓冲（Short-Term Memory Ring Buffer）。

本模块实现 Memory_Manager 的短期记忆部分：在 ``SessionContext`` 上维护
最近 ``SessionContext.MAX_TURNS``（默认 20）轮用户与系统对话记录，并在超过
上限时按时间顺序丢弃最早的记录（Req 5.1）。同时提供会话上下文注入
（injection）接口，将近若干轮对话（以及已确认的血糖仪型号）格式化为可注入
到 prompt 的文本。

关联需求：
- Req 5.1：维护最近 20 轮对话，超过 20 轮时按时间顺序丢弃最早记录，
  并支持会话上下文注入。
"""

from __future__ import annotations

from typing import List, Optional

from app.core.models import ConversationTurn, SessionContext


class ShortTermMemory:
    """短期记忆管理器（环形缓冲）。

    以 ``SessionContext.turns`` 作为底层存储，保证任何时刻其长度不超过
    ``SessionContext.MAX_TURNS``。所有写入均通过本类提供的方法完成，
    以确保环形裁剪不变量始终成立。
    """

    @staticmethod
    def _max_turns() -> int:
        """短期记忆上限（来自 SessionContext.MAX_TURNS，Req 5.1）。"""
        return SessionContext.MAX_TURNS

    @classmethod
    def append_turn(
        cls, context: SessionContext, turn: ConversationTurn
    ) -> SessionContext:
        """向会话追加一轮对话，并将其裁剪到最近 MAX_TURNS 轮。

        当追加导致总轮数超过上限时，按时间顺序（列表头部为最早）丢弃最早的
        记录，仅保留最近的 MAX_TURNS 轮（Req 5.1）。

        Args:
            context: 目标会话上下文。
            turn: 待追加的对话轮。

        Returns:
            同一个（就地修改后的）``SessionContext`` 实例，便于链式调用。
        """
        context.turns.append(turn)
        cls.trim(context)
        return context

    @classmethod
    def add_turn(
        cls,
        context: SessionContext,
        role: str,
        content: str,
        timestamp: float,
    ) -> ConversationTurn:
        """便捷方法：根据字段构造 ``ConversationTurn`` 并追加。

        Args:
            context: 目标会话上下文。
            role: 角色，"user" 或 "system"。
            content: 对话内容。
            timestamp: 时间戳（用于按时间顺序裁剪）。

        Returns:
            新追加的 ``ConversationTurn`` 实例。
        """
        turn = ConversationTurn(role=role, content=content, timestamp=timestamp)
        cls.append_turn(context, turn)
        return turn

    @classmethod
    def trim(cls, context: SessionContext) -> SessionContext:
        """将会话短期记忆裁剪到最近 MAX_TURNS 轮。

        若当前轮数不超过上限则不做修改；否则丢弃列表头部（最早）多余的记录，
        保留末尾（最近）的 MAX_TURNS 轮（Req 5.1）。

        Args:
            context: 目标会话上下文。

        Returns:
            同一个（就地修改后的）``SessionContext`` 实例。
        """
        max_turns = cls._max_turns()
        if len(context.turns) > max_turns:
            # 保留最近 max_turns 轮，丢弃最早的记录（按时间顺序）。
            context.turns = context.turns[-max_turns:]
        return context

    @classmethod
    def recent_turns(
        cls, context: SessionContext, limit: Optional[int] = None
    ) -> List[ConversationTurn]:
        """返回最近的若干轮对话（按时间从旧到新）。

        Args:
            context: 目标会话上下文。
            limit: 返回的最大轮数；``None`` 表示返回全部（至多 MAX_TURNS 轮）。

        Returns:
            对话轮列表（浅拷贝），最旧的在前、最新的在后。
        """
        turns = context.turns
        if limit is None or limit >= len(turns):
            return list(turns)
        if limit <= 0:
            return []
        return list(turns[-limit:])

    @classmethod
    def build_injection(
        cls,
        context: SessionContext,
        limit: Optional[int] = None,
        include_profile: bool = True,
    ) -> str:
        """构建可注入到 prompt 的会话上下文文本（injection 接口）。

        将最近若干轮对话格式化为可读文本；当会话已确认血糖仪型号且
        ``include_profile`` 为真时，在开头附上型号信息，供后续处理复用而无需
        重复询问（配合 Req 5.4/5.5 的长期记忆注入）。

        Args:
            context: 目标会话上下文。
            limit: 注入的最大对话轮数；``None`` 表示注入全部保留的轮次。
            include_profile: 是否在注入文本中包含血糖仪型号信息。

        Returns:
            格式化后的上下文文本；无可注入内容时返回空字符串。
        """
        lines: List[str] = []

        if include_profile and context.profile is not None:
            lines.append(f"已知血糖仪型号：{context.profile.model_name}")

        turns = cls.recent_turns(context, limit)
        if turns:
            lines.append("近期对话记录：")
            for turn in turns:
                speaker = "用户" if turn.role == "user" else "系统"
                lines.append(f"{speaker}：{turn.content}")

        return "\n".join(lines)
