# -*- coding: utf-8 -*-
"""流水线装配：优先用 LangGraph，没有就退回内置等价实现。

     resolve -> compose -> parse -+-> arrange -> emit
                          ^    |  |
                          |    +-> repair
                          +----(重试)

装配逻辑只有这一个文件依赖 langgraph，其余节点是纯函数，
所以「换掉编排框架」的成本约等于改这个文件。
"""
from __future__ import annotations

from . import llm, nodes

ENGINE = "mini"


def _graph_cls():
    """返回 (StateGraph, END, 引擎名)。"""
    global ENGINE
    for imp in ("langgraph.graph",):
        try:
            mod = __import__(imp, fromlist=["StateGraph", "END"])
            ENGINE = "langgraph"
            return mod.StateGraph, mod.END
        except Exception:
            continue
    from ._mini import END, StateGraph
    ENGINE = "mini"
    return StateGraph, END


# 导入时先探一次：这样 --doctor / Web 界面 / state_payload 在第一次 run 之前
# 也能报出真实引擎，而不是一直显示默认值 mini。
_graph_cls()


def route_after_parse(state: dict) -> str:
    if not state.get("errors"):
        return "arrange"
    if state.get("attempts", 0) < nodes.MAX_ATTEMPTS and llm.available():
        return "repair"
    return "fail"


def route_after_arrange(state: dict) -> str:
    return "emit" if not state.get("errors") else "fail"


def _node(fn):
    """把「就地改 state 的纯函数」包成 LangGraph 节点。

    LangGraph 只认节点 return 出来的通道增量（节点里对入参 dict 的原地修改会被丢弃），
    所以这里先拷贝一份，让节点尽情改，再把整份 state 返回。
    """
    def step(state: dict) -> dict:
        st = dict(state)
        delta = fn(st) or {}
        st.update(delta)
        return st
    step.__name__ = getattr(fn, "__name__", "step")
    return step


def build(engine: str = "auto"):
    StateGraph, END = _graph_cls()
    if engine == "mini":
        from ._mini import END as MEND, StateGraph as MStateGraph
        StateGraph, END, ENGINE = MStateGraph, MEND, "mini"
    elif engine == "langgraph":
        from langgraph.graph import END as LEND, StateGraph as LStateGraph  # type: ignore
        StateGraph, END, ENGINE = LStateGraph, LEND, "langgraph"

    try:
        g = StateGraph(dict)
    except Exception:                                  # 老版本 langgraph 要求 schema
        from ._mini import END as MEND, StateGraph as MStateGraph
        StateGraph, END, ENGINE = MStateGraph, MEND, "mini"
        g = StateGraph(dict)

    g.add_node("resolve", _node(nodes.resolve))
    g.add_node("compose", _node(nodes.compose))
    g.add_node("parse", _node(nodes.parse))
    g.add_node("repair", _node(nodes.repair))
    g.add_node("arrange", _node(nodes.arrange_node))
    g.add_node("emit", _node(nodes.emit))

    g.set_entry_point("resolve")
    g.add_edge("resolve", "compose")
    g.add_edge("compose", "parse")
    g.add_conditional_edges("parse", route_after_parse,
                            {"arrange": "arrange", "repair": "repair", "fail": END})
    g.add_edge("repair", "parse")
    g.add_conditional_edges("arrange", route_after_arrange, {"emit": "emit", "fail": END})
    g.add_edge("emit", END)
    return g.compile()


def run(song: str, out_dir: str = "out", beat_ms: int | None = None,
        tempo_bpm: float = 120.0, engine: str = "auto", title: str = "",
        min_gap_ms: int = 350) -> dict:
    """跑一首歌，返回最终 state（含 steps / result / trace / errors）。

    min_gap_ms=0 关闭「余音防糊」自动降速，用于复现用户 500ms/拍的既有曲目。
    """
    app = build(engine)
    state = {"input": song, "title": title, "out_dir": out_dir,
             "beat_ms": beat_ms, "tempo_bpm": tempo_bpm,
             "min_gap_ms": min_gap_ms,
             "attempts": 0, "errors": [], "trace": []}
    return app.invoke(state)
