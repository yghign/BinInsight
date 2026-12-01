# -*- coding: utf-8 -*-
"""一键获取真实测试样本: 从 Alpine 官方源下载并解包出 PIE 可执行文件与配套 musl libc.

为什么用 Alpine:
  * 官方 CDN 可直接直连, 无需登录/验证码;
  * coreutils 是 musl + PIE + -fno-plt 的真实二进制, 正好覆盖 prove 的难点形态;
  * 同源下载的 musl libc 与二进制版本配套, 不会出现 ABI 不匹配.

用法:
    python scripts/get_samples.py                     # 默认取 coreutils + musl
    python scripts/get_samples.py --package busybox
    python scripts/get_samples.py --out samples/real

产出:
    <out>/coreutils_coreutils           PIE 可执行文件
    <out>/libc.musl-x86_64.so.1         配套 musl libc
    <out>/*.apk                         原始安装包(可删)

注意: 只从官方仓库取 (dl-cdn.alpinelinux.org), 不碰第三方镜像.
"""
from __future__ import annotations

import argparse
import sys
import tarfile
import urllib.request
from pathlib import Path

MIRROR = "https://dl-cdn.alpinelinux.org/alpine/v3.20/main/x86_64"
# 版本号会随镜像更新, 这里给的是 3.20 当前的稳定版本; 404 时脚本会提示改版本
PACKAGES = {
    # 包名: (apk 文件名, apk 内成员名, 落盘名)
    "coreutils": ("coreutils-9.5-r2.apk", "coreutils", "coreutils_coreutils"),
    "busybox": ("busybox-1.36.1-r29.apk", "busybox", "busybox_busybox"),
    # musl 包里 libc.musl-x86_64.so.1 是指向 ld-musl-x86_64.so.1 的符号链接(size 0),
    # 真正的内容在后者; 两者是同一个文件.
    "musl": ("musl-1.2.5-r4.apk", "ld-musl-x86_64.so.1", "libc.musl-x86_64.so.1"),
}


def _download(url: str, dst: Path) -> None:
    if dst.exists() and dst.stat().st_size > 0:
        print(f"[=] 已存在, 跳过下载: {dst.name} ({dst.stat().st_size} B)")
        return
    print(f"[+] 下载 {url}")
    with urllib.request.urlopen(url, timeout=120) as resp, dst.open("wb") as f:
        f.write(resp.read())
    print(f"    完成 {dst.name} ({dst.stat().st_size} B)")


def _extract(apk: Path, member: str, save_as: str, out: Path) -> bool:
    """按 basename 找成员; apk 里同一文件常有多条硬链接记录, 取最大的那条."""
    best = None
    with tarfile.open(apk, "r:gz") as tf:
        for m in tf.getmembers():
            if m.name.rsplit("/", 1)[-1] != member or m.size <= 0:
                continue
            if best is None or m.size > best.size:
                best = m
        if best is None:
            return False
        data = tf.extractfile(best).read()
    (out / save_as).write_bytes(data)
    print(f"    解出 {save_as} ({len(data)} B)")
    return True


def main() -> None:
    ap = argparse.ArgumentParser(description="从 Alpine 官方源获取真实测试样本")
    ap.add_argument("--out", default="samples/real", help="输出目录 (默认 samples/real)")
    ap.add_argument("--package", default="coreutils", choices=sorted(PACKAGES),
                    help="要取哪个包 (默认 coreutils; musl 会一并下载)")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    todo = [args.package]
    if "musl" not in todo:
        todo.append("musl")

    failed = False
    for pkg in todo:
        fname, member, save_as = PACKAGES[pkg]
        apk = out / fname
        try:
            _download(f"{MIRROR}/{fname}", apk)
        except Exception as e:  # noqa: BLE001
            print(f"[!] 下载失败 {fname}: {e}")
            print("    多半是版本号已更新。到下面这个地址找当前版本:")
            print(f"    {MIRROR}/")
            failed = True
            continue
        try:
            if not _extract(apk, member, save_as, out):
                print(f"[!] {fname} 里没有 {member}")
                failed = True
        except Exception as e:  # noqa: BLE001
            print(f"[!] 解包失败 {fname}: {e}")
            failed = True

    print("\n下一步:")
    libc = out / "libc.musl-x86_64.so.1"
    exe = out / PACKAGES[args.package][2]
    if exe.exists():
        print(f"  python -m dilipa analyze {exe}")
        print(f"  python -m dilipa prove {exe} --func strcpy --capacity 64 --input-len 200"
              + (f" --libc {libc}" if libc.exists() else ""))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
