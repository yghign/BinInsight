"""T7 · 结构链路 e2e: fixture → guard patch → verify 全 PASS。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _run(args: list[str]) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT)
    return subprocess.run(
        [sys.executable, "-m", "dilipa", *args],
        cwd=str(ROOT), env=env, capture_output=True, text=True,
    )


def _ensure_fixture() -> Path:
    fx = ROOT / "samples" / "guard-target.elf"
    if not fx.exists():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "make_guard_elf.py"), str(fx)],
                       cwd=str(ROOT), check=True, capture_output=True, text=True)
    return fx


def test_fixture_guard_patch_then_verify_pass():
    fx = _ensure_fixture()
    tmp = Path(tempfile.mkdtemp())
    out = tmp / "guard.elf"

    r = _run(["patch", str(fx), "--guard", "--out", str(out)])
    assert r.returncode == 0, f"guard patch 失败: {r.stdout}\n{r.stderr}"

    data = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert data["strategy"] == "guard_inject_bounded_copy"
    assert data["injections"], "没有 injections 字段"
    assert data["injections"][0]["capacity"] == 64, data["injections"]

    v = _run(["verify", str(fx), str(out)])
    assert v.returncode == 0, f"verify 未 PASS: {v.stdout}\n{v.stderr}"
    assert "PASS" in v.stdout
    for check in ("wrapper_injected_in_exec_space", "wrapper_decodes_as_expected", "wrapper_capacity_matches"):
        assert check in v.stdout, f"缺少断言 {check}"


def test_minimal_guard_rejected_nonzero():
    fx = ROOT / "samples" / "test-minimal.elf"
    tmp = Path(tempfile.mkdtemp())
    r = _run(["patch", str(fx), "--guard", "--out", str(tmp / "x.elf")])
    assert r.returncode != 0, "test-minimal --guard 本应拒绝（空隙不足），却返回 0"
    assert "注入失败" in (r.stdout + r.stderr)


def test_missing_json_warns_and_flags():
    """补丁产物丢了同名 json 时，verify 不能对 wrapper 断言空真 PASS：
    必须在 stderr 告警，并在报告里标记 injection_record_missing=true。"""
    fx = _ensure_fixture()
    tmp = Path(tempfile.mkdtemp())
    out = tmp / "g.elf"
    r = _run(["patch", str(fx), "--guard", "--out", str(out)])
    assert r.returncode == 0, f"guard patch 失败: {r.stderr}"

    # 删除 / 重命名同名 json，模拟「用户把 elf 拷到别处 / 删了 json」
    out.with_suffix(".json").rename(tmp / "g.json.moved")

    vreport = tmp / "v.json"
    v = _run(["verify", str(fx), str(out), "-o", str(vreport)])
    combined = v.stdout + v.stderr
    assert "未找到" in combined, f"缺 json 时 stderr/终端未告警: {combined}"
    rep = json.loads(vreport.read_text(encoding="utf-8"))
    assert rep.get("injection_record_missing") is True, (
        f"报告未标记 injection_record_missing=true: {rep.get('injection_record_missing')}"
    )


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
