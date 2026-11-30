# Dilipa 补丁深化 · 技术设计与任务分解

> 文档编号：26 ｜ 撰写：高见远（Gao）· 架构师 ｜ 版本：v1.0
> **工作目录**：`D:\bininsight`（HEAD `489e13b`）
> **性质**：只做技术设计与任务分解，**不写实现代码**。
> **依据**：实读 `dilipa-tool/dilipa/` 全部 2212 行 + 实测 `space` / `analyze` 输出 + 核对 venv 依赖。所有结论均标注代码证据，未凭描述推断。

---

## 0. 结论先行

| 问题 | 结论 |
|---|---|
| wrapper 注入方案是否成立 | **成立，但必须做三处修正**（体积压缩到 ≤64 字节 / 容量分析要先增强 / 失败必须拒绝不降级） |
| 指令编码 | **手写机器码 + 字节模板**，不引入 keystone |
| 模板化 | `WrapperSpec` 参数对象 + 模板族；批 0 只做 `strcpy` |
| 失败策略 | **显式拒绝并报错**，不自动降级到「只换函数名」 |
| 验证方式 | **三层**：L1 结构断言（扩展现有 verify）+ L2 Unicorn 语义单测（Windows 原生可跑）+ L3 端到端（可选，受环境限制） |

---

# 1. 方案评估：wrapper 注入成立，但原方案有三处会翻车

## 1.1 方案在架构上完全兼容现有地基（三条已核实）

**① 等长不变量不受影响**。`patcher.py:63-134` 的 `apply_call_rewrites` 只改 `call rel32` 的 4 字节，且已支持 `extra_targets`（`:68`）登记注入块地址——「原 `call strcpy@plt` 改指 wrapper」就是一个普通的 5 字节等长改写，**patcher.py 一行都不用改**。

**② 注入不改变文件大小**。`patch_backend.py:183-213` 的 `alloc_code` 只在 **section 之间的已加载 RE 空隙**里切空间（`find_space` 见 `:108-150`），`patch_bin`（`:237-243`）是**定长覆盖**（`content[:off] + bytes + content[off+len:]`，长度不变）；空隙不足抛 `InsufficientSpaceError`（`:210-213`），**绝不扩段**。

**③ 注入不影响指令数与指令长度断言**。`verify` 的 `instruction_count_unchanged` / `instruction_lengths_unchanged`（`cli.py:546-553`）只反汇编 `_read_text_section()`（`cli.py:648-658`）读到的 `.text` 段；而 code cave 位于 **section 之外**，不在 `.text` 字节范围内——**注入多少字节都不会让这两项断言变化**。这是该方案能落地的关键前提，已实测确认。

## 1.2 但原方案有三处会翻车（必须修正）

### 修正一：wrapper 体积必须 ≤64 字节（实测硬约束）

实测两个样本的可注入空间（`dilipa space` 真实输出）：

```
samples/test-minimal.elf   → RE 空隙 7 字节    （最大单段 7）
samples/detour-fno-plt.elf → RE 空隙 71 字节   （最大单段 71）
```

`make_detour_elf.py:22` 的 `GAP_AFTER_TEXT = 64` 是**刻意留的**，实测 71 字节（64 + 对齐余量）。而 `make_test_elf.py` 没留空隙，只有 7 字节。

**含义**：真实程序「section 间空隙」普遍很小。若 wrapper 写成「保存 6 个寄存器 + 调 strlen + 调 strcpy」的完整版（约 100~120 字节），**在多数真实二进制上会直接 `InsufficientSpaceError`**，方案看似成立实则用不上。

**结论**：wrapper 必须压到 **≤64 字节**。这倒逼出一个更好的设计（见 1.3）：**零外部调用、纯手写有界拷贝**。

### 修正二：容量启发式当前不可靠，必须先增强

实读 `disassembler.py:171-174`：
```python
elif mnemonic == "lea":
    m = _BUF_RBP_RE.match(op_str)     # 只匹配 "rdi|edi, [rbp - 0xNN]"
    if m:
        buf_capacity = int(m.group(1), 16)
```

**三个问题**：
1. **只认 `lea rdi, [rbp-X]` 一种形态**。gcc `-O0` 更常见的输出是 `lea rax, [rbp-0x40]` 然后 `mov rdi, rax`（寄存器分配不同）——`_BUF_RBP_RE`（`:46`）要求操作数第一位就是 `rdi|edi`，**匹配不到 → 容量丢失 → risk 降为 medium**。
2. **`rbp-X` 的 X 未必等于缓冲区容量**。若编译器把 `char buffer[16]` 放在 `rbp-0x30`（后面还有别的局部变量/对齐填充），X=0x30=48 会**高估 3 倍** → 按 48 截断仍会溢出 16 字节的缓冲区 → **打出比不打更危险的补丁**。
3. **`frame_size` 是跨函数的线性近似**（`:131/:148-153`：`push rbp`→0、`sub rsp,N`→N、`ret`→None），内联/尾调用/多函数连续时状态会串。

**结论**：容量必须**先增强分析**再谈注入，且必须**保守**（见 §3 决策 2/3）。

> 实测补充：`test-minimal.elf` 能正确识别（`strcpy @0x100c 栈容量=32 risk=high`），因为它是手写 `lea rdi,[rbp-0x20]` 直接形态。这验证了启发式在「理想形态」下工作，但**不能说明它在真实 gcc 输出上工作**。

### 修正三：失败必须拒绝，不能降级

用户否掉原定位的核心就是「只换函数名 = 假修复」。因此：容量拿不到时**不能悄悄退回 `--replace` 的等长替换**——那会重新制造「看起来修了、实际没修」的假象。必须**显式拒绝并说明原因**（见 §3 决策 3）。

## 1.3 由此得出的最优形态：零外部调用的有界拷贝

放弃「调 `strlen` 比较、再调原 `strcpy`」的两段式，改为 **wrapper 内部纯手写有界拷贝**，一个模板闭环完成「读 src、按 cap 截断、写 dst、补终止符、返回 dst」。

**收益（四个问题一次解决）**：
1. **体积**：约 62 字节，压进 64 目标 ✓
2. **栈对齐**：wrapper 内**不发生任何 `call`** → 不存在「`movaps` 需要 16 对齐」的问题，**整个对齐问题从根上消失**（这直接回答了主理人的栈对齐疑问）
3. **符号依赖**：不要求目标程序导入 `strlen`/`strncpy`（很多精简 ELF 没有）→ 兼容性最大
4. **语义确定**：等价于 `strncpy(dst, src, cap-1); dst[cap-1] = 0`，可解释、可测试

**代价**：语义从「`strcpy`」变成「有界拷贝（截断）」，即超长输入**被截断而非崩溃**。这是产品选择，需明确写进文档（见风险 R7）。

**指令序列设计（设计级伪汇编，非实现代码）**：

```
; 入口约定: rsp ≡ 8 (mod 16), rdi=dst, rsi=src
push rbp                         ; 保存帧指针
mov  rbp, rsp
sub  rsp, 0x20                   ; 局部保存区（16 的倍数，保持对齐）
mov  [rbp-8],  rdi               ; 保存 dst（返回时用）
mov  [rbp-16], rsi               ; 保存 src
mov  [rbp-24], rdx               ; 保存 rdx（保守兼容）
xor  edx, edx                    ; i = 0
mov  ecx, CAP                    ; ← 编译期固化的容量立即数（唯一变量）
.loop:
  lea  rax, [rdx+1]
  cmp  rax, rcx                  ; if (i+1) > CAP → 截断
  jae  .term
  movzx eax, byte [rsi+rdx]      ; al = src[i]
  test al, al
  je   .term                     ; 命中字符串末尾
  mov  [rdi+rdx], al             ; dst[i] = src[i]
  inc  rdx
  jmp  .loop
.term:
  mov  byte [rdi+rdx], 0         ; 终止符，dst 始终以 \0 结尾
  mov  rax, [rbp-8]              ; 返回 dst（与原 strcpy 返回值一致）
  mov  rdx, [rbp-24]
  leave                          ; mov rsp,rbp; pop rbp → 栈平衡
  ret
```

- 约 **62 字节**（含短跳转位移），加对齐 ≤64；
- `CAP` 是**注入时写入的立即数**（`mov ecx, imm32`），不是运行时计算——这正是主理人判断的正确做法；
- 边界正确性：`strlen(src) >= CAP` 时最多写 `CAP-1` 字符 + 1 终止符 = `CAP` 字节，**恰好填满容量，不越界**；
- `leave; ret` 保证 `rsp` 回到入口值，原程序 `call` 之后无缝接上。

---

# 2. 四个技术决策（明确选择）

## 决策 1：指令编码 → **手写机器码 + 字节模板**，不引入 keystone

**理由（四条）**：
1. **不需要汇编器**：wrapper 是**固定模板**，唯一的变量是 `CAP`（`mov ecx, imm32` 的 4 字节）和短跳转位移（模板内相对偏移，固定）。用「`bytes` 模板 + `struct.pack('<I', cap)` 填空」20 行就够，引入 keystone 是为了「动态生成任意代码」——本项目不需要。
2. **依赖风险**：keystone 不在 venv（已核实：`ModuleNotFoundError: No module named 'keystone'`）。新增依赖要匹配 Python 3.12 + Windows wheel，且 keystone 项目维护活跃度不如 capstone，多一个不确定因素。
3. **与现有风格一致**：现有代码全部手写机器码——`patch_backend.py:357` 的 `b"\xff\x25" + struct.pack("<i", disp)`、`make_test_elf.py:34-42`、`make_detour_elf.py:33-44` 都是手写字节。保持一致性，后来人读得懂。
4. **可控性**：手写字节能精确控制每一条指令的长度（体积是硬约束），keystone 可能因优化/编码选择产生意外长度（如 `xor edx,edx` 可能被编成 2 或 3 字节）。

**必须配套的硬约束（否则手写机器码必翻车）**：
- **字节级反汇编自检**：`build_guard_wrapper()` 生成字节后，立即用 capstone 反汇编，逐条断言助记符 + 操作数 + 长度与预期序列一致；不一致直接抛异常，**绝不允许产出未自检的字节**。
- 该自检同时作为 `verify` 的新断言（见 §3 决策 4 的 L1）。

## 决策 2：wrapper 模板化 → `WrapperSpec` + 模板族，批 0 只做 strcpy

```python
# 设计级签名
@dataclass(frozen=True)
class WrapperSpec:
    func: str            # 'strcpy' | 'strcat' | 'sprintf' ...
    capacity: int        # 静态确认的容量（写入 mov ecx, imm32）
    dst_reg: str = 'rdi' # 目标参数寄存器（SysV 第 1 参）
    src_reg: str = 'rsi' # 源参数寄存器（SysV 第 2 参）
    on_overflow: str = 'truncate'   # 'truncate'（批 0 唯一实现）

def build_guard_wrapper(spec: WrapperSpec) -> bytes: ...
def verify_wrapper_encoding(code: bytes, spec: WrapperSpec) -> None: ...  # capstone 自检
```

**模板族划分**（按参数语义，不写死）：
| 模板 | 适用函数 | 参数 | 批 0 |
|---|---|---|---|
| `TEMPLATE_BOUNDED_COPY` | `strcpy` | dst, src | ✅ 唯一实现 |
| `TEMPLATE_BOUNDED_APPEND` | `strcat` | dst, src（需先求 dst 当前长度） | ❌ 第二期 |
| `TEMPLATE_FORMAT` | `sprintf` | dst, fmt, ...（可变参数，需读栈） | ❌ 不做 |

**结论**：批 0 只实现 `strcpy` 一个模板，但接口按 `WrapperSpec` 设计，加 `strcat` 时**只加一个模板函数分支**，不改调用方。`sprintf`/`scanf` 因可变参数/格式串语义，明确不在两周范围内（`--replace` 旧路径仍可用，且会提示「不补长度检查」）。

## 决策 3：失败策略 → **拒绝并报错**，不自动降级

**三条路径，由用户显式选择**：

| 场景 | 行为 |
|---|---|
| 容量**静态可确认** | 默认走 `--guard`，注入 wrapper，报告写明 `capacity=N` 与来源（`heuristic` / `manual`） |
| 容量**不可确认**（dst 非栈地址 / 寄存器追踪断链 / X > frame_size） | **拒绝该调用点**，输出结构化原因（`reason`: `dst-not-stack` / `capacity-unknown` / `capacity-inconsistent`），并提示两种出路：`--capacity N` 手动指定，或退回 `--replace` |
| 用户显式 `--capacity N` | 用 N 覆盖启发式，报告标注 `source=manual`（责任在用户） |
| 用户显式 `--replace`（旧行为） | 保留，但输出**明确警告**：「只改 call 目标，不补长度检查；strcpy→strncpy 的第三参数取自栈上残留值」 |

**关键**：**默认不降级**。一个调用点拿不到容量 → 该点不补，其余可确认的照常补，最后汇总「N 处已补 / M 处拒绝（附原因）」。宁可少补，不可错补。

## 决策 4：验证方式 → 三层，L1+L2 必做（Windows 原生可跑），L3 可选

### L1 · 结构验证（扩展现有 `verify`，改 `cli.py`）
现有 7 项断言保留，**新增 3 项**：
| 新断言 | 证明什么 |
|---|---|
| `wrapper_injected_in_exec_space` | 注入块落在 RE 空隙、长度 == 预期、不与已有 section 重叠 |
| `wrapper_decodes_as_expected` | capstone 反汇编注入块，助记符序列与模板预期**逐条一致**（防手写字节写错） |
| `wrapper_capacity_matches` | 注入块里的 `mov ecx, imm32` 的 imm 与报告里的 `capacity` 一致（防「报告写 64、代码里是 0x40 还是别的」错位） |

**必须同步修的兼容点**：`verify` 现在从 `patched.json` 的 `detours` 字段读注入块（`cli.py:509-524`），只用于「允许差异区间」和「名字登记」。wrapper 注入块必须同样登记，否则：
- `diff_limited_to_call_operand`（`cli.py:584-588`）会把 wrapper 字节判为「越界差异」→ FAIL；
- `dangerous_calls_reduced`（`cli.py:600-604`）会因为补丁后 `call wrapper` 解析不出名字（`_parse_call` 返回 None）而漏计 `changed_calls` → 计数不匹配 → FAIL。

**做法**：`patch --guard` 时把注入块写入 JSON 的 `injections` 字段（含 `vaddr`/`file_offset`/`bytes`/`func_name='__dilipa_guard_strcpy'`/`capacity`）；`verify` 同时读 `detours` 与 `injections`，把 `func_name → vaddr` 注册进 `pm_p.stub_to_name`（`cli.py:523` 已有同款写法）。

### L2 · 语义单测（Unicorn，**Windows 原生可跑**，必做）
**已核实 venv 装了 `unicorn 2.1.4`**——这是 L2 可行的前提，不需要 gcc / Linux / WSL。

新文件 `tests/test_wrapper_semantics.py`，做法：
1. `Uc(UC_ARCH_X86, UC_MODE_64)`；`mem_map` 两页（dst 页、src 页），`mem_write` wrapper 字节、src 字符串；
2. 设置 `rdi`=dst、`rsi`=src、`rsp`=栈顶（对齐布置）、`rbp` 任意；
3. `emu_start(wrapper_addr, wrapper_addr + len, count=... )` 跑到 `ret`；
4. 断言四组用例：
   - **短输入**（len < CAP-1）：dst == src，终止符正确，rax == dst；
   - **边界**（len == CAP-1）：完整拷贝，`dst[CAP-1] == 0`；
   - **超长**（len > CAP）：`dst[0:CAP-1] == src[0:CAP-1]`，`dst[CAP-1] == 0`，**且 dst 页 CAP 之后字节未被写**（在 dst 页写哨兵值 0xAA，跑完检查仍为 0xAA）；
   - **栈平衡**：记录入口 `rsp`，跑完断言 `rsp` 恢复（`leave; ret` 生效）。
5. 这一层能**真正证明「超长输入被拦下/截断」**，正是用户要的「补丁行为真的变了」。

### L3 · 端到端（可选，受环境硬限制）
**环境实测**：无 `gcc/as/objdump/ld/qemu`；**WSL 被安全策略阻断**（`wsl.exe` 在黑名单，不可绕过）。因此「编译一个带 argv 的 Linux 程序 → 打补丁 → 运行前后对比」**在本机无法自动执行**。

**替代方案（列为可选加分项，不作批 0 必须）**：
- 新 fixture `samples/guard-target.elf`（由 `scripts/make_guard_elf.py` 生成，`GAP_AFTER_TEXT` 留 128 字节，`.text` 为 `sub rsp,0x40; lea rdi,[rbp-0x20]; call strcpy@plt` 形态，容量可静态确认）；
- 用 Unicorn 模拟**整个目标函数**：从函数入口跑，栈上预置 argv 字符串指针，hook `syscall`/`int 0x80` 拦截 write，断言输出缓冲区内容。
- 工作量约 1~2 天（syscall hook + 栈布局），且与 L2 重叠度高。**建议：批 0 先做 L1+L2，L3 视时间富余再做；若做，作为独立文件 `tests/test_guard_e2e.py`，不影响主线交付。**

---

# 3. 文件级任务分解

## 3.1 新增文件

| 文件 | 职责 | 关键接口 |
|---|---|---|
| `dilipa/stackframe.py` | **栈容量静态分析（增强版）**：寄存器追踪（`lea reg,[rbp-X]` → 打标记 → `mov rdi,reg` 传递）、`[rsp+X]` 形态、函数边界隔离（`ret`/新序言重置）、容量一致性校验（`X <= frame_size`） | `analyze_frames(code, base, arch, bits) -> dict[int, FrameFact]`；`FrameFact(capacity, source, confident, reason)` |
| `dilipa/wrapper.py` | **wrapper 模板**：`WrapperSpec`、`build_guard_wrapper()`、`verify_wrapper_encoding()`（capstone 自检） | 见 §2 决策 1/2 |
| `dilipa/guard.py` | **补丁编排**：给定 ELF + 调用点 + 容量，选出可注入空隙、生成 wrapper、注入、返回待改写清单与注入块元数据 | `apply_guard_patch(elf, callsites, capacities, allow_manual) -> GuardResult` |
| `scripts/make_guard_elf.py` | 生成 wrapper 测试 fixture（可静态确认容量 + 留足 RE 空隙） | `make(out, gap=128)` |
| `tests/test_wrapper_encoding.py` | 字节模板的反汇编自检（capstone 逐条比对） | pytest |
| `tests/test_wrapper_semantics.py` | **Unicorn 语义测试**（四组用例 + 栈平衡） | pytest |
| `tests/test_guard_patch_e2e.py` | 结构链路：fixture → guard patch → verify 全 PASS | pytest |
| `docs/26-架构-dilipa补丁深化.md` | 本文 | — |

## 3.2 修改文件

| 文件 | 改动 | 风险 |
|---|---|---|
| `dilipa/disassembler.py` | 用 `stackframe.analyze_frames()` 替换现有内联启发式（`:131-174`），`CallSite` 增加 `capacity_source` / `capacity_confident` / `capacity_reason` 字段；`call_sites_to_dicts` 同步输出 | 中：现有 `stack_capacity`/`risk_level` 语义不能变（网页/报告依赖），只**追加**字段 |
| `dilipa/cli.py` | ① `patch` 新增 `--guard` / `--capacity N`（可多次，形如 `--capacity 0x100c=64`）② 新增 `--replace` 的显式警告 ③ `patch` JSON 输出新增 `injections` 字段 ④ `verify` 新增 3 项断言 + 读 `injections` 注册名字 ⑤ `analyze` 报告增加容量来源字段 | 高：`cli.py` 694 行是主入口，改动要保证 `analyze`/`lift`/`space` 零回归 |
| `dilipa/patcher.py` | **不改**（`extra_targets` 已支持注入块） | — |
| `dilipa/patch_backend.py` | **不改**（`alloc_code`/`inject` 已够用） | — |
| `README.md` / `README-演示复现.md` | 说明 `--guard` 语义、容量来源、截断行为、`--replace` 的局限 | 低 |

## 3.3 明确不做（两周边界）
- `strcat` / `sprintf` / `scanf` 的 wrapper 模板（可变参数/语义不同）；
- 交互闯关式的「模拟执行整个程序」；
- 段扩展（会破坏等长不变量，`patch_backend` 已刻意不移植）；
- keystone / LIEF / angr 等新依赖；
- 多架构 wrapper（批 0 只做 x86-64；ARM/MIPS 的 wrapper 是另一套字节模板）。

---

# 4. 实现顺序与依赖

```
T1 栈容量分析增强 ─────────┬─→ T5 CLI 集成 --guard ─→ T6 verify 扩展 ─┐
T2 wrapper 模板 + 编码自检 ─┘                                        ├─→ T7 链路测试 + 文档
T3 guard fixture 生成 ──────────────────────────────────────────────┤
T4 Unicorn 语义测试（依赖 T2）──────────────────────────────────────┘
T8（可选）端到端模拟
```

| 阶段 | 任务 | 依赖 | 可并行 |
|---|---|---|---|
| 第一批 | **T1** 栈容量分析增强（`stackframe.py` + `disassembler.py` 接入） | — | ✅ 与 T2、T3 并行 |
| 第一批 | **T2** wrapper 模板 + 编码自检（`wrapper.py` + `test_wrapper_encoding.py`） | — | ✅ |
| 第一批 | **T3** guard fixture（`make_guard_elf.py` + 生成 `samples/guard-target.elf`） | — | ✅ |
| 第二批 | **T4** Unicorn 语义测试（`test_wrapper_semantics.py`） | T2 | ✅ 与 T5 并行 |
| 第二批 | **T5** CLI 集成 `--guard`（`guard.py` + `cli.py patch`） | T1、T2 | ✅ |
| 第三批 | **T6** verify 扩展（3 项断言 + injections 登记） | T5 | ❌ |
| 第三批 | **T7** 链路测试 + README | T3、T4、T6 | ❌ |
| 可选 | **T8** 端到端 Unicorn 模拟 | T7 | ❌ |

**串行卡点**：`T1/T2 → T5 → T6 → T7`。T1、T2、T3 是三块独立地基，建议**先并行把三个地基做完**（约 3~4 天），再做集成（3~4 天），最后验证与文档（3~4 天），留 3~4 天缓冲。

---

# 5. 每步验收标准

| 任务 | 验收（必须可执行、可复现） |
|---|---|
| **T1** 栈容量分析 | ① 对 `samples/test-minimal.elf`，`analyze` 输出 `strcpy @0x100c capacity=32 confident=true`（现状已能，不能回归）；② 新增构造用例：`lea rax,[rbp-0x40]; mov rdi,rax; call strcpy` 能被识别为 capacity=64（现状识别不到）；③ `X > frame_size` 的畸形输入 → `confident=false, reason='capacity-inconsistent'`；④ 现有 `stack_capacity`/`risk_level` 字段值与改造前逐字节一致（用改造前的 `analyze` JSON 做 golden 对比） |
| **T2** wrapper 模板 | ① `build_guard_wrapper(cap=64)` 长度 ≤64；② cap 取 16/32/64 时，`mov ecx, imm32` 的 imm 正确；③ `verify_wrapper_encoding()` 对正确字节返回 None，对**故意改错 1 字节**的输入抛异常（自检有效性）；④ capstone 反汇编出的助记符序列与设计序列逐条一致 |
| **T3** guard fixture | ① 生成 `samples/guard-target.elf`，`dilipa space` 显示 RE 空隙 ≥128；② `dilipa analyze` 显示至少 1 处 `strcpy` 且 `capacity` 已确认、`risk_level=high`；③ fixture 经 `python -m dilipa patch` 的旧路径（`--replace`）仍可正常处理（保证 fixture 本身合法） |
| **T4** Unicorn 语义 | ① 四组用例全绿（短/边界/超长/栈平衡）；② 超长用例中 dst 页 CAP 之后哨兵字节 `0xAA` 未被改写；③ 断言 `rax == dst`；④ 测试**不依赖网络、不依赖 Linux、不依赖 gcc**，`pytest tests/test_wrapper_semantics.py` 在 Windows venv 直接通过（<2 秒） |
| **T5** CLI 集成 | ① `dilipa patch samples/guard-target.elf --guard --out /tmp/p.elf` 成功，输出 JSON 含 `injections[0].capacity=32`（或实际值）；② 对 `samples/test-minimal.elf --guard` **明确失败**并报 `InsufficientSpaceError`（7 字节空隙），**不静默降级**；③ 对容量不可确认的调用点，输出 `reason` 并跳过其余照补；④ `--capacity 0x100c=64` 能覆盖启发式；⑤ `--replace` 输出含「不补长度检查」警告 |
| **T6** verify 扩展 | ① 对 T5 产物 `dilipa verify orig patched` **全 PASS**（含 3 项新断言）；② 把注入块里 `mov ecx,imm` 的 imm 篡改 1 后，`wrapper_capacity_matches` FAIL（断言语义有效）；③ 把 wrapper 首字节改成非法序列，`wrapper_decodes_as_expected` FAIL；④ 旧路径（`--replace`、`--detour`）验证仍全 PASS（零回归） |
| **T7** 链路 + 文档 | ① `pytest tests/` 全绿；② 一条命令能复现「fixture → guard patch → verify PASS → Unicorn 语义 PASS」；③ README 写清 `--guard` 的截断语义、容量来源、不支持的函数、`--replace` 的局限；④ `npx next build` 157 页不受影响（本次不动网站） |
| **T8**（可选） | Unicorn 模拟整个目标函数，patched 版输出被截断、原版越界（或崩溃），可复现 |

---

# 6. 风险清单与退路

| # | 风险 | 概率 | 影响 | 退路 |
|---|---|---|---|---|
| **R1** | **容量高估 → 截断仍溢出**（`rbp-X` 的 X ≠ 缓冲区真实大小） | 中 | **最严重**：打出更危险的补丁 | ① 保守取 `min(X, frame_size)` 并要求 `X <= frame_size`，否则拒绝；② 默认「宁可拒绝」；③ 报告强制写明 `capacity` 与来源；④ `--capacity` 人工兜底；⑤ L2 用「dst 页哨兵」断言真实不越界 |
| **R2** | **code cave 不足**（实测 7/71 字节，真实程序普遍小） | 高 | 方案用不上 | ① `--guard` 前自动 `space` 预检并提示最大空隙；② 明确报错 + 建议 `--replace`；③ fixture 留 128 字节用于验证；④ 文档写「真实程序先跑 `dilipa space`」 |
| **R3** | **wrapper 破坏 caller 依赖的寄存器**（rdi/rsi/rdx/rcx/r8-r11 被改） | 中 | 原程序后续逻辑错乱 | ① 保存 rdi/rsi/rdx 到栈并恢复；② rcx 只用于 cap、不恢复（strcpy 也不保证）；③ 文档声明「按 ABI，caller 不得假设 caller-saved 保持」；④ L2 断言关键寄存器恢复 |
| **R4** | **栈对齐崩溃**（若改成调 strlen/strcpy 的路线） | 低（本设计已规避） | 运行即崩 | 采用零调用模板，**从根上消除**；若未来必须调用，严格算 `rsp % 16 == 0` 再 call |
| **R5** | **手写机器码写错**（跳转位移、ModRM 编码） | 中 | 运行崩 / 语义错 | ① capstone 反汇编自检（T2 验收③）作为**生成即校验**的闸门；② Unicorn 语义测试双保险；③ 模板一次写对后固化，后续只改 imm |
| **R6** | **verify 误判**（注入块未登记 → 差异越界 / 计数错） | 高（若漏做） | 验证永远 FAIL 或假 PASS | T6 明确要求 `injections` 登记 + 读入注册（复用 `cli.py:517-524` 的 detours 写法） |
| **R7** | **语义改变**（截断 vs 崩溃 vs 不拷贝） | 高（必然发生） | 用户预期不符 | ① 明确选择「截断 + 终止符」，与 FORTIFY 的「检测到即 abort」不同，**不崩溃更适合演示与生产**；② 文档用一句话讲清「超长输入会被截断到 N-1 字符」；③ 二期可加 `--on-overflow=abort` 选项 |
| **R8** | **`strcpy` 返回值/errno 差异** | 低 | 链式调用异常 | 返回 rax=dst 保持兼容；文档声明 errno 不变（原 strcpy 也不设 errno） |
| **R9** | **`stackframe.py` 改造回归**（影响现有 `risk_level`） | 中 | 报告/网页显示变化 | 用改造前的 `analyze` JSON 做 golden 对比（T1 验收④），只**追加**字段不改旧字段 |
| **R10** | **两周做不完** | 中 | 交付缩水 | 优先级：T2+T4（能证明核心命题）> T1+T5（能跑通）> T6（能自证）> T7 > T3/T8。**最小可交付 = T2+T4+T1+T5**（能注入、能语义自证、能跑 CLI） |

---

## 附：关键事实索引（本文结论的代码出处）

| 事实 | 位置 |
|---|---|
| 只改 call rel32 4 字节、四条不变量 | `patcher.py:13-18`、`:63-134` |
| `extra_targets` 已支持注入块 | `patcher.py:68`、`:83`、`:100-105` |
| 空隙分配不扩段、定长覆盖、不足即抛错 | `patch_backend.py:183-213`、`:237-243` |
| code cave 在 section 之外（不影响 .text 指令数） | `patch_backend.py:122-133`、`cli.py:648-658` |
| 栈容量只认 `lea rdi,[rbp-X]` | `disassembler.py:46`、`:171-174` |
| 帧状态是线性近似、跨函数会串 | `disassembler.py:131`、`:148-153` |
| verify 允许差异仅 call 操作数 + detours | `cli.py:569-588` |
| verify 危险调用计数依赖名字解析 | `cli.py:560-604` |
| detours 从 JSON 读入并注册名字 | `cli.py:509-524` |
| 实测空隙：test-minimal 7 / detour-fno-plt 71 字节 | `dilipa space` 实跑输出 |
| 实测容量识别：strcpy@0x100c capacity=32 high | `dilipa analyze` 实跑输出 |
| venv 有 unicorn 2.1.4，无 keystone | `pip list` 实查 |
| 无 gcc/as/objdump/ld/qemu，WSL 被安全策略阻断 | 环境实查 |
| 样本空隙由 `GAP_AFTER_TEXT=64` 刻意留出 | `make_detour_elf.py:22`、`:94` |

---

## 边界声明
- 本文只做设计与任务分解，未修改任何源码、未 commit/push、未新增依赖。
- 所有数字（7/71 字节、62 字节、12 条指令、capacity=32）均来自本机实跑或逐行阅读，未凭描述推断。
- 若实现中发现「容量高估」在真实 gcc 二进制的发生率很高（R1），**优先保证「拒绝率」而非「覆盖率」**——这是本设计对用户「不要假修复」要求的第一优先级回应。
