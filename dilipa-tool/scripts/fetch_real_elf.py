"""从 .deb（ar 归档）或 .apk（tar.gz）提取 ELF 可执行文件，用于真实样本测试.

为什么需要它:
    Windows 上没有 ar / dpkg-deb / tar 的 Linux 版, 但验证 dilipa 需要真实的
    Linux ELF。官方发行版的包是最安全的样本来源 (有签名、内容可预期), 而它们
    的容器格式用纯标准库就能拆开, 不必装交叉工具链。

用法:
    python scripts/fetch_real_elf.py coreutils.deb -o samples/real
    python scripts/fetch_real_elf.py coreutils.apk -o samples/real

.deb 结构: !<arch>\\n + ar 成员 (debian-binary / control.tar.* / data.tar.*)
.apk 结构: 两个 gzip 流拼接 (签名 tar + 数据 tar), 需整体解压后流式读

安全提示:
    只从官方发行版仓库下载 (Ubuntu archive / Alpine CDN)。不要在随机网站
    抓 ELF —— 恶意样本库正是靠这个传播的。
"""
from __future__ import annotations

import argparse
import gzip
import io
import lzma
import pathlib
import tarfile

# 默认提取这些名字; Alpine 的 coreutils 是单文件多调用, 所以也要 coreutils
DEFAULT_WANT = {
    "ls", "cp", "mv", "cat", "echo", "sort", "wc", "grep",
    "gnuls", "gnucp", "gnumv", "gnucat", "gnuecho", "gnusort", "gnugrep", "gnuwc",
    "coreutils",
}


def payload_from_deb(raw: bytes) -> bytes:
    """拆 ar 归档, 取出 data.tar.* 并解压."""
    assert raw[:8] == b"!<arch>\n", "不是 ar 归档"
    pos, members = 8, {}
    while pos + 60 <= len(raw):
        hdr = raw[pos:pos + 60]
        name = hdr[0:16].decode("ascii", "replace").strip().rstrip("/")
        try:
            size = int(hdr[48:58].decode("ascii").strip())
        except ValueError:
            break
        members[name] = raw[pos + 60:pos + 60 + size]
        pos += 60 + size + (size & 1)

    key = next((n for n in members if n.startswith("data.tar")), None)
    if key is None:
        raise ValueError("包里没有 data.tar.*")
    blob = members[key]

    if key.endswith(".xz"):
        return lzma.decompress(blob)
    if key.endswith(".zst"):
        import zstandard  # pwntools 会一并装上; 单独用时 pip install zstandard
        return zstandard.ZstdDecompressor().stream_reader(io.BytesIO(blob)).read()
    if key.endswith(".gz"):
        return gzip.decompress(blob)
    return blob


def extract(pkg: pathlib.Path, out: pathlib.Path, want: set[str]) -> list[tuple[str, int]]:
    """提取包内匹配 want 的 ELF, 返回 [(文件名, 字节数)]."""
    out.mkdir(parents=True, exist_ok=True)
    raw = pkg.read_bytes()

    if raw[:8] == b"!<arch>\n":
        data, mode = payload_from_deb(raw), "r:"
    else:
        # .apk 是两个 gzip 流拼接, 常规 tarfile 只能读到第一个 (签名段)
        data, mode = gzip.decompress(raw), "r|"

    prefix = pkg.stem.split("_")[0].replace(".", "_")
    found: list[tuple[str, int]] = []

    with tarfile.open(fileobj=io.BytesIO(data), mode=mode) as tf:
        for m in tf:
            if not m.isfile():
                continue
            base = pathlib.PurePosixPath(m.name).name
            if base not in want:
                continue
            # 流式模式下 extractfile 会触发 seek 失败, 直接按偏移切片
            dst = out / f"{prefix}_{base}"
            dst.write_bytes(data[m.offset_data:m.offset_data + m.size])
            found.append((dst.name, dst.stat().st_size))

    return found


def main() -> None:
    ap = argparse.ArgumentParser(description="从 .deb / .apk 提取 ELF 可执行文件")
    ap.add_argument("packages", nargs="+", type=pathlib.Path, help=".deb 或 .apk 路径")
    ap.add_argument("-o", "--out", type=pathlib.Path, default=pathlib.Path("samples/real"),
                    help="输出目录 (默认 samples/real)")
    args = ap.parse_args()

    total = 0
    for pkg in args.packages:
        if not pkg.exists():
            print(f"[!] 找不到: {pkg}")
            continue
        try:
            got = extract(pkg, args.out, DEFAULT_WANT)
        except Exception as e:  # 格式不符 / 压缩方式不支持
            print(f"[!] {pkg.name} 解析失败: {e}")
            continue
        print(f"[*] {pkg.name}: 提取 {len(got)} 个 -> {args.out}")
        for name, size in sorted(got):
            print(f"      {name:<30} {size:>10,} bytes")
        total += len(got)

    if total == 0:
        print("[i] 没有提取到文件。检查包名是否在内置 WANT 列表里 "
              "(见脚本顶部 DEFAULT_WANT)")


if __name__ == "__main__":
    main()
