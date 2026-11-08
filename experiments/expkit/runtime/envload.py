"""把 gitignored 的本地 .env 物化为进程环境变量的装载器。

只做装载：按序读 experiments/configs/.env（其次仓库根 .env），KEY=VALUE 行经
os.environ.setdefault 进入进程环境；密钥仍然只在环境变量中流转——本模块不缓存、
不回读值、不写盘，load_local_env 的返回值只含变量名（绝不含值）。
"""
from __future__ import annotations

import os
from pathlib import Path

from experiments.expkit.freeze import inputs
def default_env_paths() -> tuple[Path, ...]:
    """候选 .env 路径，按装载顺序：experiments/configs/.env 优先，其次仓库根 .env。"""
    return (inputs.REPO_ROOT / "experiments" / "configs" / ".env",
            inputs.REPO_ROOT / ".env")


def load_local_env(paths=None) -> list[str]:
    """按序装载给定 .env 路径（缺省 default_env_paths()），返回实际新装载的
    变量名列表（只含名字，绝不含值）。

    - 每行 KEY=VALUE；空行与 # 注释行跳过；容忍 export 前缀；首个 = 前后
      strip；值剥去成对的单/双引号；无 = 的行静默跳过；
    - 已在 os.environ 的键不覆盖（setdefault 语义：真实环境优先）；
    - 文件不存在不是错误（跳过）；不缓存，每次调用重读当前文件状态；
    - 编码 utf-8-sig（Windows 编辑器常带 BOM）。
    """
    if paths is None:
        paths = default_env_paths()
    loaded: list[str] = []
    for p in paths:
        path = Path(p)
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if s.startswith("export "):
                s = s[len("export "):].lstrip()
            key, sep, value = s.partition("=")
            key = key.strip()
            if not sep or not key:
                continue                       # 无 = / 空键：静默跳过
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]            # 剥成对引号
            if key in os.environ:
                continue                       # setdefault：真实环境优先
            os.environ[key] = value
            loaded.append(key)
    return loaded
