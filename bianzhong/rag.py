# -*- coding: utf-8 -*-
"""RAG 预留层。

现在：本地词法检索（零依赖，断网可用），语料是 corpus/scores.json ——
      曲名 / 别名 / 歌词 / 标签 / 简谱全文。
以后：把 backend 换成 chromadb / Milvus / pgvector，接口不变；
      `KnowledgeBase.search()` 的返回结构是稳定的，上层节点不用改。

三类文档（doc.kind）：
    score      简谱（可直接进编配）
    knowledge  乐理/编钟/非遗知识（喂给 compose 的提示词）
    legacy     历史改编记录（同一首歌改过哪些版本，供 few-shot）
"""
from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

CORPUS_DIR = Path(__file__).resolve().parent.parent / "corpus"

_NOISE = re.compile(r"[\s《》<>【】\[\]()（）,，.。!！?？·\-—_]")


def normalize(text: str) -> str:
    return _NOISE.sub("", (text or "").lower())


@dataclass
class Doc:
    id: str
    kind: str
    title: str
    text: str
    meta: dict = field(default_factory=dict)
    score: float = 0.0

    def as_dict(self):
        return {"id": self.id, "kind": self.kind, "title": self.title,
                "score": round(self.score, 3), "meta": self.meta}


class KnowledgeBase:
    """一个够用的检索器：精确 > 前缀/包含 > 编辑距离 > 歌词分词命中。"""

    def __init__(self, corpus_dir: Path | None = None, backend: str = "auto"):
        self.corpus_dir = Path(corpus_dir or CORPUS_DIR)
        self.docs: list[Doc] = []
        self.backend = "lexical"
        self._load()
        if backend in ("auto", "chroma"):
            self._try_chroma()

    # ---------- 语料 ----------
    def _load(self):
        for name in ("scores.json", "knowledge.json"):
            path = self.corpus_dir / name
            if not path.exists():
                continue
            for key, entry in json.loads(path.read_text(encoding="utf-8")).items():
                kind = entry.get("kind") or ("score" if "jianpu" in entry else "knowledge")
                text = entry.get("jianpu") or entry.get("text") or ""
                meta = {k: v for k, v in entry.items() if k not in ("jianpu", "text")}
                self.docs.append(Doc(id=f"{name}:{key}", kind=kind,
                                     title=entry.get("title", key), text=text, meta=meta))

    def _try_chroma(self):
        """有 chromadb 就切过去（这一步不改任何上层代码）。"""
        try:
            import chromadb  # type: ignore
        except Exception:
            return
        try:
            client = chromadb.Client()
            col = client.get_or_create_collection("bianzhong")
            if col.count() == 0:
                col.add(ids=[d.id for d in self.docs],
                        documents=[f"{d.title}\n{d.text}\n{json.dumps(d.meta, ensure_ascii=False)}"
                                   for d in self.docs],
                        metadatas=[{"kind": d.kind, "title": d.title} for d in self.docs])
            self._col = col
            self.backend = "chroma"
        except Exception:
            self.backend = "lexical"

    # ---------- 检索 ----------
    def search(self, query: str, kind: str | None = None, k: int = 3) -> list[Doc]:
        q = normalize(query)
        if not q:
            return []
        if self.backend == "chroma":
            try:
                res = self._col.query(query_texts=[query], n_results=k * 3)
                ids = res["ids"][0]
                by_id = {d.id: d for d in self.docs}
                hits = [by_id[i] for i in ids if i in by_id]
                if kind:
                    hits = [d for d in hits if d.kind == kind]
                return hits[:k]
            except Exception:
                self.backend = "lexical"
        scored: list[Doc] = []
        for d in self.docs:
            if kind and d.kind != kind:
                continue
            s = self._score(q, d)
            if s > 0:
                scored.append(Doc(d.id, d.kind, d.title, d.text, d.meta, s))
        scored.sort(key=lambda d: -d.score)
        return scored[:k]

    def _score(self, q: str, d: Doc) -> float:
        title = normalize(d.title)
        aliases = [normalize(a) for a in d.meta.get("aliases", [])]
        s = 0.0
        if q == title or q in aliases:
            s = 1.0
        elif title and (title in q or q in title):
            s = 0.85
        else:
            cands = [title, *aliases]
            s = max((difflib.SequenceMatcher(None, q, c).ratio() for c in cands if c), default=0.0)
            if q in normalize(d.text):
                s = max(s, 0.8)                      # 歌词命中
            for tag in d.meta.get("tags", []):
                if normalize(tag) and normalize(tag) in q:
                    s = max(s, s * 0.5 + 0.4)
        return s if s >= 0.5 else 0.0

    def get(self, doc_id: str) -> Doc | None:
        return next((d for d in self.docs if d.id == doc_id), None)

    def add(self, doc: Doc):
        """运行期增量收录（未来可持久化到向量库）。"""
        self.docs.append(doc)

    def stats(self) -> dict:
        kinds: dict[str, int] = {}
        for d in self.docs:
            kinds[d.kind] = kinds.get(d.kind, 0) + 1
        return {"backend": self.backend, "total": len(self.docs), "kinds": kinds}


_default: KnowledgeBase | None = None


def get_kb() -> KnowledgeBase:
    global _default
    if _default is None:
        _default = KnowledgeBase()
    return _default
