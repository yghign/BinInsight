# dilipa 演进与现状（v0.4.0）

> **交接文档**。写给后续接手这个项目的人或 AI。读完应该知道：项目从哪来、现在能干什么、为什么这样设计、哪些坑不要重踩。
>
> 最后更新：2026-11-30　对应提交：`a4140bf`（+ 本轮收尾改动）

---

## 1. 一句话概括

dilipa 是一个 ELF 二进制分析/补丁 CLI。原定位是「教学演示工具」，实测后转向：**核心价值变成"能正确看清二进制"**，同时保留一个受限但真实的补丁能力（`--guard`，实验性）。

这个转向不是设计失误，是实测逼出来的——下面第 6 节有全部数据。

---

## 2. 起点

接手时是 v0.1.0，5 个子命令（`analyze` / `lift` / `patch` / `verify` / `space`），定位「教学演示」。当时的已知问题：

- `disassembler._parse_call_target()` 只认 `@plt` 后缀，而 capstone 只输出地址 → `calls` / `dangerous` 永远为空
- 样本生成器产出的 ELF 没有有效 `.text` 段
- 代码注释里有多处论文归因夸大（把「参考了某文的问题定义」写成「用了该文的算法」）

---

## 3. 演进时间线

### 阶段 0 — 算法核查与引用修正
**动机**：确认项目里的「算法」是真实引用还是编造。
**结论**：四个引用（PRD `arXiv:2202.12336`、Match & Mend `arXiv:2510.14384`、SCRIBE `arXiv:2605.02121`、BASICS *Computers & Security* vol.172 105165）**全部真实存在**。但有三处转述把「启发」写成了「来源」，与 README 自相矛盾，已改为如实表述。
**提交**：`489e13b`

### 阶段 1 — 补丁链路补全（0.2.0）
**动机**：`patch_backend.inject()` 从未被调用，`space` 只能报告空隙、没人往里放东西。
**做了什么**：
- 补上 `--detour`：目标函数无 PLT stub 但有 GOT 槽时，注入 6 字节 `jmp qword ptr [rip+got]`
- `verify` 配套：从 `patched.json` 读注入块登记进 pltmap，否则差分验证误判
- `pltmap` 解析改用 `pwnlib.elf.ELF`（保留 pyelftools 回退）
**提交**：`9f19412`、`1167fdc`

### 阶段 2 — 从「换函数」到「插入逻辑」（0.3.0）
**动机**：`strcpy`→`strncpy` 只是换了函数名，第三个参数（长度）根本不存在，运行时取自栈上残留值——**假修复**。
**方案**：注入 43 字节的纯手写有界拷贝 wrapper，容量以 `mov ecx,imm32` 在注入时固化。
**关键设计**（三处修正原设想）：
1. wrapper 必须 ≤64 字节（实测空隙只有 7~71 字节，100+ 字节版本不可用）
2. wrapper 内零 `call` → 栈 16 字节对齐问题**不存在**（不是「怎么处理」，是「不需要处理」）
3. 容量启发式需增强：gcc `-O0` 真实输出是 `lea rax,[rbp-X]; mov rdi,rax`，原实现只认 `lea rdi,[rbp-X]`
**验证**：Unicorn 四组语义测试（短输入 / 边界 `len==cap-1` / 超长截断且哨兵未被写 / 栈平衡）
**提交**：`f331760`（设计）、`8b5cac0`（实现）

### 阶段 3 — 真实二进制检验（转折点）
**动机**：验证 `--guard` 在真实二进制上到底能不能用。
**方法**：从 Ubuntu/Alpine 官方源下载 `.deb` / `.apk`，自己解包取真实 ELF（见第 10 节）。
**结论（残酷但清晰）**：两道门都堵着，详见第 6 节。**`--guard` 降级为实验性功能。**

### 阶段 4 — 解析能力修复（0.3.x）
真实样本暴露出两个基础 bug，都会让工具「看不见」而不是「没有东西可看」：

- **`-fno-plt` 无 PLT**：Alpine 的 coreutils 是 `-fno-plt` 编译，`.plt` 仅 32 字节、`.rela.plt` 仅 1 项，6909 次库函数调用全是 `call qword ptr [rip+disp]` 直读 GOT。而 `_is_call` 明确排除了带 `[...]` 的形式 → 全被跳过。修复后 `call 总数` 15 → 6909。
- **CET 下 stub 地址差 4 字节**：`.plt.sec` 每项是 `endbr64`(4 字节) + `jmp`(6 字节)，CET 要求跳转先落在 `endbr64`，所以 call 目标是条目起点；而 pwntools 的 `elf.plt` 记录的是 `jmp` 位置。**恒差 4 字节，查表全部落空**。修复后 `gnuls` 的 `call 总数` 17 → 726、`gnumv` 86 → 1147。

**提交**：`759e601`、`5dae5f9`

### 阶段 5 — 能力转向 `audit`（0.4.0）
**动机**：`--guard` 撞物理墙后，同一批数据指向更有价值的事——**同样的 coreutils，Ubuntu 版本编译期就把危险调用换成了 `__strcpy_chk`，Alpine 版本带着 55 处裸调用上生产**。这个差异本身就是可交付的安全结论，且不需要空隙/重定位/容量确认。
**实现**：`dilipa audit <elf>`，只读不写盘，输出基础加固（PIE/NX/RELRO/Canary）+ FORTIFY 覆盖率。
**提交**：`a4140bf`

---

## 4. 当前能力

| 子命令 | 作用 | 写盘 |
|---|---|---|
| `analyze <elf>` | 反汇编 `.text`、解析 PLT/GOT、标危险调用与栈风险 | 仅 JSON |
| `lift <elf>` | 反汇编 + 伪 C + 修改建议 | 仅 JSON |
| `audit <elf>` | 加固体检：PIE/NX/RELRO/Canary + FORTIFY 覆盖率 | 仅 JSON |
| `space <elf>` | 枚举已加载空隙（`--guard` 的前置检查） | 仅 JSON |
| `patch <elf> -r a:b` | 等长改写 `call rel32`，换调用目标 | **二进制** |
| `patch <elf> --detour` | 目标无 PLT stub 时注入 6 字节 GOT 跳板 | **二进制** |
| `patch <elf> --guard` | 注入 43 字节有界拷贝 wrapper（**实验性**） | **二进制** |
| `verify <orig> <patched>` | 差分校验：结构断言 + 注入块断言 | 仅 JSON |

**支持的二进制形态**（均已实测）：

| 形态 | 调用方式 | 状态 |
|---|---|---|
| glibc 老式 PLT | `call rel32` → `.plt` stub | ✅ |
| glibc + CET | `call rel32` → `.plt.sec`（`endbr64` 前缀） | ✅ |
| **musl / `-fno-plt`** | `call qword ptr [rip+got]` | ✅ |
| 静态链接 | `call` 直接指向函数符号 | ✅ |
| 寄存器间接 `call rax` / `call [rax]` | 无静态目标 | ⛔ 明确跳过 |

---

## 5. 架构与代码结构

```
dilipa-tool/
├── dilipa/
│   ├── cli.py           694 行  Click 子命令编排
│   ├── gui.py           388 行  Tkinter 界面
│   ├── disassembler.py  ~340   capstone 反汇编 + 多架构 call 识别 + 栈帧启发式
│   ├── patch_backend.py 263   空隙探测与分配（移植自 Patcherex，BSD-2）
│   ├── pltmap.py        ~300   PLT/GOT/符号解析（pwntools 主路径 + pyelftools 回退）
│   ├── patcher.py       157   等长 call rel32 改写 + 四条不变量
│   ├── wrapper.py       ~250  43 字节有界拷贝 wrapper 生成 + capstone 自检
│   ├── stackframe.py    ~200  栈缓冲区容量分析（寄存器追踪）
│   ├── guard.py         ~150  --guard 编排
│   ├── audit.py         ~300  加固体检
│   ├── elf_parser.py    108   ELF 头/段解析
│   └── danger_funcs.py   34   危险函数表（10 个）
├── scripts/                    各形态 fixture 生成器（纯标准库，不依赖编译工具链）
├── tests/                      run_all.py 为总入口（无需 pytest）
└── samples/                    生成的 .elf（已被 .gitignore 忽略）
```

### 四条补丁不变量（自研，非论文机制）
1. 文件大小不变
2. 段/节偏移不变
3. `rel32` 落在 ±2GB
4. 指令总长恒定 5 字节

任何改动都不得破坏这四条。`verify` 的全部结构断言都建立在此之上。

---

## 6. 实测数据集

### 6.1 真实 ELF 的可利用空隙（决定 `--guard` 能否使用）

| 样本 | 来源 | 最大 RE 空隙 |
|---|---|---|
| `test-minimal.elf` | 自造 fixture | 7 字节 |
| `detour-fno-plt.elf` | 自造 fixture | 71 字节 |
| `guard-target.elf` | 自造 fixture | 134 字节 |
| Ubuntu `ls` (glibc) | coreutils 9.10 | 16 字节 |
| Ubuntu `mv` (glibc) | coreutils 9.10 | **48 字节** |
| Alpine `coreutils` (musl) | coreutils 9.5 | **13 字节** |

wrapper 需 **43 字节**。真实二进制大多凑不出。

### 6.2 危险调用与加固状态

| 样本 | `call` 总数 | 裸危险调用 | `_chk` 加固调用 | FORTIFY |
|---|---|---|---|---|
| Ubuntu `ls` | **726**（修 CET 前仅 17） | **0** | 104 | 已启用 |
| Ubuntu `mv` | **1147**（修前 86） | **0** | 130 | 已启用 |
| Alpine `coreutils` | **6909**（修 `-fno-plt` 前仅 15） | **55**（strcpy 28 / strcat 2 / sprintf 25） | 0 | **未启用** |

### 6.3 结论：`--guard` 为什么用不上

| 发行版 | 有洞？ | 有空间？ | 容量可确认？ | `--guard` |
|---|---|---|---|---|
| glibc (Ubuntu) | ❌ 全被 FORTIFY 加固 | ⚠️ `mv` 有 48 字节 | ❌ `-O2` 栈帧匹配不到 | 无目标 |
| musl (Alpine) | ✅ 55 处裸调用 | ❌ 最大 13 字节 | ❌ 全部 `capacity-unknown` | 空间不足 |

**有空间的地方没洞，有洞的地方没空间。** 这是「等长补丁」的物理约束，不是实现缺陷。43 字节塞不进 13 字节的缝，而 13 字节连一条循环都不够（`movzx`+`test`+`je`+`mov`+`inc`+`cmp`+`jb` 最少 15 字节）。

---

## 7. 已知限制（务必在文档/演示中如实说明）

1. **`--guard` 是实验性功能**：仅在「有洞 + 有空间 + 容量可确认」三者同时满足时可用（如自带 `guard-target.elf`）。真实二进制上多数场景会被明确拒绝——**拒绝是设计行为，不是 bug**。
2. **不做控制流分析**：`disassemble()` 是从 `.text` 起始的**线性扫描**，不建 CFG、不跟分支、不跨函数。栈帧启发式是线性近似，内联或连续多函数会串。
3. **不做漏洞挖掘**：危险函数靠名字表匹配（10 个），不是 fuzzing、不是符号执行、不是污点分析。
4. **不处理加壳 / 反混淆 / 自修改代码**：这些需要动态执行（ptrace/Frida/Unicorn 全栈）或完整 CFG，本项目都没有。
5. **补丁逻辑仅 x86-64**：反汇编支持 ARM/ARM64/MIPS/RISC-V，但 `patch` 改的是 `E8 rel32`、跳板是 `ff 25`，都是 x86-64 形态。
6. **依赖符号表**：stripped 且无 `.dynsym` 的二进制基本无法解析调用目标。
7. **`audit` 只读**：只评估加固覆盖，不改二进制。

---

## 8. 下一步可做（按性价比排序）

1. **文档与演示材料**：把第 6 节的对比数据做成可视化（glibc vs musl 加固差异、CET 那 4 字节），这是本项目最有说服力的部分。
2. **补 ARM/MIPS 的 wrapper 编码**：固件场景确实还有大量裸 `strcpy`，但需要先解决架构适配。
3. **扩段方案（谨慎）**：能让 `--guard` 在多数真实二进制可用，但会破坏「文件大小不变」这条核心不变量，`verify` 一半断言要重写。**不建议在课程周期内动**。
4. **多块空隙拼接**：把 43 字节拆成 4~5 段用跳转串起来。技术可行，但调试复杂度高、收益小。

---

## 9. 给接手者的注意事项

### 红线
- 改 `patcher.py` / `patch_backend.py` 前先读四条不变量，破坏它们等于破坏 `verify`
- `danger_funcs.py` 同时被补丁逻辑和 `audit` 使用，改映射会影响 `--replace` / `--guard` 行为
- `audit` 必须保持只读，不能写盘

### 验证方式
```bash
cd dilipa-tool
./dilipa/.venv/Scripts/python.exe tests/run_all.py    # 16 个用例，无需 pytest
```

### 新增 fixture 的原则
所有 fixture 由 `scripts/make_*.py` **手写 ELF 字节**生成，不依赖 gcc/as/binutils（Windows 上没有）。新增形态时照抄 `make_cet_elf.py` / `make_noplt_elf.py` 的结构。

### 依赖
`pyelftools` / `capstone` / `click` 必需；`pwntools` 可选（装了优先用它解析 PLT，不装自动回退）；`unicorn` 用于 wrapper 语义测试。

---

## 10. 复现真实样本（无需 Linux）

```bash
cd dilipa-tool

# 1. 下 Ubuntu coreutils（glibc + CET，官方源，安全）
curl -o cu.deb http://archive.ubuntu.com/ubuntu/pool/main/c/coreutils/gnu-coreutils_9.10-1ubuntu2_amd64.deb
# 2. 下 Alpine coreutils（musl + -fno-plt）
curl -o alpine.apk https://dl-cdn.alpinelinux.org/alpine/v3.20/main/x86_64/coreutils-9.5-r2.apk
# 3. 一次解包（.deb = ar 归档 + data.tar.zst；.apk = 两个 gzip 流拼接）
python scripts/fetch_real_elf.py cu.deb alpine.apk -o samples/real

# 分析（文件名前缀跟随包名）
python -m dilipa analyze samples/real/cu_gnuls           # glibc + CET
python -m dilipa analyze samples/real/alpine_coreutils   # musl + -fno-plt
python -m dilipa audit   samples/real/alpine_coreutils   # 55 处裸调用
python -m dilipa space   samples/real/cu_gnumv           # 空隙分布（48 字节）
```

`scripts/fetch_real_elf.py` 用纯标准库拆包（ar / gzip / xz / zstd），不依赖交叉编译工具链，Windows 上可直接跑。

> 样本来源只选**官方发行版仓库**（Ubuntu archive / Alpine CDN）。网上下载来路不明的 ELF 有恶意样本风险。

---

## 11. 提交索引

| 提交 | 内容 |
|---|---|
| `489e13b` | 修正三处论文归因夸大 |
| `9f19412` | 0.2.0 — 补丁后端 / PLT 映射 / detour 注入 |
| `1167fdc` | 构建配置与依赖声明 |
| `f331760` | 补丁深化架构设计 |
| `8b5cac0` | `--guard` 有界拷贝注入 |
| `759e601` | 支持 `-fno-plt` 间接调用解析 |
| `5dae5f9` | 修复 CET 下 stub 地址差 4 字节 |
| `a4140bf` | `audit` 加固体检 |
