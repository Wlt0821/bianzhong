# -*- coding: utf-8 -*-
"""LangGraph 缺失时的极简替代实现（同 API 子集，纯标准库）。

只用到这里需要的四个能力：add_node / add_edge / add_conditional_edges /
set_entry_point / compile。装好 langgraph 后，graph.py 会自动切回官方实现，
节点代码一行不用改。
"""
from __future__ import annotations


class _End:
    def __repr__(self):
        return "END"


END = _End()


class _Compiled:
    def __init__(self, builder):
        self._b = builder

    def invoke(self, state: dict, config: dict | None = None) -> dict:
        state = dict(state)
        node = self._b.entry
        guard = 0
        while node is not END and guard < 100:
            guard += 1
            fn = self._b.nodes[node]
            out = fn(state, config or {}) if _takes_config(fn) else fn(state)
            if out:
                state.update(out)
            nxt = None
            for src, router, mapping in self._b.cond:
                if src == node:
                    label = router(state)
                    nxt = mapping.get(label, label) if mapping else label
                    break
            if nxt is None:
                nxt = self._b.edges.get(node, END)
            node = nxt
        return state

    def stream(self, state: dict, config: dict | None = None):
        """逐节点产出 (节点名, 状态快照)，供 CLI 打思考轨迹。"""
        state = dict(state)
        node = self._b.entry
        guard = 0
        while node is not END and guard < 100:
            guard += 1
            fn = self._b.nodes[node]
            out = fn(state, config or {}) if _takes_config(fn) else fn(state)
            if out:
                state.update(out)
            yield node, dict(state)
            nxt = None
            for src, router, mapping in self._b.cond:
                if src == node:
                    label = router(state)
                    nxt = mapping.get(label, label) if mapping else label
                    break
            if nxt is None:
                nxt = self._b.edges.get(node, END)
            node = nxt


def _takes_config(fn) -> bool:
    import inspect
    try:
        return len(inspect.signature(fn).parameters) >= 2
    except (TypeError, ValueError):
        return False


class StateGraph:
    def __init__(self, schema=None):
        self.schema = schema
        self.nodes: dict = {}
        self.edges: dict = {}
        self.cond: list = []
        self.entry = None

    def add_node(self, name, fn):
        self.nodes[name] = fn
        return self

    def add_edge(self, src, dst):
        self.edges[src] = dst
        return self

    def add_conditional_edges(self, src, router, mapping=None):
        self.cond.append((src, router, mapping))
        return self

    def set_entry_point(self, name):
        self.entry = name
        return self

    def compile(self, **_kw):
        if self.entry is None:
            raise ValueError("没有设置入口节点")
        return _Compiled(self)
