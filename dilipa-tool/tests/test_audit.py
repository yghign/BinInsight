"""dilipa audit 加固体检测试（只读，不写盘）。"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dilipa.audit import audit


def _ensure(name: str, script: str) -> Path:
    fx = ROOT / "samples" / name
    if not fx.exists():
        subprocess.run([sys.executable, str(ROOT / "scripts" / script), str(fx)],
                       cwd=str(ROOT), check=True, capture_output=True, text=True)
    return fx


def test_audit_minimal_fixture_ok():
    fx = _ensure("test-minimal.elf", "make_test_elf.py")
    before = fx.read_bytes()
    rep = audit(fx)
    # 结构完整
    for k in ("pie", "nx", "relro", "canary"):
        assert k in rep["hardening"], f"hardening 缺 {k}"
    assert rep["hardening"]["relro"] in ("none", "partial", "full")
    assert isinstance(rep["fortify"]["enabled"], bool)
    assert isinstance(rep["conclusion"], str) and rep["conclusion"]
    # 只读：文件字节未变
    assert fx.read_bytes() == before, "audit 不应写盘改二进制"


def test_noplt_fixture_bare_detected():
    fx = _ensure("noplt-target.elf", "make_noplt_elf.py")
    rep = audit(fx)
    # fixture 无 .plt、无 *_chk → FORTIFY 未启用，且有裸 strcpy/strcat
    assert rep["fortify"]["enabled"] is False, rep["fortify"]["enabled"]
    funcs = rep["fortify"]["functions"]
    assert "strcpy" in funcs and funcs["strcpy"]["bare"] >= 1, funcs.get("strcpy")
    assert "strcat" in funcs and funcs["strcat"]["bare"] >= 1, funcs.get("strcat")
    assert "FORTIFY 未启用" in rep["conclusion"] or "裸" in rep["conclusion"]


def test_audit_does_not_write_binary():
    fx = _ensure("noplt-target.elf", "make_noplt_elf.py")
    before = fx.read_bytes()
    audit(fx)
    assert fx.read_bytes() == before, "audit 必须只读"


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"[PASS] {fn.__name__}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"[FAIL] {fn.__name__}: {e}")
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
