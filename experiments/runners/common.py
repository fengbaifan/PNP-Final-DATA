"""运行器共享：章文本加载、LLM 输出 JSON 对象解析三件套、runs 布局写盘、模型配置守卫、slugify 等小工具。

数组版 extract_json_array 与 Timer 已上移 expkit/jsonio.py（依赖反转：
expkit 不得反向依赖 runners——matching.py 与 b0-b3 的计时改从 jsonio 取）。
"""
from __future__ import annotations

import csv
import json
import os
import re
from pathlib import Path

from experiments.expkit import run_bundle
from experiments.expkit.runtime import envload
from experiments.expkit import inputs
# E1 目标词表（spec §5.1/§5.2 公平性控制，2026-11-20）：GraphRAG/LightRAG 框架索引
# 注入与 Twostage 同源的九类纯标签（01-domain/taxonomy-registry.md 的 type 键），
# 直接替换框架默认词表（graphrag 3.3.0 默认 organization/person/geo/event、
# lightrag-hku 1.5.7 内置 11 类指导文本）。只传标签不传释义——九类的语境
# 边界规则（REV-016/036 等）是 Ours-*的处理变量，不进框架基线。GraphRAG 经
# settings.yaml 的 extract_graph.entity_types 注入（graphrag_runner.
# _write_settings），LightRAG 经 addon_params["entity_types_guidance"] 注入
# （lightrag_runner，文本由 entity_types_guidance() 生成）。
# 2026-11-20 起单一来源上移 expkit/entity_types.py（金标草稿预标注
# extract_windows 同词表注入+校验，见该模块 docstring），此处再导出。
from experiments.expkit.entity_types import ENTITY_TYPE_LABELS  # noqa: F401


def entity_types_guidance() -> str:
    """LightRAG 注入用九类标签指导文本（lightrag addon_params 单一非空字符串）。

    框架句式照内置默认指导的原生框架句（"Classify each entity using one
    of the following types. If no type fits, use `Other`."），只替换词表为
    ENTITY_TYPE_LABELS 纯标签清单——与 GraphRAG 注入同一来源，不带释义。
    lightrag-hku 1.5.7 语义：传入即整体替换内置默认，不叠加
    （prompt.py resolve_entity_extraction_prompt_profile：addon_params
    优先于 prompt 文件与内置默认，填入抽取 prompt 唯一槽位
    {entity_types_guidance}；非空字符串校验，空值 ValueError）。
    """
    labels = "\n".join(f"- {t}" for t in ENTITY_TYPE_LABELS)
    return ("Classify each entity using one of the following types. "
            "If no type fits, use `Other`.\n\n" + labels)


#: snapshot_id 的占位标记：出现即视为"未声明版本"。判定只看占位符，
#: 不看 id 形状——2026-11-28 更正：曾把无日期后缀的 glm-5.3 判为"浮动别名"
#: （记作 UNPINNED_ALIAS:glm-5.3），实为该提供方的唯一版本代号，判定标准错误。
_PLACEHOLDER_SNAPSHOT = ("unpinned", "alias", "tbd", "fill_freeze", "placeholder", "todo")


def check_models(models_cfg: dict, roles: tuple[str, ...],
                 system: str, *, require_pinned_snapshot: bool = False) -> dict[str, dict]:
    """框架索引与正式矩阵运行前的模型配置守卫，返回 {role: 角色配置}。

    进入检查前先 load_local_env 物化 experiments/configs/.env（其次仓库根
    .env）到进程环境（setdefault，已设真实变量优先）：GraphRAG 的 graphrag 子进程
    经继承的环境变量拿到 ${ENV} 替换源，LightRAG 直读 os.environ 同样覆盖。

    - 任一角色的 model 仍为 FILL_FREEZE 占位 → ValueError（占位模型不得
      进真实索引，模型冻结后方可）；
    - require_pinned_snapshot=True（Stage2 正式双模型跑批门禁，6.D1 约束 2）：
      snapshot_id 为空或含占位标记 → ValueError。**只查"有没有声明确切版本"，
      不要求形式带日期后缀**——`glm-5.3` 是该提供方的版本代号本身，完全合规；
    - OpenAI 兼容 HTTP 角色（含 api_key_env）的密钥环境变量缺失 → ValueError。
    """
    envload.load_local_env()
    checked: dict[str, dict] = {}
    for role in roles:
        cfg = models_cfg["roles"][role]
        if "FILL_FREEZE" in str(cfg.get("model", "")):
            raise ValueError(f"models.json 角色 {role} 的 model 仍为 FILL_FREEZE 占位"
                             "——models.json 冻结真实模型后方可真实索引")
        if require_pinned_snapshot:
            snap = str(cfg.get("snapshot_id") or "").strip()
            low = snap.lower()
            if not snap or any(t in low for t in _PLACEHOLDER_SNAPSHOT):
                raise ValueError(
                    f"models.json 角色 {role} 的 snapshot_id 未声明确切版本"
                    f"（当前={snap!r}）——正式矩阵每个参评角色须写明版本代号"
                    "（如 DeepSeek-V4.1-Flash-1017 / glm-5.3）"
                )
        if cfg.get("api_key_env") and not os.environ.get(cfg["api_key_env"]):
            raise ValueError(f"{system} 运行缺环境变量 {cfg['api_key_env']}"
                             f"（角色 {role}）")
        checked[role] = cfg
    return checked


def _git_head_commit() -> str:
    import subprocess

    try:
        cp = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(inputs.REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=5,
        )
        return cp.stdout.strip() if cp.returncode == 0 else ""
    except Exception:
        return ""


#: OpenAI 兼容通道（runtime.llm.ChatClient）实际下发的采样温度：与 llm.py 的
#: payload["temperature"] 同源（chat 缺省 0.0，各调用点亦显式传 0.0），故可如实记 0.0。
API_TEMPERATURE = 0.0

#: 无头 CLI 通道：命令行构造里没有采样参数，实际从未下发。
#: - claude CLI 2.1.331 `claude --help` 无 --temperature/--top-p/--top-k/--seed；
#:   且 Anthropic Messages API 2026-10-21 起，请求带 temperature/top_p/top_k 直接
#:   400（即使传默认值），SDK 与 CLI 均已移除这三个参数，缺省按 temperature=1.0
#:   采样（platform.claude.com/docs/en/api/migration-2026-10-21）。
#: 故结论：CLI 轨的温度不可设置、也不可控，_meta.json 只能记 null（= 未下发），
#: 实际生效值是服务端默认——把它写成 0.0 是把"没设"记成"设成了贪婪解码"。
CLI_NO_SAMPLING_PROVIDERS = ("claude-cli", "agy-cli")

#: 各通道温度记号的依据文本（进 _meta.json，供复现与审稿核对）
_SAMPLING_NOTES = {
    "claude-cli": ("claude CLI 无采样参数开关（2.1.331 --help 无 --temperature），"
                   "Messages API 2026-10-21 起带 temperature 即 400；未下发，"
                   "实际取服务端默认（Anthropic 官方为 1.0；本仓 claude-cli 角色"
                   "经第三方代理，其默认值未核实）"),
    "agy-cli": ("agy CLI 通道命令行不含采样参数；未下发，实际取服务端默认"
                "（具体值未核实）"),
}


def framework_call_params(role_cfg: dict | None) -> dict:
    """框架通道交给框架模型调用的采样参数（GraphRAG 写进配置的 call_args，LightRAG 交给适配函数）。

    与直连通道下发的是同一组：温度取 API_TEMPERATURE；角色配置了 thinking 才下发思考开关，
    经 extra_body 进请求体。这个字典既用于真正下发，也用于运行记录（见 sampling_record），两处不会走样。
    """
    params: dict = {"temperature": API_TEMPERATURE}
    thinking = (role_cfg or {}).get("thinking")
    if thinking:
        params["extra_body"] = {"thinking": {"type": thinking}}
    return params


def sampling_record(role_cfg: dict | None, channel: str) -> dict:
    """运行元数据里的采样参数：记这个通道实际下发的东西，没下发就记 None。

    channel 由调用方给出，因为它才知道自己走的哪条路：`http`（直连 /chat/completions）、
    `framework`（经 GraphRAG / LightRAG 的模型调用）、`claude-cli` / `agy-cli`（无头命令行）。
    不按角色的服务方名字推断——同一个服务方既可能被直连、也可能经框架调用，
    此前两条图框架基线的记录正是这样把没下发的设置写成了已下发。
    返回三键：temperature、thinking（实下发的值；None=未下发）与 temperature_note（记号依据）。
    None 不是"缺省 0.0"，读表时不得按 0.0 解释。
    """
    role_cfg = role_cfg or {}
    if channel == "http":
        return {"temperature": API_TEMPERATURE, "thinking": role_cfg.get("thinking"),
                "temperature_note": "OpenAI 兼容 /chat/completions 实下发"}
    if channel == "framework":
        params = framework_call_params(role_cfg)
        return {"temperature": params["temperature"],
                "thinking": role_cfg.get("thinking") if "extra_body" in params else None,
                "temperature_note": "经框架的模型调用下发（GraphRAG 的 call_args / LightRAG 的适配函数）"}
    if channel in CLI_NO_SAMPLING_PROVIDERS:
        return {"temperature": None, "thinking": None,
                "temperature_note": _SAMPLING_NOTES[channel]}
    raise ValueError(f"未知采样通道 {channel!r}（可选：http / framework / claude-cli / agy-cli）")


def client_sampling(client, role_cfg: dict | None = None) -> dict:
    """按客户端自己声明的通道出采样记录：直连客户端会下发采样参数，两个无头命令行客户端不会，以它为准。"""
    cfg = role_cfg if isinstance(role_cfg, dict) else getattr(client, "cfg", None)
    return sampling_record(cfg, client.sampling_channel)


def write_run_meta(run_dir: Path, *, system: str, run_id: str, sampling: dict,
                   role: str | None = None, role_cfg: dict | None = None,
                   prompt_paths: list[Path] | None = None,
                   extra: dict | None = None) -> Path:
    """落盘 run_dir/_meta.json 运行复现元数据（6.D1 / M20）：角色、服务方、模型标识、
    版本快照标识、代码 Git commit、显式计价币种、采样参数与提示词 SHA-256 指纹。

    `sampling` 是调用方给的采样记录（sampling_record 的结果）：谁下发，谁出记录。
    这里不替调用方推断通道，所以它是必填的。"""
    import hashlib
    from datetime import datetime, timezone

    role_cfg = role_cfg or {}
    prompts_sha: dict[str, str] = {}
    for p in prompt_paths or ():
        pp = Path(p)
        if pp.is_file():
            prompts_sha[pp.name] = hashlib.sha256(pp.read_bytes()).hexdigest()
    meta: dict = {
        "system": system,
        "run_id": run_id,
        "role": role or "",
        "provider": role_cfg.get("provider", ""),
        "cli": role_cfg.get("cli", ""),
        "model": role_cfg.get("model", ""),
        "model_track": role_cfg.get("model_track", ""),
        "snapshot_id": role_cfg.get("snapshot_id", ""),
        **sampling,
        "cost_currency": "CNY",
        "git_commit": _git_head_commit(),
        "prompt_sha256": prompts_sha,
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if extra:
        meta.update(extra)
    out = Path(run_dir) / "_meta.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def load_chapter_text(chapter: int) -> str:
    return inputs.chapter_markdown(chapter).read_text(encoding="utf-8-sig")


def json_object_snippet(text: str) -> dict | None:
    """从围栏/混杂文本提取首个平衡 { ... } 段并解析；无法解析返回 None。

    与 jsonio.extract_json_array 的方括号版同逻辑的对象版（自 b0/b1
    收敛至此，GraphRAG/LightRAG 复用同一实现）；同样不感知字符串内的花括号。
    """
    s = text.strip()
    if s.startswith("```"):                                  # 剥代码围栏
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    start = s.find("{")
    if start < 0:
        return None
    depth = 0
    for i in range(start, len(s)):
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(s[start:i + 1])
                except json.JSONDecodeError:
                    return None
    return None


def parse_object(text: str, system: str, context: str = "") -> dict:
    """解析阶段输出为对象：主路径 json.loads 纯对象，失败退平衡花括号段提取。

    system/context 参数化错误前缀（如 ("Onestep")、("Twostage", "第2块实体")），文案形如
    "Twostage 第2块实体输出无法解析为 JSON 对象：…"。
    """
    s = text.strip()
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    obj = json_object_snippet(s)
    if obj is None:
        raise ValueError(f"{system} {context}输出无法解析为 JSON 对象：{s[:200]!r}")
    return obj


def require_list(data: dict, key: str, system: str, context: str = "") -> list:
    """取 data[key] 并保证为数组（缺省空数组）；否则带上下文抛 ValueError。

    防模型输出形如 {"entities": {...}} 触发难诊断的 AttributeError
    （system/context 同 parse_object 参数化错误前缀）。
    """
    v = data.get(key)
    if v is None:
        return []
    if not isinstance(v, list):
        raise ValueError(f"{system} {context}输出 {key} 非数组（{type(v).__name__}）："
                         f"{str(v)[:80]!r}")
    return v


def write_run_dir(run_dir: Path, entities: list[dict], relations: list[dict],
                  qualifiers: list[dict], evidence: list[dict],
                  cost_rows: list[dict], *,
                  entity_meta: list[dict] | None = None,
                  relation_meta: list[dict] | None = None,
                  mentions: list[dict] | None = None,
                  source_units: list[dict] | None = None,
                  external_provenance: list[dict] | None = None) -> Path:
    """写 runs 布局目录；空可选文件不落盘。

    核心表保持冻结三列/六列契约以兼容全部既有运行器与测试；v12/Schema v3 扩展信息
    （英文/中文双语名、别名集、块/段溯源列表、实体/边描述、无向边标记、提及偏移、源块原文、
    双源标记 origin/prov_ids 与外部可复现快照 external_provenance.jsonl）
    经旁路表 entity_meta.csv / relation_meta.csv / mentions.csv / source_units.jsonl /
    external_provenance.jsonl 落盘。各表的列清单取自 expkit/run_bundle——读方与校验面用的是同一份。
    """
    run_dir.mkdir(parents=True, exist_ok=True)

    def _w(name, header, rows):
        with open(run_dir / name, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=header, restval="", extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)

    def _table(name: str, rows: list[dict], *, dual_source: bool = False) -> None:
        header = list(run_bundle.COLUMNS[name])
        if dual_source:      # 两张 meta 表：行里带了哪一列双源列，表头才多哪一列
            header += [c for c in run_bundle.EXT_COLUMNS if any(c in r for r in rows)]
        _w(name, header, rows)

    _table(run_bundle.ENTITIES_FILE, entities)
    _table(run_bundle.RELATIONS_FILE, relations)
    if qualifiers:
        _table(run_bundle.QUALIFIERS_FILE, qualifiers)
    if evidence:
        _table(run_bundle.EVIDENCE_FILE, evidence)
    if entity_meta:
        _table(run_bundle.ENTITY_META_FILE, entity_meta, dual_source=True)
    if relation_meta:
        _table(run_bundle.RELATION_META_FILE, relation_meta, dual_source=True)
    if mentions:
        _table(run_bundle.MENTIONS_FILE, mentions)
    for name, records in ((run_bundle.SOURCE_UNITS_FILE, source_units),
                          (run_bundle.PROVENANCE_FILE, external_provenance)):
        if records:
            with open(run_dir / name, "w", encoding="utf-8") as fh:
                for rec in records:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    with open(run_dir / run_bundle.COST_FILE, "w", encoding="utf-8") as fh:
        for row in cost_rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return run_dir


def slugify(name: str) -> str:
    s = re.sub(r"[^0-9A-Za-z一-鿿]+", "-", str(name).strip()).strip("-").lower()
    return s or "entity"
