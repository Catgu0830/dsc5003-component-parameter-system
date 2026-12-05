#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""最强 RAG 的核心方法（单文件版）。

流程：
  结构化文档 ──> 父块（段落 + 整表）
        ├─ 向量索引（embedding，文本截断 5000 字符）
        └─ BM25 索引
  查询（型号 + 参数）
        ├─ LLM 查询扩展（3 条变体）
        ├─ 每条变体：向量 top-10 + BM25 top-10
        ├─ RRF 融合 → 候选 25
        ├─ LLM 重排 → 保留 10
        └─ 整表 + 段落进上下文（正文 40k / 表格 80k 字符）
  生成：Prompt v7 + 取值约定 → JSON（value/min/max/qualifier/scope/raw/condition/basis）

用法见 example.py 或：
  python strong_rag.py --content path/to/xxx_content.json --part STM32F103C8 \
      --param "IDD in Run mode" --unit mA --convention "fHCLK=72MHz, 3.3V, 25C, 全外设开"
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .rag_prompts import V7_SYSTEM, EXPAND_PROMPT, RERANK_PROMPT, render_user_prompt

# ───────────────────────── 超参（与论文实验一致） ─────────────────────────
EMBED_MODEL = os.getenv("EMBED_MODEL", "text-embedding-v2")
EMBED_BATCH = 20
N_QUERY_VARIANTS = 3
TOP_K_PER_QUERY = 10
TOP_K_RERANK_INPUT = 25
TOP_K_FINAL = 10
EMB_CHARS = 5000
BODY_CAP = 40000
TABLE_CAP = 80000
RRF_K = 60
MODEL = os.getenv("LLM_MODEL", "qwen-plus")
BASE_URL = os.getenv("LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")


# ───────────────────────── 配置 ─────────────────────────
def _load_env():
    """从脚本目录或上一级读取 .env（零依赖）。"""
    for d in (Path(__file__).resolve().parent, Path(__file__).resolve().parent.parent):
        f = d / ".env"
        if not f.exists():
            continue
        for line in f.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k, v = k.strip(), v.strip().strip("'\"")
            if k and k not in os.environ:
                os.environ[k] = v


_load_env()


class ModelAuthError(RuntimeError):
    """The model endpoint rejected the API key (401/403)."""


def is_auth_error(exc) -> bool:
    text = str(exc).lower()
    return ("401" in text or "403" in text or "unauthorized" in text
            or "invalid api key" in text or "authentication" in text)


# ───────────────────────── LLM ─────────────────────────
class LLM:
    """OpenAI 兼容客户端（DashScope / vLLM / OpenAI 均可）。"""

    def __init__(self, model: str = None, temperature: float = 0.0,
                 api_key: str = None, base_url: str = None,
                 embed_model: str = None):
        from openai import OpenAI
        key = api_key or os.getenv("DASHSCOPE_API_KEY") or os.getenv("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("请设置 DASHSCOPE_API_KEY 或 OPENAI_API_KEY")
        self.client = OpenAI(
            api_key=key,
            base_url=base_url or BASE_URL,
            timeout=60,
            max_retries=1,
        )
        self.model = model or MODEL
        self.embed_model = embed_model or EMBED_MODEL
        self.temperature = temperature

    def chat(self, messages: List[Dict[str, str]]) -> Dict[str, Any]:
        try:
            resp = self.client.chat.completions.create(
                model=self.model, messages=messages, temperature=self.temperature)
        except Exception as exc:
            if is_auth_error(exc):
                raise ModelAuthError(f"model API key rejected: {exc}") from exc
            raise
        return {"text": resp.choices[0].message.content or "",
                "tokens": resp.usage.total_tokens if resp.usage else 0}

    def embed(self, texts: List[str], progress=None) -> np.ndarray:
        vecs: List[List[float]] = []
        total = len(texts)
        for i in range(0, total, EMBED_BATCH):
            batch = texts[i:i + EMBED_BATCH]
            try:
                r = self.client.embeddings.create(model=self.embed_model, input=batch)
                vecs.extend([d.embedding for d in r.data])
            except Exception as exc:
                if is_auth_error(exc):
                    raise ModelAuthError(f"model API key rejected: {exc}") from exc
                vecs.extend([[0.0] * 1536 for _ in batch])
            if progress is not None:
                try:
                    progress(min(i + len(batch), total), total)
                except Exception:
                    pass
        arr = np.asarray(vecs, dtype=np.float32)
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return arr / norms


# ───────────────────────── 文档解析 ─────────────────────────
def _html_to_text(html: str) -> str:
    if not html:
        return ""
    t = re.sub(r"</t[dh]>\s*<t[dh][^>]*>", " | ", html)
    t = re.sub(r"</tr>", "\n", t)
    t = re.sub(r"<[^>]+>", "", t)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in t.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _table_map(content: Dict) -> Dict[str, Dict]:
    d = content.get("mineru_dir")
    if not d or not Path(d).is_dir():
        return {}
    cands = [c for c in Path(d).glob("*content_list.json") if "v2" not in c.name.lower()]
    if not cands:
        cands = list(Path(d).glob("*content_list.json"))
    if not cands:
        return {}
    data = json.loads(cands[0].read_text(encoding="utf-8"))
    return {b["img_path"]: b for b in data
            if b.get("type") == "table" and b.get("img_path")}


def build_parents(content_path: Path) -> List[Dict]:
    """把章节树拍平成检索单元：段落父块 + 整表父块。"""
    content = json.loads(Path(content_path).read_text(encoding="utf-8"))
    tmap = _table_map(content)
    parents: List[Dict] = []

    def walk(nodes):
        for n in nodes:
            c = n.get("content") or {}
            title = n.get("title", "")
            nid = n.get("id", "")
            page = (n.get("page_start"), n.get("page_end"))
            text = (c.get("text") or "").strip()
            if text:
                parents.append({"type": "text", "text": text, "title": title,
                                "caption": "", "node_id": nid, "page": page})
            for t in c.get("tables") or []:
                blk = tmap.get(t.get("img_path", ""))
                if not blk:
                    continue
                body = _html_to_text(blk.get("table_body", ""))
                if not body:
                    continue
                parents.append({"type": "table", "text": f"{t.get('caption','')}\n{body}",
                                "title": title, "caption": t.get("caption", ""),
                                "node_id": nid, "page": page})
            walk(n.get("children") or [])

    walk(content.get("sections") or [])
    return parents


# ───────────────────────── BM25 ─────────────────────────
def _tok(s: str) -> List[str]:
    return re.findall(r"[a-zA-Z][a-zA-Z0-9_]*|\d+\.?\d*", s.lower())


class BM25:
    def __init__(self, docs: List[str], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.toks = [_tok(d) for d in docs]
        self.lens = np.array([len(t) for t in self.toks], dtype=np.float32)
        self.avg = float(self.lens.mean()) if len(self.lens) else 1.0
        df = Counter()
        for t in self.toks:
            df.update(set(t))
        self.N = len(docs)
        self.idf = {w: math.log(1 + (self.N - c + 0.5) / (c + 0.5)) for w, c in df.items()}
        self.tf = [Counter(t) for t in self.toks]

    def search(self, q: str, k: int) -> List[int]:
        scores = np.zeros(self.N, dtype=np.float32)
        for w in _tok(q):
            if w not in self.idf:
                continue
            for i, tf in enumerate(self.tf):
                if w in tf:
                    f = tf[w]
                    scores[i] += self.idf[w] * f * (self.k1 + 1) / (
                        f + self.k1 * (1 - self.b + self.b * self.lens[i] / self.avg))
        idx = np.argsort(-scores)[:k]
        return [int(i) for i in idx if scores[i] > 0]


# ───────────────────────── 检索 ─────────────────────────
def expand_queries(q: str, llm: LLM) -> List[str]:
    try:
        r = llm.chat([{"role": "system", "content": "你是芯片数据手册检索专家，只输出 JSON。"},
                      {"role": "user", "content": EXPAND_PROMPT.format(query=q, n=N_QUERY_VARIANTS)}])
        data = parse_json(r["text"])
        variants = [str(v).strip() for v in data.get("queries", []) if str(v).strip()]
        return [q] + variants[:N_QUERY_VARIANTS]
    except Exception:
        return [q]


def retrieve(q: str, parents: List[Dict], vecs: np.ndarray, bm25: BM25,
             llm: LLM, k: int = TOP_K_FINAL) -> List[Dict]:
    queries = expand_queries(q, llm)
    rankings: List[List[int]] = []
    for one in queries:
        qv = llm.embed([one])[0]
        vec_hits = [int(i) for i in np.argsort(-(vecs @ qv))[:TOP_K_PER_QUERY]]
        rankings.append(vec_hits)
        rankings.append(bm25.search(one, TOP_K_PER_QUERY))
    fused: Dict[int, float] = defaultdict(float)
    for rlist in rankings:
        for rank, idx in enumerate(rlist, 1):
            fused[idx] += 1.0 / (RRF_K + rank)
    cand = [i for i, _ in sorted(fused.items(), key=lambda x: -x[1])[:TOP_K_RERANK_INPUT]]
    cands = [parents[i] for i in cand]

    if len(cands) <= k:
        return cands
    for i, c in enumerate(cands):
        c["_i"] = i
    chunks = "\n\n".join(
        f"[{i}] [{c['node_id']} {c['title']}] ({c['type']})  "
        f"{c['text'][:280].replace(chr(10), ' ')}" for i, c in enumerate(cands))
    try:
        r = llm.chat([{"role": "system", "content": "你是芯片数据手册检索专家，只输出 JSON。"},
                      {"role": "user", "content": RERANK_PROMPT.format(
                          query=q, n=len(cands), n_minus_1=len(cands) - 1, k=k, chunks=chunks)}])
        idxs = [i for i in parse_json(r["text"]).get("selected", [])
                if isinstance(i, int) and 0 <= i < len(cands)]
        if idxs:
            return [cands[i] for i in idxs[:k]]
    except Exception:
        pass
    return cands[:k]


def build_context(selected: List[Dict]) -> Tuple[str, str, str, str]:
    body, tables, titles, ps, pe = [], [], [], [], []
    for i, p in enumerate(selected, 1):
        titles.append(p.get("title") or "")
        a, b = p.get("page") or (None, None)
        if isinstance(a, int):
            ps.append(a)
        if isinstance(b, int):
            pe.append(b)
        if p.get("type") == "table":
            tables.append(f"### 表 {i}: {p.get('caption') or p.get('title') or ''}\n{p['text']}")
        else:
            body.append(f"## [{p.get('title','')}]\n{p['text']}")
    title = " / ".join(dict.fromkeys(t for t in titles if t))[:200]
    page_range = f"{min(ps)}-{max(pe)}" if ps and pe else ""
    return ("\n\n".join(body)[:BODY_CAP], "\n\n".join(tables)[:TABLE_CAP], title, page_range)


# ───────────────────────── 生成 ─────────────────────────
def parse_json(text: str) -> Dict:
    if not text:
        return {}
    s = text.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\n?|```$", "", s).strip()
    a, b = s.find("{"), s.rfind("}")
    if a >= 0 and b > a:
        s = s[a:b + 1]
    try:
        return json.loads(s, strict=False)
    except Exception:
        return {}


def extract(content_path: Path, part: str, param: str, *, shape: str = "scalar",
            unit: str = "", convention: str = "", llm: Optional[LLM] = None,
            parents_cache: Optional[List[Dict]] = None) -> Dict:
    """核心入口：从一份结构化手册里，为某个型号抽一个参数。"""
    llm = llm or LLM()
    parents = parents_cache if parents_cache is not None else build_parents(content_path)
    texts = [p["text"][:EMB_CHARS] for p in parents]
    vecs = llm.embed(texts)
    bm25 = BM25(texts)

    q = f"{part}: {param}"
    sel = retrieve(q, parents, vecs, bm25, llm)
    body, tables, title, pages = build_context(sel)
    user = render_user_prompt(part=part, name=param, shape=shape, unit=unit,
                              convention=convention, title=title, page_range=pages,
                              body=body, tables=tables)
    r = llm.chat([{"role": "system", "content": V7_SYSTEM},
                  {"role": "user", "content": user}])
    out = parse_json(r["text"])
    out.setdefault("_meta", {})
    out["_meta"].update({"tokens": r["tokens"], "context_sections": [p["node_id"] for p in sel]})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--content", required=True, help="xxx_content.json 路径")
    ap.add_argument("--part", required=True)
    ap.add_argument("--param", required=True)
    ap.add_argument("--shape", default="scalar")
    ap.add_argument("--unit", default="")
    ap.add_argument("--convention", default="")
    a = ap.parse_args()
    res = extract(Path(a.content), a.part, a.param, shape=a.shape,
                  unit=a.unit, convention=a.convention)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
