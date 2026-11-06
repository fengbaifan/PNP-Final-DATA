"""三个自定义裁判指标（本项目口径，直调 judge.chat，不继承 DeepEval 内置度量）。

judge 注入对象须有 .chat(messages) -> (text, usage)（tests 用 ScriptJudge，
真实路径用 judges.JudgeLLM——其 chat 委托 _one，成本行进 cost_sink）。
提示词三段模板在 configs/prompts/judge_metrics.md，占位符 {FACT}/{SPAN}/
{ANSWER}/{QUALIFIERS}。三个类不继承 DeepEval 内置度量：judge_layer 负责
把它们与 DeepEval 的 Faithfulness/GEval 并列编排。
"""
from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from experiments.scoring.judges import extract_json

PROMPT_PATH = Path(__file__).resolve().parents[1] / "configs" / "prompts" / "judge_metrics.md"


def _load_sections() -> dict[str, str]:
    """按 ## 标题切提示词文件为段。"""
    out: dict[str, str] = {}
    title, buf = None, []
    for line in PROMPT_PATH.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            if title:
                out[title] = "\n".join(buf).strip()
            title, buf = line[3:].strip(), []
        elif title:
            buf.append(line)
    if title:
        out[title] = "\n".join(buf).strip()
    return out


def _ask(judge, prompt: str) -> dict:
    """调裁判并解析 JSON；解析失败如实抛错（不静默降级）。"""
    text, _ = judge.chat([{"role": "user", "content": prompt}])
    return extract_json(text)


class _VerdictBase(BaseModel):
    reason: str


class EvidenceSupportVerdict(_VerdictBase):
    supported: bool


class CitationVerdict(_VerdictBase):
    relevant: bool


class QualifierVerdict(BaseModel):
    qualifier: str
    preserved: bool
    reason: str


class QualifierVerdicts(BaseModel):
    verdicts: list[QualifierVerdict]


class EvidenceSupportMetric:
    name = "evidence_support"

    def __init__(self, judge, prompt_path: str | None = None):
        self.judge = judge
        self._tpl = _load_sections()["证据支持判定"]

    def measure(self, fact: str, span_text: str | None) -> dict:
        if span_text is None:   # span 不可解析：不耗裁判调用，直接记不支持
            return {"metric": self.name, "score": 0, "supported": False,
                    "reason": "span 不可解析"}
        prompt = self._tpl.replace("{FACT}", fact).replace("{SPAN}", span_text)
        v = EvidenceSupportVerdict.model_validate(_ask(self.judge, prompt))
        return {"metric": self.name, "score": int(v.supported),
                "supported": v.supported, "reason": v.reason}


class CitationValidityMetric:
    name = "citation_validity"

    def __init__(self, judge, resolver):
        self.judge = judge
        self.resolver = resolver
        self._tpl = _load_sections()["引证相关判定"]

    def measure(self, answer: str, citations: list[dict]) -> dict:
        if not citations:   # 无引用：无据题合法，不进分母
            return {"metric": self.name, "score": None, "n": 0,
                    "locatable": None, "details": []}
        details, valid = [], 0
        locatable_all = True
        for c in citations:
            span_text = self.resolver(c.get("source_file"), c.get("source_span"))
            if span_text is None:
                locatable_all = False
                details.append({"n": c.get("n"), "locatable": False,
                                "relevant": False, "reason": "引用不可定位"})
                continue
            prompt = (self._tpl.replace("{ANSWER}", answer)
                      .replace("{SPAN}", span_text))
            v = CitationVerdict.model_validate(_ask(self.judge, prompt))
            ok = bool(v.relevant)
            valid += int(ok)
            details.append({"n": c.get("n"), "locatable": True,
                            "relevant": ok, "reason": v.reason})
        return {"metric": self.name, "score": valid / len(citations),
                "n": len(citations), "locatable": locatable_all,
                "details": details}


class QualifierPreservationMetric:
    name = "qualifier_preservation"

    def __init__(self, judge, prompt_path: str | None = None):
        self.judge = judge
        self._tpl = _load_sections()["限定保留判定"]

    def measure(self, answer: str, qualifiers: list[str]) -> dict:
        if not qualifiers:   # 无限定题不调用裁判，不进分母
            return {"metric": self.name, "score": None, "verdicts": []}
        import json as _json
        prompt = (self._tpl.replace("{ANSWER}", answer)
                  .replace("{QUALIFIERS}", _json.dumps(qualifiers, ensure_ascii=False)))
        vs = QualifierVerdicts.model_validate(_ask(self.judge, prompt)).verdicts
        if not vs:
            return {"metric": self.name, "score": None,
                    "verdicts": [], "reason": "裁判未返回逐项裁决"}
        preserved = sum(1 for v in vs if v.preserved)
        return {"metric": self.name, "score": preserved / len(vs),
                "verdicts": [v.model_dump() for v in vs]}
