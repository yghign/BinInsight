"""危险函数名单 + 安全替代方案 + prove_supported 标记.

来源: CWE-120 (Buffer Copy without Checking Size of Input)
     CWE-121 (Stack-based Buffer Overflow)
     CWE-134 (Use of Externally-Controlled Format String)
     CWE-78  (OS Command Injection)
     CWE-22  (Improper Limitation of a Pathname to a Restricted Directory)
     CWE-367 (Time-of-check Time-of-use Race Condition)
     CWE-190 (Integer Overflow or Wraparound)

prove_supported=True 表示 Unicorn 能动态验证它 (缓冲区溢出 → 返回地址覆盖);
prove_supported=False 表示仅静态扫描有意义 (格式化串 / 命令注入 / 文件路径 / 竞态).
"""

# 字段: (危险函数, 安全替代, CWE, prove_supported)
DANGER_FUNCS = [
    # ── 1. 无界拷贝 (CWE-120/121) ── prove_supported=True
    ("gets",        "fgets + 检查 [len-1]",       "CWE-120", True),
    ("strcpy",      "strncpy + 手动补 '\\0'",    "CWE-120", True),
    ("strcat",      "strncat + 检查剩余容量",    "CWE-120", True),
    ("sprintf",     "snprintf",                  "CWE-120", True),
    ("vsprintf",    "vsnprintf",                 "CWE-120", True),
    ("stpcpy",      "strncpy + 手动补 '\\0'",    "CWE-120", True),   # strcpy 变体, 返回终止位置
    ("mempcpy",     "memcpy + 手动补 '\\0'",     "CWE-120", True),   # memcpy 变体, 返回目标末尾

    # ── 2. 大小可控但易误用 (CWE-120) ── prove_supported=True
    ("memcpy",      "确保 size < 目标缓冲区容量", "CWE-120", True),
    ("memmove",     "确保 size < 目标缓冲区容量", "CWE-120", True),

    # ── 3. 格式化字符串 (CWE-134) ── prove_supported=False (系统调用边界)
    ("printf",      "检查 format 是否可控",       "CWE-134", False),
    ("fprintf",      "检查 format 是否可控",      "CWE-134", False),
    ("snprintf",    "检查 format 是否可控",       "CWE-134", False),   # 虽然有 n, format 仍可控
    ("vsnprintf",   "检查 format 是否可控",       "CWE-134", False),
    ("vprintf",     "检查 format 是否可控",       "CWE-134", False),
    ("vfprintf",    "检查 format 是否可控",       "CWE-134", False),

    # ── 4. 命令注入 (CWE-78) ── prove_supported=False
    ("system",      "execvp/execve (无 shell)",   "CWE-78",  False),
    ("popen",       "pipe + execvp",              "CWE-78",  False),

    # ── 5. 不安全的读取 (CWE-242) ── prove_supported=True
    ("scanf",       "scanf 加字段宽度",           "CWE-242", True),    # scanf("%127[^\n]", buf)

    # ── 6. 文件路径 / 竞态 (CWE-22/367) ── prove_supported=False
    ("readlink",    "readlink + 检查返回路径",     "CWE-22",  False),
    ("access",      "避免 TOCTOU, 直接 openat",    "CWE-367", False),

    # ── 7. 整数溢出 (CWE-190) ── prove_supported=False
    ("atoi",        "strtol + 检查 errno",        "CWE-190", False),
    ("atol",        "strtol + 检查 errno",        "CWE-190", False),
    ("atoll",       "strtoll + 检查 errno",       "CWE-190", False),
]

# 反查表
DANGER_NAMES = {name for name, _, _, _ in DANGER_FUNCS}

PROVE_SUPPORTED = {name for name, _, _, prov in DANGER_FUNCS if prov}

def safe_replace(name: str) -> str | None:
    """返回危险函数的安全替代, 没记录则返回 None."""
    for danger, safe, _, _ in DANGER_FUNCS:
        if name == danger:
            return safe
    return None

def cwe_of(name: str) -> str | None:
    for danger, _, cwe, _ in DANGER_FUNCS:
        if name == danger:
            return cwe
    return None

def is_prove_supported(name: str) -> bool:
    """该危险函数能否被 Unicorn 动态验证 (缓冲区溢出 → 返回地址覆盖)."""
    return name in PROVE_SUPPORTED

# ── 额外信息: 各函数所属类别 ──
CATEGORY_MAP: dict[str, str] = {}
def _build_category_map() -> None:
    cats = {
        "无界拷贝 (CWE-120/121)": [
            "gets", "strcpy", "strcat", "sprintf", "vsprintf", "stpcpy", "mempcpy",
        ],
        "大小可控但易误用": [
            "memcpy", "memmove",
        ],
        "格式化字符串 (CWE-134)": [
            "printf", "fprintf", "snprintf", "vsnprintf", "vprintf", "vfprintf",
        ],
        "命令注入 (CWE-78)": [
            "system", "popen",
        ],
        "不安全读取 (CWE-242)": [
            "scanf",
        ],
        "文件路径 / 竞态": [
            "readlink", "access",
        ],
        "整数溢出 (CWE-190)": [
            "atoi", "atol", "atoll",
        ],
    }
    for cat, names in cats.items():
        for n in names:
            CATEGORY_MAP[n] = cat

_build_category_map()

def category_of(name: str) -> str:
    return CATEGORY_MAP.get(name, "其他")
