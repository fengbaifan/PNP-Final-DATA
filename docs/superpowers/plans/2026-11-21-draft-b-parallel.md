# draft_b 预标注并行化实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal：** 草稿审定链 preannotate 步骤改为行/段级有界并发（线程池）+ 任务级断点恢复 + 成本台账三修正，契约与产物结构不动，把 draft_b 全量约 18–20 小时压到小时级并消除"崩溃全丢"风险。

**架构：** `preannotate.fill_audit`/`extract_windows` 的调用循环包进 `ThreadPoolExecutor`（`--concurrency` 默认 1）；每次 `_chat_until_ok` 完成即追加 progress.jsonl（键=行号/segment_id），重跑同命令跳过已完成键；后处理与 CSV 写出留在主线程按提交序执行（产物结构与串行逐字节同构）。规格唯一权威：`docs/superpowers/specs/2026-11-21-draft-b-parallel-design.md`（执行偏差须回写 spec 并记理由）。

**技术栈：** Python 标准库（`threading`、`concurrent.futures`），pytest，无新第三方依赖。

**执行注意（每个任务开始前重读一遍）：**

- 分支/工作区：experiments 分支当前工作区直接执行（项目惯例，不开 worktree）。
- **工作区存在既有未提交批次**（draft_b claude 通道、B1 护栏等同日改动，其中含本计划要改的 `preannotate.py`、`cli_synth.py`、`tests/test_exp_preannotate.py` 等）——Task 0 未完成前不得进 Task 1。
- 提交纪律：只 `git add` 本任务"Files"清单明确列出的文件，严禁 `git add -A` / `git add .`；提交信息中文、动机优先、无尾注（不加 Co-Authored-By）。
- 文档格式：本计划及新写 markdown 段落不硬换行（折行交给渲染器）；编辑 RUNBOOK-0b 等既有硬换行文件时，沿用该文件原有折行风格。
- 测试命令均在仓库根（Git Bash）执行。

---

### Task 0: 前置确认——工作区既有未提交批次的处置（无代码）

**Files:** 无（纯确认）。

- [ ] **Step 1: 向用户确认处置方式**：工作区有既有未提交改动（`git status` 可见：preannotate.py / cli_synth.py / claude_cli.py（未跟踪）/ 多个测试文件等，属 2026-11-20/21 schema v2 与 draft_b 通道批次）。选项：(a) 先按用户提交规范把既有批次分主题提交（**推荐**——本计划各任务的提交才不会裹挟它们）；(b) 保持未提交，本计划提交时对共享文件按 hunk 精确暂存（复杂易错，不推荐）。未获用户确认不得进入 Task 1。

### Task 1: `_chat_until_ok` 各次尝试 usage 累加（spec §2.4）

**Files:**
- Modify: `experiments/expkit/synth/preannotate.py`（`_chat_until_ok`，现约 78–111 行）
- Test: `tests/test_exp_preannotate.py`

- [ ] **Step 1: 写失败测试**（追加到 `tests/test_exp_preannotate.py`；文件顶部补 `import pytest`——本任务暂未用到，是 Task 3/4 测试的前置，勿当冗余 import 删掉）

```python
def test_chat_until_ok_accumulates_usage_across_attempts():
    """usage 跨尝试累加（spec §2.4）：后端每次调用都计费，只记末次会少报。"""
    good = json.dumps({"values": {"verdict": "accept"}})
    c = FakeClient(["不是JSON", good])          # 第一次解析失败 → 带反馈重试一次
    accepted, problems, usage, _ = pa._chat_until_ok(
        c, "p", lambda o: ([], o), retries=1)
    assert problems is None and accepted == {"values": {"verdict": "accept"}}
    assert usage == {"prompt_tokens": 2, "completion_tokens": 2}
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest tests/test_exp_preannotate.py::test_chat_until_ok_accumulates_usage_across_attempts -q`
Expected: FAIL（usage 只有最后一次的 `{"prompt_tokens": 1, "completion_tokens": 1}`）

- [ ] **Step 3: 实现**——`_chat_until_ok` 全函数替换为（只改 usage 累加与 docstring，控制流不动）：

```python
def _chat_until_ok(client, prompt: str, check, retries: int):
    """统一「带错误反馈重试」的调用：chat → 解析 JSON → check(obj)。

    check(obj) 返回 (problems, accepted)：problems 为空列表表示通过，
    accepted 为接受值；problems 每项一句话（用于反馈给模型）。
    解析失败视作 problem。返回 (accepted, final_problems, usage, 秒)：
    final_problems 为 None 表示通过（未耗尽重试）；非 None 表示重试
    用尽后仍有问题，是否容忍由调用方决定。usage 与秒均为各次尝试累加
    ——后端每次调用都计费，只记末次会少报（spec 2026-11-21 §2.4；客户
    端内层瞬态重试的失败尝试无 usage 可返，维持不记，局限如实知悉）。
    """
    messages: list[dict] = [{"role": "user", "content": prompt}]
    problems: list[str] | None = None
    accepted = None
    usage_sum: dict = {}
    elapsed = 0.0
    for attempt in range(retries + 1):
        t0 = time.monotonic()
        reply, usage = client.chat(messages)
        elapsed += time.monotonic() - t0
        for k, v in usage.items():
            usage_sum[k] = usage_sum.get(k, 0) + v
        try:
            obj = jsonio.extract_json_object(reply)
        except (ValueError, json.JSONDecodeError) as exc:
            problems, accepted = [f"输出无法解析为 JSON 对象（{exc}）"], None
        else:
            problems, accepted = check(obj)
        if not problems:
            return accepted, None, dict(usage_sum), elapsed
        if attempt < retries:
            messages = messages + [
                {"role": "assistant", "content": reply},
                {"role": "user", "content":
                    "以下问题需修正：" + "；".join(problems)
                    + "。只输出要求的 JSON，不要任何其他文字。"},
            ]
    return accepted, problems, dict(usage_sum), elapsed
```

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest tests/test_exp_preannotate.py -q`
Expected: 全部 PASS（既有测试不受影响——无测试断言 usage 旧语义）

- [ ] **Step 5: Commit**

```bash
git add experiments/expkit/synth/preannotate.py tests/test_exp_preannotate.py
git commit -m "_chat_until_ok 各次尝试 usage 累加：后端逐次计费，台账不再只记末次"
```

### Task 2: `_ProgressLog` 任务级断点日志（spec §2.3）

**Files:**
- Modify: `experiments/expkit/synth/preannotate.py`（新增类，放在 `_chat_until_ok` 之后）
- Test: `tests/test_exp_preannotate.py`

- [ ] **Step 1: 写失败测试**

```python
def test_progress_log_roundtrip_and_bad_tail(tmp_path):
    """断点日志：追加落盘、载入跳过、崩溃半行容忍（spec §2.3）。"""
    p = tmp_path / "x.progress.jsonl"
    log = pa._ProgressLog(p)
    log.record("0", {"a": 1}, None, {"prompt_tokens": 1, "completion_tokens": 2}, 1.23)
    with open(p, "a", encoding="utf-8") as fh:
        fh.write('{"key": "1", "accep')          # 模拟崩溃瞬间的半行
    log2 = pa._ProgressLog(p)
    assert set(log2.done) == {"0"}               # 坏尾行被忽略
    assert log2.done["0"]["accepted"] == {"a": 1}
    log2.record("1", None, ["x"], {}, 0.1)
    assert set(pa._ProgressLog(p).done) == {"0", "1"}
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest tests/test_exp_preannotate.py::test_progress_log_roundtrip_and_bad_tail -q`
Expected: FAIL（`pa._ProgressLog` 不存在，AttributeError）

- [ ] **Step 3: 实现**——`experiments/expkit/synth/preannotate.py` 顶部补 `import threading`，`_chat_until_ok` 之后新增：

```python
class _ProgressLog:
    """任务级断点日志（spec 2026-11-21 §2.3）：每完成一个任务追加一行
    {key, accepted, problems, usage, seconds}；重跑同命令时载入已完成键
    跳过。崩溃瞬间的半行（JSON 解析失败）容忍忽略；产物齐后保留不删，
    作为"哪次调用产出哪行"的最细粒度留痕。键一律存字符串。"""

    def __init__(self, path):
        self.path = Path(path)
        self.done: dict[str, dict] = {}
        if self.path.exists():
            # errors="replace"：崩溃截断在多字节字符中间的尾行不得让载入
            # 本身抛 UnicodeDecodeError（替换符使其 JSON 不可解析、落入
            # 下面的 continue；与 json.JSONDecodeError 是兄弟异常类）
            with open(self.path, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(rec, dict) and "key" in rec:
                        self.done[str(rec["key"])] = rec
        self._lock = threading.Lock()

    def record(self, key, accepted, problems, usage, seconds) -> None:
        rec = {"key": str(key), "accepted": accepted, "problems": problems,
               "usage": usage, "seconds": round(seconds, 3)}
        with self._lock:
            # 崩溃残留的半行末尾无换行：先补一个隔断换行，否则新记录与其
            # 粘连成一行、重载时随坏行一并丢失（载入侧只忽略坏行救不回）
            if self.path.exists() and self.path.stat().st_size:
                with open(self.path, "rb") as fh:
                    fh.seek(-1, 2)
                    tail_is_newline = fh.read(1) == b"\n"
                if not tail_is_newline:
                    with open(self.path, "a", encoding="utf-8") as fh:
                        fh.write("\n")
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self.done[str(key)] = rec
```

（执行修正记录：①计划原稿的 record 未处理崩溃半行末尾无换行的情形——后续追加会与坏行粘连、新记录随坏行一并丢失；执行中发现并补隔断换行。②载入器 strict UTF-8 会在"截断于多字节字符中间"的尾行上抛 UnicodeDecodeError、卡死恢复路径本身——质量审查发现后改 errors="replace"。二者均属 spec §2.3"容忍崩溃半行"的完整体现，测试各补对应场景。）

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest tests/test_exp_preannotate.py::test_progress_log_roundtrip_and_bad_tail -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add experiments/expkit/synth/preannotate.py tests/test_exp_preannotate.py
git commit -m "_ProgressLog 任务级断点日志：追加落盘、载入跳过、坏尾行容忍"
```

### Task 3: `_cost` 加锁 + `_run_pool` + `fill_audit` 行级并发与断点（spec §2.1–2.4）

**Files:**
- Modify: `experiments/expkit/synth/preannotate.py`（`_cost`、新增 `_run_pool`、重写 `fill_audit`）
- Test: `tests/test_exp_preannotate.py`

- [ ] **Step 1: 写失败测试**（文件顶部补 `import re`、`import time`；在 FakeClient 之后新增测试用客户端）

```python
class ThreadedFakeClient:
    """按提示词内容选答复的假客户端：并发下答复与行绑定（不依赖出队顺
    序）；sleep 随行/段号反向变化——早提交的行睡得最久、最后完成，乱序
    完成是构造出的刺激而非调度抖动；done_ids 记录完成序（无 id 记 0）。
    cost_row 如实回显 usage。"""

    def __init__(self, reply_for, fail_substrings=()):
        self.reply_for = reply_for
        self.fail_substrings = tuple(fail_substrings)
        self.calls = []
        self.done_ids = []

    def chat(self, messages, temperature=0.0, max_tokens=None):
        prompt = messages[-1]["content"]
        self.calls.append(prompt)
        m = _ROW_ID_RE.search(prompt) or _SEG_ID_RE.search(prompt)
        idx = int(m.group(1)) if m else len(prompt) % 7
        time.sleep(0.002 * max(1, 7 - idx))     # 行号小→睡得久：早行后完成
        self.done_ids.append(int(m.group(1)) if m else 0)
        for sub in self.fail_substrings:
            if sub in prompt:
                raise RuntimeError(f"boom: {sub}")
        return self.reply_for(prompt), {"prompt_tokens": 1, "completion_tokens": 1}

    def cost_row(self, usage, **kw):
        return {"usd": 0.0, "tokens_in": usage.get("prompt_tokens", 0),
                "tokens_out": usage.get("completion_tokens", 0), "calls": 1, **kw}


_ROW_ID_RE = re.compile(r'"relation_id": "r(\d+)"')
_SEG_ID_RE = re.compile(r"segment (\d+)")
_VERDICTS = ("accept", "fix", "reject")        # configs/preannotate.json relations.verdict
_DIRS = ("", "->")                              # relations.corrected_direction 合法值


def _audit_sheet_csv(tmp_path, n=6):
    pkt = tmp_path / "relations.csv"
    rows = "\n".join(f"r{i},units/x{i},ok" for i in range(1, n + 1))
    pkt.write_text(f"relation_id,subject_ku_id,endpoints_ok\n{rows}\n", encoding="utf-8")
    return pkt


def _audit_reply(prompt):
    """行间答复必须全不相同且逐字段合法：audit_note 等自由文本字段合法值
    只有 ""（preannotate.json），填非空会触发重试；用 verdict（周期 3）×
    corrected_direction（周期 2）组合出 6 行互不相同的合法答复。"""
    i = int(_ROW_ID_RE.search(prompt).group(1))
    return json.dumps({"values": {"endpoints_ok": "ok", "predicate_ok": "ok",
        "direction_ok": "ok", "corrected_direction": _DIRS[i % 2],
        "qualifiers_ok": "na", "evidence_ok": "ok",
        "verdict": _VERDICTS[i % 3], "audit_note": ""}})


def test_fill_audit_parallel_equals_serial(tmp_path):
    """并发 ≡ 串行（spec §2.2）：乱序完成下产物行序与内容逐字节一致。"""
    sheet = _audit_sheet_csv(tmp_path)
    c1 = ThreadedFakeClient(_audit_reply)
    pa.fill_audit(sheet, "relations", c1, tmp_path / "ser" / "relations.csv",
                  concurrency=1)
    c2 = ThreadedFakeClient(_audit_reply)
    pa.fill_audit(sheet, "relations", c2, tmp_path / "par" / "relations.csv",
                  concurrency=4)
    assert (tmp_path / "ser" / "relations.csv").read_bytes() \
        == (tmp_path / "par" / "relations.csv").read_bytes()
    assert c2.done_ids != sorted(c2.done_ids)   # 乱序完成是构造出的刺激
    assert len(c1.calls) == len(c2.calls) == 6
    prog = [json.loads(l) for l in
            open(tmp_path / "par" / "relations.progress.jsonl", encoding="utf-8")]
    assert {r["key"] for r in prog} == {str(i) for i in range(6)}


def test_fill_audit_resume_after_crash(tmp_path):
    """断点续跑（spec §2.3）：崩溃 → 重跑同命令只补失败行。键=0 起行号，
    r3 即索引 2。"""
    sheet = _audit_sheet_csv(tmp_path)
    out = tmp_path / "draft" / "relations.csv"
    c1 = ThreadedFakeClient(_audit_reply,
                            fail_substrings=('"relation_id": "r3"',))
    with pytest.raises(RuntimeError):
        pa.fill_audit(sheet, "relations", c1, out, concurrency=3)
    assert not out.exists()                     # 首轮中止：产物未写
    recs = [json.loads(l) for l in
            open(out.parent / "relations.progress.jsonl", encoding="utf-8")]
    assert len(recs) == 5 and "2" not in {r["key"] for r in recs}
    c2 = ThreadedFakeClient(_audit_reply)
    pa.fill_audit(sheet, "relations", c2, out, concurrency=3)      # 续跑
    rows = list(csv.DictReader(open(out, encoding="utf-8-sig")))
    assert [r["verdict"] for r in rows] == [_VERDICTS[i % 3] for i in range(1, 7)]
    assert len(c2.calls) == 1                   # 只补了失败行（r3），零重复调用


def test_cost_jsonl_no_interleave_under_threads(tmp_path):
    """cost 追加加锁（spec §2.4）：并发下逐行可解析、行数正确。"""
    sheet = _audit_sheet_csv(tmp_path, n=8)
    out = tmp_path / "d" / "relations.csv"
    pa.fill_audit(sheet, "relations", ThreadedFakeClient(_audit_reply),
                  out, concurrency=8)
    lines = (out.parent / "cost.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 8
    for line in lines:
        json.loads(line)


def test_chat_until_ok_exhausted_exit_accumulates_usage():
    """重试耗尽出口同样累加 usage（Task 1 质量审查建议补的保险）。"""
    c = FakeClient(["不是JSON", "还是不是"])
    accepted, problems, usage, _ = pa._chat_until_ok(
        c, "p", lambda o: ([], o), retries=1)
    assert accepted is None and problems is not None
    assert usage == {"prompt_tokens": 2, "completion_tokens": 2}
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest tests/test_exp_preannotate.py -q -k "parallel_equals_serial or resume_after_crash or no_interleave"`
Expected: FAIL（`fill_audit()` got an unexpected keyword argument `concurrency`）

- [ ] **Step 3: 实现**——三处改动：

(a) `_cost` 加锁（模块级，`PRONOUNS` 定义之后）：

```python
_COST_LOCK = threading.Lock()   # cost.jsonl 多线程追加防交错（spec §2.4）


def _cost(client, usage, cost_path: Path, stage: str, seconds: float,
          run_id: str = "synth") -> None:
    # 真实 ChatClient.cost_row 契约：(usage, system, run_id, stage, seconds)；
    # 测试 FakeClient 为 (usage, **kw)——关键字调用两侧兼容。
    row = client.cost_row(usage, system="synth", run_id=run_id,
                          stage=stage, seconds=round(seconds, 3))
    row.setdefault("system", "synth")
    with _COST_LOCK:
        with open(cost_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
```

(b) `_ProgressLog` 之后新增池执行器：

```python
def _run_pool(items: list, work, concurrency: int) -> None:
    """有界并发执行 work(item)（spec §2.1）。work 内自行完成 cost 记账与
    progress 落盘；抛错的任务不落盘。待全部任务完成后抛**提交序最早**的
    异常——已完成项均已落盘，重跑只补失败任务（spec §2.3 失败语义）。
    concurrency=1 也走本函数（ThreadPoolExecutor(max_workers=1) 串行），
    语义与并发档完全一致。中断（如 Ctrl+C）取消排队任务尽快退出，在途
    任务跑完落盘由断点续跑兜底。"""
    if not items:
        return
    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        futures = [pool.submit(work, it) for it in items]
        first_exc: Exception | None = None
        try:
            for fut in futures:                 # 提交序收异常；result 结果已缓存
                try:
                    fut.result()
                except Exception as exc:
                    if first_exc is None:
                        first_exc = exc
        except BaseException:
            # Ctrl+C 等中断：取消排队未启任务尽快让位（在途 ≤concurrency
            # 个照常跑完并落盘——断点续跑兜底），不等全队列排空
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        if first_exc is not None:
            raise first_exc
```

顶部补 `from concurrent.futures import ThreadPoolExecutor`。

(c) `fill_audit` 全函数替换为：

```python
def fill_audit(sheet_csv, layer: str, client, out_csv, retries: int = 1,
               concurrency: int = 1) -> Path:
    """审计抽样表逐行填充：枚举校验 + 非法重试一次（仍非法留空计数）。
    行级有界并发 + 断点续跑（spec 2026-11-21 §2.1/§2.3）：断点文件
    <layer>.progress.jsonl 恒开（与并发无关）；结果按提交序回收，产物
    行序与串行一致（§2.2）。续跑前提：sheet 行序未变（键为层内行号；
    审计表 seed 生成入库）。"""
    sheet_csv = Path(sheet_csv)
    out_csv = Path(out_csv)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    enums = _enums()[layer]
    template = (PROMPTS / "audit.md").read_text(encoding="utf-8")
    fields_desc = "\n".join(
        f"- {f}: {' | '.join(v) if v != [''] else '（自由文本）'}"
        for f, v in enums.items())

    def check(obj: dict) -> tuple[list[str], dict]:
        got = obj.get("values") if isinstance(obj.get("values"), dict) else obj
        bad = [f for f, v in got.items()
               if f in enums and str(v) not in enums[f]]
        valid = {f: str(v) for f, v in got.items() if f in enums and f not in bad}
        return ([f"字段 {f} 取值非法" for f in bad], valid)

    with open(sheet_csv, encoding="utf-8-sig", newline="") as fh:
        dr = csv.DictReader(fh)
        sheet_cols = list(dr.fieldnames or [])
        rows = list(dr)
    new_cols = [f for f in enums if f not in sheet_cols]

    progress = _ProgressLog(out_csv.parent / f"{out_csv.stem}.progress.jsonl")
    cost_path = out_csv.parent / "cost.jsonl"

    def work(i: int) -> None:
        prompt = (template.replace("{LAYER}", layer)
                  .replace("{FIELDS}", fields_desc)
                  .replace("{ROW_JSON}", json.dumps(rows[i], ensure_ascii=False)))
        valid, problems, usage, elapsed = _chat_until_ok(
            client, prompt, check, retries)
        _cost(client, usage, cost_path, stage="fill_audit", seconds=elapsed)
        progress.record(str(i), valid, problems, usage, elapsed)

    pending = [i for i in range(len(rows)) if str(i) not in progress.done]
    _run_pool(pending, work, concurrency)

    invalid_total = 0
    out_rows: list[dict] = []
    for i, row in enumerate(rows):
        rec = progress.done[str(i)]
        if rec["problems"]:
            invalid_total += len(rec["problems"])
        out = dict(row)
        out.update(rec["accepted"] or {})       # 缺席/非法字段保持原值（新列即空）
        out_rows.append(out)

    with open(out_csv, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=sheet_cols + new_cols)
        w.writeheader()
        w.writerows(out_rows)
    print(f"fill_audit[{layer}]: {len(out_rows)} 行（并发 {concurrency}，"
          f"断点跳过 {len(rows) - len(pending)} 行），"
          f"重试用尽后仍非法字段 {invalid_total} 个")
    return out_csv
```

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest tests/test_exp_preannotate.py -q`
Expected: 全部 PASS（含既有 `test_fill_audit_validates_enums`——`concurrency` 默认 1 不破坏旧调用）

- [ ] **Step 5: Commit**

```bash
git add experiments/expkit/synth/preannotate.py tests/test_exp_preannotate.py
git commit -m "fill_audit 行级有界并发+断点续跑：产物行序不变，cost 追加加锁"
```

### Task 4: `extract_windows` 段级并发、断点与先记账再抛（spec §2.1–2.5）

**Files:**
- Modify: `experiments/expkit/synth/preannotate.py`（重写 `extract_windows`）
- Test: `tests/test_exp_preannotate.py`

- [ ] **Step 1: 写失败测试**

```python
def _windows_csv(tmp_path, n=6):
    window = tmp_path / "p.csv"
    segs = "\n".join(f's{i},"Guercino segment {i}."' for i in range(1, n + 1))
    window.write_text(f"segment_id,text\n{segs}\n", encoding="utf-8")
    return window


def _extract_reply(prompt):
    i = re.search(r"segment (\d+)", prompt).group(1)
    return json.dumps({"mentions": [
        {"text": f"Guercino{i}", "type": "person", "entity_group": "E1",
         "span": "L1-L1"}],
        "statements": [{"text": f"painted {i}", "subj": "E1", "obj": "prolific",
                        "pred": "unmapped", "pred_free": f"was prolific {i}",
                        "qualifiers": {}, "span": "L1-L1"}]})


def test_extract_windows_parallel_equals_serial(tmp_path):
    """并发 ≡ 串行（spec §2.2）：三产物逐字节一致。"""
    window = _windows_csv(tmp_path)
    for conc, sub in ((1, "ser"), (4, "par")):
        pa.extract_windows(window, ThreadedFakeClient(_extract_reply),
                           tmp_path / sub, concurrency=conc)
    for name in ("mentions.csv", "statements.csv", "_meta.json"):
        assert (tmp_path / "ser" / name).read_bytes() \
            == (tmp_path / "par" / name).read_bytes()


def test_extract_windows_resume_after_crash(tmp_path):
    """断点续跑（spec §2.3）：失败段不落盘，重跑只补该段。"""
    window = _windows_csv(tmp_path)
    out = tmp_path / "out"
    c1 = ThreadedFakeClient(_extract_reply, fail_substrings=("segment 3",))
    with pytest.raises(RuntimeError):
        pa.extract_windows(window, c1, out, concurrency=3)
    recs = [json.loads(l) for l in open(out / "_progress.jsonl", encoding="utf-8")]
    assert {r["key"] for r in recs} == {"s1", "s2", "s4", "s5", "s6"}
    c2 = ThreadedFakeClient(_extract_reply)
    pa.extract_windows(window, c2, out, concurrency=3)
    mrows = list(csv.DictReader(open(out / "mentions.csv", encoding="utf-8-sig")))
    assert [r["mention_text"] for r in mrows] == [f"Guercino{i}" for i in range(1, 7)]
    assert len(c2.calls) == 1


def test_extract_windows_records_cost_before_parse_error(tmp_path):
    """解析重试用尽：先记账再抛（spec §2.4）——末次尝试已计费不得漏记。
    用 ThreadedFakeClient（cost_row 如实回显 usage；既有 FakeClient 的
    cost_row 钉死 tokens=1，断言不了累加值）。"""
    window = tmp_path / "p.csv"
    window.write_text('segment_id,text\ns1,"Guercino painted."\n', encoding="utf-8")
    c = ThreadedFakeClient(lambda p: "不是JSON")   # 两次不可解析 → 重试耗尽
    with pytest.raises(ValueError):
        pa.extract_windows(window, c, tmp_path / "out")
    lines = (tmp_path / "out" / "cost.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["tokens_in"] == 2                # 两次尝试 usage 已累加
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest tests/test_exp_preannotate.py -q -k "extract_windows and (parallel or resume or cost_before)"`
Expected: FAIL（并发两个测试：`extract_windows()` got an unexpected keyword argument `concurrency`；先记账测试：FileNotFoundError——现状先抛后记账，cost.jsonl 根本没创建）

- [ ] **Step 3: 实现**——`extract_windows` 全函数替换为（签名加 `concurrency`；调用段进 work/断点；后处理改从 progress 取 accepted 原始值，其余逐行保持原逻辑）：

```python
def extract_windows(windows_csv, client, out_dir, retries: int = 1,
                    concurrency: int = 1) -> Path:
    """原文窗口逐段穷尽抽取 → 两份钉死列名的 CSV（diff.diff_windows 消费）。
    段级有界并发 + 断点续跑（spec 2026-11-21 §2.1/§2.3，断点 _progress.jsonl
    恒开）；段级 JSON 解析重试用尽**先记账再抛**、池排空后抛出（§2.4/§2.5），
    重跑只补失败段。"""
    windows_csv = Path(windows_csv)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    template = (PROMPTS / "extract.md").read_text(encoding="utf-8")
    types_line = "/".join(ENTITY_TYPE_LABELS)
    preds_line = _predicates_line()
    pred_table = load_predicate_table(CONFIGS / "predicates.json")
    check = make_extract_check(pred_table)
    progress = _ProgressLog(out_dir / "_progress.jsonl")

    with open(windows_csv, encoding="utf-8-sig", newline="") as fh:
        windows = list(csv.DictReader(fh))

    def work(seg: dict) -> None:
        prompt = (template.replace("{TEXT}", seg["text"])
                  .replace("{TYPES}", types_line)
                  .replace("{PREDS}", preds_line))
        obj, problems, usage, elapsed = _chat_until_ok(
            client, prompt, check, retries)
        # 记账先于抛错：末次尝试已计费，漏记即少报（spec §2.4）
        _cost(client, usage, out_dir / "cost.jsonl", stage="extract_windows",
              seconds=elapsed)
        if problems is not None and obj is None:   # 解析失败重试用尽：该段中止
            raise ValueError(f"段 {seg['segment_id']} JSON 解析重试用尽：{problems}")
        progress.record(str(seg["segment_id"]), obj, problems, usage, elapsed)

    pending = [w for w in windows
               if str(w["segment_id"]) not in progress.done]
    _run_pool(pending, work, concurrency)

    bufs: dict[str, list[dict]] = {k: [] for k in EXTRACT_COLUMNS}
    span_out_of_range = 0
    invalid_counts = {"type": 0, "pronoun": 0, "subj": 0, "obj": 0,
                      "pred": 0, "pred_free": 0}
    for row in windows:
        obj = progress.done[str(row["segment_id"])]["accepted"]
        n_lines = len(row["text"].splitlines())
        groups = {str(m.get("entity_group")) for m in obj.get("mentions") or []}
        for m in obj.get("mentions") or []:
            text, span = str(m.get("text", "")), str(m.get("span", ""))
            if text.strip().casefold() in PRONOUNS:      # 重试后仍代词：丢行计数
                invalid_counts["pronoun"] += 1
                continue
            mtype = str(m.get("type", ""))
            if mtype and mtype not in MENTION_TYPE_ALLOWED:
                invalid_counts["type"] += 1
                mtype = ""
            if not _span_ok(span, n_lines):
                span = ""
                span_out_of_range += 1
            bufs["mentions"].append({
                "segment_id": row["segment_id"], "mention_text": text,
                "mention_type": mtype,
                "entity_group": str(m.get("entity_group", "")), "span": span})
        for st in obj.get("statements") or []:
            span = str(st.get("span", ""))
            if not _span_ok(span, n_lines):
                span = ""
                span_out_of_range += 1
            s, o = str(st.get("subj", "")), str(st.get("obj", ""))
            p, pf = str(st.get("pred", "")), str(st.get("pred_free", ""))
            if not (_GROUP_RE.fullmatch(s) and s in groups):
                invalid_counts["subj"] += 1               # 重试后仍非法：置空计数
                s = ""
            if not o.strip() or (_GROUP_RE.fullmatch(o) and o not in groups):
                invalid_counts["obj"] += 1
                o = ""
            if p != "unmapped" and p not in pred_table:
                invalid_counts["pred"] += 1
                p = ""
            if (p == "unmapped") != bool(pf.strip()):
                invalid_counts["pred_free"] += 1
            bufs["statements"].append({
                "segment_id": row["segment_id"], "text": str(st.get("text", "")),
                "subj": s, "obj": o, "pred": p, "pred_free": pf,
                "qualifiers": json.dumps(st.get("qualifiers") or {},
                                         ensure_ascii=False), "span": span})

    for layer, cols in EXTRACT_COLUMNS.items():
        with open(out_dir / f"{layer}.csv", "w",
                  encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            w.writerows(bufs[layer])
    (out_dir / "_meta.json").write_text(json.dumps(
        {"segments": len(windows), "span_out_of_range": span_out_of_range,
         "invalid": invalid_counts},
        ensure_ascii=False), encoding="utf-8")
    print(f"extract_windows: {len(windows)} 段（并发 {concurrency}，"
          f"断点跳过 {len(windows) - len(pending)} 段），"
          f"span 越界 {span_out_of_range} 处，"
          f"重试后仍非法 {sum(invalid_counts.values())} 处 {invalid_counts}")
    return out_dir
```

注意：原函数里 `raise ValueError` 在 `_cost` 之前、且后处理直接消费 `_chat_until_ok` 返回值——新函数把这两点分别改为"先记账再抛"与"从断点记录取 accepted"，这正是本任务的语义变更，别"顺手还原"。

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest tests/test_exp_preannotate.py -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add experiments/expkit/synth/preannotate.py tests/test_exp_preannotate.py
git commit -m "extract_windows 段级并发+断点：解析耗尽先记账再抛，池排空后抛出"
```

### Task 5: CLI `--concurrency` 接线 + 模块文档串更新

**Files:**
- Modify: `experiments/expkit/synth/cli_synth.py`（`cmd_preannotate` 约 61–76 行、`preannotate` 子解析器约 134–142 行、模块 docstring 命令示例）
- Modify: `experiments/expkit/synth/preannotate.py`（模块 docstring 补一段；extract_windows docstring 补续跑前提句——Task 4 质量审查批改）
- Modify: `tests/test_exp_preannotate.py`（Task 4 质量审查批改两处，见 Step 1b）
- Test: `tests/test_exp_cli_synth.py`

- [ ] **Step 1: 写失败测试**（追加到 `tests/test_exp_cli_synth.py`，import 风格随该文件现状）

```python
def test_preannotate_concurrency_plumbing(tmp_path, monkeypatch):
    """--concurrency 传到 fill_audit/extract_windows；缺省 1（spec §2.1）。"""
    import experiments.expkit.synth.preannotate as pa
    from experiments.expkit.runtime import llm
    from experiments.expkit.synth import cli_synth
    seen = {}
    monkeypatch.setattr(llm, "load_models", lambda p: {})
    monkeypatch.setattr(llm, "client_for_role", lambda models, role: object())
    monkeypatch.setattr(pa, "fill_audit",
                        lambda src, layer, client, out, retries, concurrency:
                        seen.setdefault("fill", (retries, concurrency)))
    monkeypatch.setattr(pa, "extract_windows",
                        lambda src, client, out, retries, concurrency:
                        seen.setdefault("extract", (retries, concurrency)))
    base = ["preannotate", "--audit", str(tmp_path), "--windows", str(tmp_path),
            "--chapters", "7", "--roles", "draft_b", "--out", str(tmp_path / "o")]
    cli_synth.main(base + ["--concurrency", "4"])
    assert seen == {"fill": (1, 4), "extract": (1, 4)}
    seen.clear()
    cli_synth.main(base)                        # 缺省
    assert seen == {"fill": (1, 1), "extract": (1, 1)}
```

- [ ] **Step 1b: Task 4 质量审查批改**（tests/test_exp_preannotate.py 两处 + preannotate.py 一处）：

(a) `test_extract_windows_parallel_equals_serial` 增乱序自证断言（与 fill_audit 测试同款）：并发档改用具名客户端 `c_par = ThreadedFakeClient(_extract_reply)`，比对前加 `assert c_par.done_ids != sorted(c_par.done_ids)`；串行档照旧。

(b) `test_extract_windows_resume_after_crash` 末尾补"续跑 ≡ 一次跑通"字节比对：另起 `tmp_path / "fresh"` 目录用新客户端完整跑一遍，断言 out 与 fresh 的 mentions.csv / statements.csv / _meta.json 三产物逐字节一致。

(c) `extract_windows` docstring 末补一句：`续跑前提：segment_id 唯一且窗口文本未变（键=segment_id；windows 由 cli_synth 生成、_meta.json 的 texts_sha256 冻结内容）。`

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest tests/test_exp_cli_synth.py::test_preannotate_concurrency_plumbing -q`
Expected: FAIL（argparse unrecognized arguments: --concurrency，SystemExit）

- [ ] **Step 3: 实现**——`cli_synth.py` 三处：

(a) `cmd_preannotate` 循环体传参（并在函数开头加校验）：

```python
def cmd_preannotate(args) -> None:
    from experiments.expkit.runtime.llm import client_for_role, load_models
    if args.concurrency < 1:
        raise SystemExit("--concurrency 须 ≥ 1")
    models = load_models(args.models)
    for role in [r.strip() for r in args.roles.split(",") if r.strip()]:
        client = client_for_role(models, role)
        role_dir = Path(args.out) / role
        for layer in AUDIT_LAYERS:
            src = Path(args.audit) / f"{layer}.csv"
            preannotate.fill_audit(src, layer, client,
                                   role_dir / f"{layer}.csv",
                                   retries=args.retries,
                                   concurrency=args.concurrency)
        for ch in _chapters(args.chapters):
            src = Path(args.windows) / f"windows-ch{ch}.csv"
            preannotate.extract_windows(src, client, role_dir / f"windows-ch{ch}",
                                        retries=args.retries,
                                        concurrency=args.concurrency)
        print(f"OK {role_dir}/（审计抽样表五层 + 各章穷尽抽取；"
              f"cost.jsonl 在本目录与各章子目录，system=synth）")
```

(b) `preannotate` 子解析器加参数（`--retries` 之后）：

```python
    p.add_argument("--concurrency", type=int, default=1,
                   help="行/段级有界并发（默认 1=串行；断点 progress.jsonl "
                        "恒开，不受此参数影响；全量值由探针定，见 RUNBOOK-0b §2）")
```

(c) 模块 docstring 里第 2 步命令示例补 `--concurrency 8`（示例后加一句"并发默认 1；全量运行传探针值"）。

(d) `preannotate.py` 模块 docstring 末尾补一段（单段连续行，不硬换行）：

```
2026-11-21 并行化（docs/superpowers/specs/2026-11-21-draft-b-parallel-design.md）：fill_audit/extract_windows 行/段级 ThreadPoolExecutor 有界并发（concurrency 参数，默认 1=串行）；每个输出单位旁 progress.jsonl 断点恒开（崩溃后重跑同命令即续，已完成键跳过）；_cost 加锁、usage 跨尝试累加、段解析耗尽先记账再抛。产物行序/列/schema 与串行一致。
```

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest tests/test_exp_cli_synth.py tests/test_exp_preannotate.py -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add experiments/expkit/synth/cli_synth.py experiments/expkit/synth/preannotate.py tests/test_exp_cli_synth.py
git commit -m "cli_synth preannotate 增 --concurrency（默认 1 串行），断点恒开"
```

### Task 6: 并发探针脚本（工作件，不提交）

**Files:**
- Create: `.work/probe_draft_b_concurrency.py`（`.work/` 下工作件，按项目惯例不提交——与 `.work/probe_b1_chunk10000.py` 同待遇）

- [ ] **Step 1: 写脚本**（判读阈值写头注释，沿探针惯例）：

```python
"""draft_b 通道并发探针（spec 2026-11-21 §4）：对审计表小样本在各并发档
实测吞吐/调用数/错误，为 RUNBOOK-0b 全量 --concurrency 定参。

用法（仓库根）：python .work/probe_draft_b_concurrency.py
              [--levels 4,8,16] [--rows 12] [--layer entities]
费用：rows × levels 次真实调用（12×3≈36 次，按审计行历史均价估 ≤¥3）。
判读（定参规则，打印后由用户终选）：
  - 某档出现 LLMError/重试耗尽（progress 未齐）→ 该档不可用，取低档；
  - 吞吐随并发近线性增长且无错 → 可试更高档；
  - 相邻档边际增益 <30% → 取低档（省后端压力，尾部空转收益递减）。
输出：各档墙钟/行吞吐/调用次数/完成行数打印 + out/probe-result.json。
"""
import argparse
import csv
import json
import time
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.expkit.runtime.llm import client_for_role, load_models
from experiments.expkit.synth import preannotate as pa

MODELS = "experiments/configs/models.json"
SHEET = "experiments/data/audit/entities.csv"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--levels", default="4,8,16")
    ap.add_argument("--rows", type=int, default=12)
    ap.add_argument("--layer", default="entities")
    ap.add_argument("--sheet", default=SHEET)
    ap.add_argument("--out", default=".work/probe_draft_b_concurrency")
    args = ap.parse_args()
    out_root = Path(args.out)
    out_root.mkdir(parents=True, exist_ok=True)
    with open(args.sheet, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))[: args.rows]
    sheet = out_root / f"sheet-{args.layer}.csv"
    with open(sheet, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    client = client_for_role(load_models(MODELS), "draft_b")
    results = []
    for lv in [int(x) for x in args.levels.split(",")]:
        d = out_root / f"c{lv}"
        if (d / f"{args.layer}.progress.jsonl").exists():
            print(f"skip c{lv}：已有进度（如需重测删 {d}）")
            continue
        t0 = time.monotonic()
        err = None
        try:
            pa.fill_audit(sheet, args.layer, client, d / f"{args.layer}.csv",
                          concurrency=lv)
        except Exception as exc:
            err = repr(exc)
        dt = time.monotonic() - t0
        done = len(pa._ProgressLog(d / f"{args.layer}.progress.jsonl").done)
        cost_lines = 0
        cost_path = d / "cost.jsonl"
        if cost_path.exists():
            cost_lines = len(cost_path.read_text(encoding="utf-8").splitlines())
        results.append({"concurrency": lv, "seconds": round(dt, 1),
                        "rows_done": done, "calls": cost_lines,
                        "rows_per_sec": round(done / dt, 3) if dt else None,
                        "error": err})
        print(results[-1])
    (out_root / "probe-result.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"结果：{out_root / 'probe-result.json'}；按头部判读规则定 RUNBOOK 值")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: 离线自查**（不调模型）：`python .work/probe_draft_b_concurrency.py --help` 输出用法即通过；真实探针**不在本任务跑**（花钱），留待 RUNBOOK 全量运行前由用户择机执行。

### Task 7: RUNBOOK-0b 与 drafting README 更新

**Files:**
- Modify: `experiments/runners/RUNBOOK-0b.md`
- Modify: `experiments/data/drafting/README.md`

- [ ] **Step 1: RUNBOOK-0b §2 第 2 步命令加 `--concurrency`**——原命令块（保持该文件既有折行风格）：

```
python -m experiments.expkit.synth.cli_synth preannotate \
    --audit experiments/data/audit --windows experiments/data/drafting/windows \
    --chapters 7,15 --out experiments/data/drafting/drafts
```

改为：

```
python -m experiments.expkit.synth.cli_synth preannotate \
    --audit experiments/data/audit --windows experiments/data/drafting/windows \
    --chapters 7,15 --out experiments/data/drafting/drafts --concurrency 8
```

并在其自查注释段（"#    自查：experiments/data/drafting/drafts/…"之前）插入两行注释：

```
#    并发 --concurrency 由探针定（初判 8）：先跑 .work/probe_draft_b_concurrency.py
#    实测吞吐/错误率后回填此值；断点 progress.jsonl 恒开，与并发无关
```

- [ ] **Step 2: RUNBOOK-0b §2 命令块之后补断点续跑说明**——在"审计抽样表输入"段之前插入一段（沿用文件折行风格）：

```
断点续跑（2026-11-21 并行化起）：preannotate 中断后**重跑同一条命令即续**
——各输出单位旁 progress.jsonl 记录已完成行/段，重跑只补未完成项。这不
算重跑、不换 run_id；产物齐了才进入"只冻结一次"的冻结语义。
```

- [ ] **Step 3: drafting/README.md `drafts/` 行补断点产物说明**——在 `drafts/` 表格行的**内容列单元格内**（"（schema v2：mentions + 结构化 statements…计价 ¥/1M in/out=8/28）"之后、该单元格收尾的 `|` 之前）追加以下文本，不要追加到表格行末（那会落进"谁生成"列，破坏表格）：

```
；各输出单位旁 *.progress.jsonl 为逐行/段断点与留痕（2026-11-21 并行化起，恒开）
```

- [ ] **Step 4: Commit**

```bash
git add experiments/runners/RUNBOOK-0b.md experiments/data/drafting/README.md
git commit -m "RUNBOOK-0b/drafting README 记并发参数与断点续跑语义（探针后回填值）"
```

### Task 8: 全量回归与收尾核对

**Files:** 无新增（核对与回归）。

- [ ] **Step 1: exp 全套回归**

Run: `python -m pytest tests/test_exp_*.py -q`
Expected: 全部 PASS（若出现失败，先对照既有基线确认是否预存/是否本计划引入，预存失败如实报告不修）。

- [ ] **Step 2: gate 完备性门槛核对（spec §2.3 保留条款）**

Run: `grep -n "listdir\|glob\|iterdir\|rglob" experiments/expkit/gate/phase0.py`
Expected: 已知两处命中均非产物清单断言——约 32 行 `iterdir`（枚举 data/runs/<系统> 下的轮次目录）、约 84 行 `rglob`（找 answers.csv）。二者均不盘点 drafting/drafts 目录，progress 文件安全。仅当发现**按目录内容清单断言 drafts 产物集合**的检查时，才按 spec §2.3 将 progress 文件同步进 gate 并回写 spec。

- [ ] **Step 3: spec 偏差检查**——对照 spec §2–§4 逐条核对实现；有偏差回写 spec 并记理由（预期无偏差）。

- [ ] **Step 4: 过程提交处置**——按用户提交规范（同工作合并为总结式提交）询问是否把 Task 1–5、7 的过程提交合并为主题提交；用户确认后执行 `git rebase` 或软重置重commit（须在干净工作区操作，树哈希前后不变，改后复跑 Step 1 回归）。

- [ ] **Step 5: 向用户汇报**——回归结果、gate 核对结论、探针脚本就绪待择机执行、RUNBOOK 已带初判值 8 待探针回填。
