# Dilipa — 二进制微补丁工具集

> 把二进制补丁表达为对提升后 C 代码的编辑. CLI 扫描 ELF 中的危险函数调用, 输出 JSON 供 [BinInsight 网页工作台](https://yghign.github.io/BinInsight/tools/dilipa) 可视化展示.

## 功能

| 子命令 | 作用 | 输出 |
|--------|------|------|
| `dilipa analyze <elf>` | 扫描 .text 段中的危险函数调用, 解析 PLT 符号, 估算栈风险 | `dilipa-report.json` |
| `dilipa lift <elf>`    | 反汇编 .text 段 + 伪 C + 修改建议 | `ast-diff.json` |
| `dilipa patch <elf> --replace strcpy:strncpy` | 等长改写 `call rel32`, 重定向到安全函数的 PLT stub | `patched.elf` + `patched.json` |
| `dilipa patch ... --detour` | 目标函数没有 PLT stub 时 (如 `-fno-plt` 编译), 在已加载空隙注入 `jmp [rip+GOT]` 跳板 | 同上, `patched.json` 多 `detours` 字段 |
| `dilipa patch <elf> --guard` | 注入有界拷贝 wrapper, 按栈缓冲区容量**截断** `strcpy` 超长输入 (容量不可确认即**拒绝**, 不降级、不改文件大小) | 同上, `patched.json` 多 `injections` 字段 |
| `dilipa verify <原文件> <补丁文件>` | 差分验证: 指令数/字节差异/危险调用变化 (自动识别 `--detour` 跳板与 `--guard` wrapper, 含 3 项 wrapper 断言) | `verify-report.json` |
| `dilipa space <elf>` | 列出可注入代码的已加载空隙 (code cave) —— `--detour` 的前置检查 | 终端清单, 可选 JSON |
| `dilipa audit <elf>` | 只读加固体检: PIE/NX/RELRO/Canary + 危险函数 FORTIFY 覆盖 (裸 vs `*_chk`), **不写盘** | 终端摘要, 可选 JSON |
| `dilipa prove <elf> [--against 补丁后]` | Unicorn 具体执行: 以受控输入从函数入口跑, 看**函数返回地址栈槽**是否被覆盖 —— 把「有漏洞」从判断变成证据; 支持 PIE (自动加 load bias + 自行重定位) | 终端结论, 可选 JSON |

## 动态验证 `prove`

静态分析说「这里有个 `strcpy`, 容量 64」只是判断; `prove` 把它变成证据 —— 用 Unicorn
把 ELF 按 vaddr 装载, 从函数入口跑一个受控输入, 只看一件事: **函数的返回地址栈槽
有没有被写坏**.

关于「伪造的入口栈槽」: prove 以调用点所在函数为起点, 入口返回地址是我们放的哨兵,
这等价于 SysV ABI 里 `call` 刚执行完的状态(搭测试床), 不是伪造漏洞证据。但它只证明
「一旦执行到这里, 该输入会覆盖返回地址」, **不证明该输入能从真实入口到达此处** ——
可达性需另行论证。栈槽位置也不依赖 RBP: `-O2` 省略帧指针后 RBP 是通用寄存器,
所以判定以我们布置的入口栈槽为准, RBP 仅在落在栈区时作候选。

```bash
# 原版: 200 字节输入 → vulnerable (写入 201B, 超容量 137B, ret 后控制流被劫持)
python -m dilipa prove guard-target.elf --input-len 200

# 补丁后对照 → safe (写入 64B, 不越界) → 结论「漏洞真实存在, 且补丁已阻断」
python -m dilipa prove guard-target.elf --input-len 200 --against guarded.elf
```

判定口径只有三档: `vulnerable` / `safe` / `inconclusive`。跑到危险调用前就停、
指令数超限、或遇到白名单外的导入函数, 一律 `inconclusive` —— **不猜**。

### PIE / 真实二进制

`ET_DYN` 装载时统一加 `load bias`, 并按 `.rela.dyn` / `.rela.plt` 自行重定位
(`RELATIVE` 写 `bias+addend`; 已定义符号写 `bias+st_value`; 未解析导入指向**假导入桩**,
由代码钩子接管), 因此 `-fno-plt` / musl 的 `call qword ptr [rip+got]` 形态也能跑。

执行起点不用手填: 依次尝试 **函数符号 → `.eh_frame` FDE 区间 → call 目标**, 都没有才退回 ELF 入口
(被 strip 的真实二进制靠 FDE 定位, 实测 Alpine coreutils 1377 个 FDE 可正常使用)。

```bash
# 真实 PIE 二进制: 从包含该调用的函数起跑
python -m dilipa prove coreutils --at 0x1fbf4 --capacity 64 --input-len 200 --assume-noop
```

`--assume-noop` 是**显式近似模式**: 未模拟的库函数按「返回 0」放行, 结论里会标
`approximated: true` 和具体函数名; 近似模式下即使没覆盖返回地址也**不会判 safe**
(可能被未模拟的依赖掩盖), 只报 `inconclusive`。

限制: 仅 x86-64; 不跑 ld.so (重定位自己做); 导入函数白名单见
[emulate.py](dilipa/emulate.py) 顶部常量.

### 怎么拿到可测的真实二进制

不需要自己编译, 一条命令从 Alpine 官方源取(含配套 musl libc):

```bash
python scripts/get_samples.py                 # 默认 coreutils + musl
# 产出 samples/real/coreutils_coreutils 与 libc.musl-x86_64.so.1
```

coreutils 是 musl + PIE + `-fno-plt` 的多调用二进制, 正好覆盖最难的那类形态。
版本号变了导致 404 时, 脚本会提示去 `<镜像目录>` 里找当前版本。

### 装载真实 libc（根治库函数覆盖度）

白名单终究有限。加 `--libc` 把**真 musl libc** 一起装进 Unicorn, 让 `strcpy`/`sprintf`/
`mempcpy` 这些跑**真实代码**, 而不是我们的 C 模型:

```bash
# musl 取自 Alpine 官方源 musl-*.apk 里的 lib/libc.musl-x86_64.so.1
python -m dilipa prove guard-target.elf --input-len 200 --libc libc.musl-x86_64.so.1
```

实现见 [loader.py](dilipa/loader.py): 多对象装载、按 `主程序 → libc` 顺序查符号、
`RELATIVE`/`GLOB_DAT`/`JUMP_SLOT` 重定位。选 musl 而非 glibc 是因为 glibc 的 `libc.so`
依赖 `ld.so` 的 `_rtld_global`, 单独装载会崩; musl 的 ldso 就是 libc.so 自身。
**初始化程度**: 默认只建最小全局状态(TLS 里的 pthread 自指针 + `environ` + errno 槽),
足以让 `getenv`/`strncpy`/`snprintf` 这类纯计算函数正常工作。
加 `--init-libc` 会额外尝试调真 `__libc_start_main` 完成 TLS/stdio/init_array 初始化,
跑到 `main` 入口即停。**该路径目前是实验性的**: 实测在 Alpine coreutils 上会在
musl 初始化后的退出/收尾路径上触碰空指针, 此时自动退回最小初始化, 并在报告的
`libc_init` 字段如实标为 `failed:*` —— 不影响 `vulnerable/safe` 的判定, 也不会伪装成功。

不跑 `__libc_start_main` 时, 报告里的 `real_libc` 只表示「已装载并重定位」,
不等于「已完成 libc 初始化」; 两者用 `libc_init` 字段区分。

两个装载细节容易踩坑, 已处理:
- **`.relr.dyn`(SHT_RELR)**: Alpine 和新版 GNU ld 默认开 `--pack-relative-relocs`,
  相对重定位不再进 `.rela.dyn`. 只处理 `SHT_RELA` 会导致**所有全局指针停在裸偏移**上,
  一解引用就跳到 `0x9xxxx`. 见 `loader.apply_relr()`.
- **`SHT_NOBITS`(.bss)**: 必须保持零, 若按 `sh_offset` 从文件拷贝, 会把后续节的字节灌进来.

### 判定只认证据

`vulnerable` 必须满足下列之一, 否则一律 `inconclusive`:
1. 写入区间覆盖了函数返回地址栈槽;
2. 返回地址槽的值被改写(与哨兵不同), 随后取指失败;
3. 取指失败时的 PC 完全由输入字节构成;
4. 栈金丝雀被写坏, 触发 `__stack_chk_fail`。

「取指到未映射地址」本身**不算**漏洞 —— 空调用/坏函数指针也会这样。实测中这一条
把 Alpine coreutils `0x4348c` 的 sprintf 从误判拉回 inconclusive (当时 RIP=0xfaa,
返回地址槽仍是哨兵, 栈上没有输入字节)。

实测 (Alpine 3.20 coreutils, musl + PIE + `-fno-plt`, 55 处裸危险调用):

| 模式 | safe | vulnerable | inconclusive |
|------|------|-----------|--------------|
| 内置语义白名单 | 1 | 0 | 54 |
| 真 musl libc | 6 | 0 | 49 |
| **真 musl + RELR/.bss 修复** | **10** | 0 | 45 |

10 处 safe 都是**零近似**完整执行(`assumed_imports` 为空), 即从函数入口到返回全程跑的是
真实 musl 代码。剩余 45 处的原因: 未执行到调用点 24 / libc 内部 stdio 写 10 /
输入派生的坏指针 4 / syscall 类 3 / 其他 4。主因是未跑 `__libc_start_main`,
stdio 与部分全局状态没有完成初始化。

## 快速开始

### 方式一: pip 安装 (推荐开发用)

```bash
pip install -r requirements.txt
python -m dilipa --help
```

可选: `pip install pwntools` 后, PLT/GOT 解析会优先走 `pwnlib.elf`
(覆盖 `.plt.sec` / ARM stub / 符号版本等形态); 不装则自动回退到内置的
pyelftools 解析, 功能不中断.

### 方式二: PyInstaller 打包 (推荐分发用)

```bash
pip install pyinstaller
pyinstaller --onefile --name dilipa dilipa/__main__.py \
    --collect-all capstone --collect-all elftools
# 产物在 dist/dilipa.exe
```

或 Windows 下直接双击 `build_windows.bat`.

### 方式三: 下载 Release 二进制

访问 [GitHub Releases](https://github.com/yghign/BinInsight/releases) 下载 `dilipa-windows-x64.zip`.

## 典型工作流

```bash
# 1. 编译一个漏洞百出的测试程序 (Kali / Linux)
gcc -fno-pic -no-pie target.c -o target.elf

# 2. Dilipa 扫描 (会自动解析 .rela.plt / PLT stub, 还原函数名)
dilipa analyze target.elf -o report.json

# 3. Dilipa 反汇编 + 修改建议
dilipa lift target.elf -o ast-diff.json

# 4. 写出等长补丁 (只改 call 的 4 字节 rel32)
dilipa patch target.elf --replace strcpy:strncpy --out patched.elf

# 5. 差分验证补丁
dilipa verify target.elf patched.elf -o verify-report.json

# 6. 在浏览器打开 BinInsight Dilipa 工作台,
#    把 JSON 拖进去就能看到真实数据的可视化
```

### 本机无 Linux 编译器时

```bash
python scripts/make_test_elf.py
# 生成 samples/test-minimal.elf (带 .dynsym / .rela.plt 的完整 fixture)
dilipa analyze samples/test-minimal.elf
dilipa patch samples/test-minimal.elf --replace strcpy:strncpy --out samples/patched.elf
dilipa verify samples/test-minimal.elf samples/patched.elf
```

### `--detour` 的可复现验证

`test-minimal.elf` 的三个导入函数都有 PLT stub, 走不到 detour 分支;
`detour-fno-plt.elf` 特意让 `strncpy` **只有 GOT 槽、没有 PLT stub**
(模拟 `-fno-plt` 编译), 用来验证跳板注入:

```bash
python scripts/make_detour_elf.py samples/detour-fno-plt.elf
dilipa space samples/detour-fno-plt.elf          # 先看哪里有 6 字节空隙
dilipa patch samples/detour-fno-plt.elf --replace scanf:strncpy \
       --detour --out samples/detour-patched.elf
dilipa verify samples/detour-fno-plt.elf samples/detour-patched.elf
```

期望结果: 注入 `jmp qword ptr [rip+0x1e2]` 一条 6 字节跳板, 两处 `call scanf`
改写为指向跳板, 文件大小 1008 → 1008 不变, verify 七项全 PASS.

### `--guard` 的可复现验证

> **状态：实验性。** 本功能在合成 fixture 上完整可用，但在真实二进制上受两道硬约束限制，多数场景无法使用：
> - **空间**：wrapper 需 43 字节已加载可执行空隙。实测真实 ELF 的最大 RE 空隙——Ubuntu coreutils 4~48 字节（`ls` 16、`mv` 48）、Alpine coreutils 13 字节。多数文件凑不出 43 字节连续空隙。
> - **容量**：需要静态确认目标栈缓冲区大小。现代发行版用 `-O2` 编译，栈帧形态与启发式假设（`sub rsp,N` + `lea rdi,[rbp-X]`）不符，实测 Alpine coreutils 的 55 处 `strcpy` 全部报 `capacity-unknown`。
>
> 同时也要写清它成立的部分：在满足「有洞 + 有空间 + 容量可确认」的二进制上（如仓库自带 `samples/guard-target.elf`），截断行为经 Unicorn 语义测试证明真实生效，非「换函数名」的假修复。

`--guard` 不换函数名, 而是在已加载 RE 空隙注入一个 **43 字节、零外部调用**的有界拷贝
wrapper, 把 `call strcpy@plt` 改指它。语义 = `strncpy(dst, src, CAP-1); dst[CAP-1]=0`。
容量以 `mov ecx, imm32` 固化为立即数; wrapper 内无任何 `call` → 无栈对齐问题, 只改
rdx/rcx/r8 三个 caller-saved 寄存器 (原 strcpy 也破坏它们), rdi/rsi 只读不改。

```bash
python scripts/make_guard_elf.py samples/guard-target.elf   # lea rax,[rbp-0x40]; mov rdi,rax; call strcpy
dilipa analyze samples/guard-target.elf                     # strcpy capacity=64 risk=high
dilipa space samples/guard-target.elf                       # 128+ 字节可执行空隙
dilipa patch samples/guard-target.elf --guard --out samples/guard-patched.elf
dilipa verify samples/guard-target.elf samples/guard-patched.elf   # 全 PASS(含 3 项 wrapper 断言)
```

容量来源与失败策略 (**绝不降级**):
- 容量静态可确认 (`lea reg,[rbp-X]` 直接或经 `mov rdi,reg` 中转, 且 `X<=frame_size`)
  → 自动注入, 报告 `source=heuristic`;
- 容量不可确认 (dst 非栈 / 追踪断链 / `X>frame_size`) → **拒绝该点**并输出结构化
  `reason` (`dst-not-stack` / `capacity-unknown` / `capacity-inconsistent`), 其余照补;
- 用户可用 `--capacity 0x100f=64` 手动覆盖 (`source=manual`);
- 空隙不足 (如 `test-minimal.elf` 仅 7 字节) → **明确报 `InsufficientSpaceError` 并非 0 退出**,
  不扩大段、不改文件大小。

`--guard` 本期仅支持 `strcpy` (`strcat`/`sprintf` 因可变参数/语义不同不在范围内); 不放心的
调用点仍可用 `--replace`, 但它**只改 call 目标、不补长度检查** (CLI 会明确警告).

测试 (venv 未装 pytest, 用内置 runner):
```bash
dilipa/.venv/Scripts/python.exe tests/run_all.py   # wrapper 编码 + Unicorn 语义 + e2e 链路, 全绿
```

### `dilipa audit` 加固体检（只读）

不同于 `--guard` / `--replace`（都会产出补丁文件），`audit` **只读评估、不写盘**，回答两个问题：

1. **基础加固**：PIE（`ET_DYN`）、NX（`PT_GNU_STACK` 是否可执行）、RELRO（`PT_GNU_RELRO` + `DT_BIND_NOW`/`DF_BIND_NOW` → full，否则 partial）、Stack Canary（符号含 `__stack_chk_fail`）。
2. **FORTIFY 覆盖**：对 10 个可被 FORTIFY 加固的函数（strcpy/strcat/sprintf/vsprintf/snprintf/memcpy/memmove/memset/printf/readlink），统计「裸调用」与「`*_chk` 加固调用」的数量与覆盖率；结论里的「危险拷贝调用」只数 strcpy/strcat/sprintf/vsprintf（与工具 `DANGER_NAMES` 口径一致，不把 587 处 `printf` 也算成危险）。

```bash
dilipa audit path/to/binary            # 终端摘要
dilipa audit path/to/binary -o audit.json
```

典型对比（musl vs glibc）：Alpine coreutils（musl，`-fno-plt`）FORTIFY 未启用、55 处危险拷贝全裸；
glibc 的 `ls` 则 strcpy/sprintf 全部走 `__strcpy_chk`/`__sprintf_chk`、危险拷贝裸调用为 0。
（audit 会就地解码 `.plt.sec` 的 `endbr64; bnd jmp [rip+got]` thunk，否则 glibc 的 `_chk` 调用会漏计。）

## 算法来源

### 运行期依赖 (import 使用, 未复制源码)

| 依赖 | 许可 | 用途 |
|------|------|------|
| pyelftools | 公有领域 / BSD | ELF 结构、段表、重定位、符号表 |
| capstone | BSD-3-Clause | 多架构反汇编 |
| click | BSD-3-Clause | CLI 框架 |
| **pwntools** (可选) | MIT | `pwnlib.elf.ELF` 提供 PLT/GOT/函数符号解析。装上则 `pltmap.py` 优先走它 (覆盖 `.plt.sec` / ARM stub / 符号版本), 未装自动回退到内置 pyelftools 实现 |

### 直接复用的开源代码 (移植, 非 import)

| 来源 | 许可 | 落地位置 |
|------|------|----------|
| **Patcherex** (Shellphish/angr) `backends/detourbackends/_elf.py` | BSD-2-Clause | [dilipa/patch_backend.py](dilipa/patch_backend.py): `find_space()` 已加载空隙探测、`alloc_code()` 空隙分配. 上游的 angr/cle/clang 依赖已剥离, 详见 [NOTICE](NOTICE) 与 [LICENSE.patcherex](LICENSE.patcherex) |

### 参考论文的设计思想 (算法步骤为自研)

| 论文 | 借鉴的是什么 | 自研部分 |
|------|--------------|----------|
| Match&Mend (arXiv:2510.14384) | 最小侵入的补丁目标 | 等长 call rel32 改写 (上游论文实际会插入代码并增大体积, 本项目不采用) |
| PRD (arXiv:2202.12336) | 以符号/接口定位函数级修补点 | `.rela.plt` + PLT stub → 函数名映射 |
| SCRIBE (arXiv:2605.02121) | 写回二进制时保持布局约束的意识 | 四条补丁不变量为自研工程约束, 非该文机制 |
| Stack BO LLM (JCVI 2026, 22:81) | CWE-121 的问题定义与静态预筛信号 | 栈帧/缓冲容量启发式 (该文用 Ghidra 栈区域恢复 + LLM, 不用函数序言) |
| Patch Validation (arXiv:2603.06858) | 补丁应用后必须再验证的原则 | `verify` 的 7 项结构断言 (该文是动态 PoC+ 测试, 方法不同) |

## 支持的危险函数

| 危险 | 安全替代 | CWE |
|------|----------|-----|
| `gets`       | `fgets`       | CWE-242 |
| `strcpy`     | `strncpy`     | CWE-120 |
| `strcat`     | `strncat`     | CWE-120 |
| `sprintf`    | `snprintf`    | CWE-120 |
| `vsprintf`   | `vsnprintf`   | CWE-120 |
| `system`     | `execvp`      | CWE-78  |

## 架构支持

- **完整**: x86-64 (本机测试)
- **可用**: RISC-V 32/64 (含 C 压缩扩展, 已在 ESP32-P4 ROM 上实测 2448 个调用点)
- **需验证**: i386, ARM64, ARM, MIPS (Capstone 支持, 未真机测试)
- 不支持的架构 (如 Xtensa) 会明确报错, 不再输出错误的 x86 反汇编

调用识别按架构区分: x86 `call` / ARM `bl,blx` / ARM64 `bl` / MIPS `jal` /
RISC-V `jal,c.jal`. 间接调用 (`call [rax]`, `blr x8`, `jalr`) 没有静态目标, 不计入调用点.

## 限制

- Dilipa **不集成 Ghidra** — 这是有意简化, 让工具保持轻量
- 只支持 ELF 格式 (Linux / Unix 二进制), Windows PE 暂不支持
- `patch` 只能改写 **直接 call** 的 `rel32` 操作数。默认要求替代函数已被目标程序导入;
  加 `--detour` 后放宽为「GOT 里有槽位即可」——在已加载 RE 空隙注入 6 字节
  `jmp qword ptr [rip+disp32]` 跳板, 把 call 指过去, 文件总大小仍不变
- `--detour` 的跳板是 x86-64 形态; 其他架构的跳板尚未实现 (会明确报错, 不会写坏文件)
  (否则没有可指向的 PLT stub). 这种约束换来的是绝对安全的等长补丁:
  文件大小、段布局、指令边界都不变
- 不支持间接调用 `call [rax]`; 需要新增代码的替换 (例如 `strcpy → 自写检查函数`)
  要走 detour: 先用 `patch_backend.PatchBackend.inject()` 把跳板机器码写进已加载空隙,
  再把返回地址通过 `apply_call_rewrites(..., extra_targets=[地址])` 登记后重定向.
  该路径目前是 API 级能力, CLI 只暴露只读的 `space` 探测;
  未移植段扩展, 空隙不够时会显式报 `InsufficientSpaceError`, 不会靠扩大文件来腾空间
- 栈容量是线性扫描启发式估算, 不是精确的数据流分析
- **定位边界**: Dilipa 只做**调用重定向与跳板注入**, 不做控制流分析、不做漏洞挖掘、不处理加壳/反混淆/自修改代码; `audit` 只读评估加固覆盖, 不改二进制

## 目录结构

```
dilipa-tool/
├── dilipa/               # Python 包
│   ├── cli.py            # click 子命令入口 (analyze/lift/patch/verify/space)
│   ├── elf_parser.py     # pyelftools 解析
│   ├── pltmap.py         # .rela.plt + PLT stub → 函数名映射
│   ├── disassembler.py   # capstone 反汇编 + call 扫描 + 栈帧启发式
│   ├── patcher.py        # 等长 call rel32 改写 + 不变量校验
│   ├── patch_backend.py  # 已加载空隙探测/分配/注入 (移植自 Patcherex)
│   ├── danger_funcs.py   # 危险函数名单
│   └── __main__.py
├── scripts/              # 辅助脚本 (含测试 ELF 生成器)
├── samples/              # 示例 C 源码 + fixture
├── build_windows.bat     # Windows 一键打包
├── requirements.txt
├── setup.py
├── NOTICE                # 第三方代码来源与许可说明
├── LICENSE.patcherex     # Patcherex 上游许可原文
└── README.md
```

## 许可证

MIT (主体). `dilipa/patch_backend.py` 含移植自 Patcherex 的代码, 为 BSD-2-Clause,
来源与许可全文见 [NOTICE](NOTICE) 与 [LICENSE.patcherex](LICENSE.patcherex).
