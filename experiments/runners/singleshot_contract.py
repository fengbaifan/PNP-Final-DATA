"""向后兼容别名入口：真实实现已分层归入 experiments.runners.baselines.singleshot_contract。"""
from __future__ import annotations

import importlib
import sys

_impl = importlib.import_module("experiments.runners.baselines.singleshot_contract")
if __name__ == "__main__":
    _impl.main()
else:
    sys.modules[__name__] = _impl
