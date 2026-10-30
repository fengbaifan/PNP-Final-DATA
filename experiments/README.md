# 实验装置（experiments 分支）

依据 spec：`docs/superpowers/specs/2026-10-30-kb-evaluation-design.md`。
本目录为论文实验工件：`expkit/` 共享库，`scoring/` 评分入口，`configs/` 冻结配置，
`gold/<version>/` 金标，`runs/` 系统输出（冻结一次），`scores/<version>/` 评分输出，
`reports/` 论文表图。规则层测试：`pytest tests/test_exp_*.py`。

## 用法

```bash
python -m experiments.expkit.cli_freeze            # 冻结输入 manifest（真实运行前一次）
python -m experiments.scoring.rule_layer --runs runs --gold gold/<v> --out scores/<v>
pytest tests/test_exp_*.py -v                       # 装置测试
```
