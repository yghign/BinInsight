"""无 pytest 时的测试总入口（venv 未装 pytest，且红 line 禁止 pip install）。

用法:
    dilipa/.venv/Scripts/python.exe tests/run_all.py

导入 tests/ 下所有 test_*.py，逐个跑其中的 test_* 函数，汇总 PASS/FAIL。
有 pytest 的环境也可直接 `pytest tests/`（测试函数本身是 pytest 兼容的）。
"""
from __future__ import annotations

import importlib.util
import sys
import traceback
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent))


def main() -> int:
    total = 0
    failed = 0
    for f in sorted(_HERE.glob("test_*.py")):
        spec = importlib.util.spec_from_file_location(f.stem, f)
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)   # __name__ != "__main__" → 不触发各文件的 __main__ 块
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"[LOAD-FAIL] {f.name}: {e}")
            traceback.print_exc()
            continue
        for name in dir(module):
            if not (name.startswith("test_") and callable(getattr(module, name))):
                continue
            total += 1
            try:
                getattr(module, name)()
                print(f"[PASS] {f.name}::{name}")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"[FAIL] {f.name}::{name}: {e}")
                traceback.print_exc()
    print(f"\n{total - failed}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
