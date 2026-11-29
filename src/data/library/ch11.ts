/**
 * 系统与主机 —— 7 条。内容逐字取自 docs/20 v2（+表 B 同步）。
 * 7 条全为形态 B 知识卡 + 案例演示 + 指导（本主题无低档条目，故无 3 题自测）：
 * 高 2（buffer-overflow/format-string）+ 中 5（os-privesc/windows-privesc/credential-theft/lateral-movement/persistence）。
 * templateId：TPL-CHAIN×7（利用链 / OS 提权链 / 攻击生命周期链三类理由）。
 * 所有示例均为「演示样例」，且提权/凭据/横向/持久化验证仅限授权测试环境、无害验证。
 *
 * 术语四档标注（复用引用批次）：stack/shellcode/checksec/canary/nx/rop/format-spec/info-leak = 复用，主线——沙箱案例补充批次；
 * permission-model = 复用，访问控制与授权主题批次；authentication = 复用，认证与会话主题批次；
 * hardcoded-secret = 复用，信息泄露与配置主题批次；key-management = 复用，密码学与随机数主题批次。
 */

import type { LearningEntry, InteractiveEntry } from './types';

const bufferOverflow: InteractiveEntry = {
  id: 'buffer-overflow',
  kind: 'vuln',
  chapter: 11,
  title: '缓冲区溢出（栈 / 堆）',
  hazard: 5,
  difficulty: 'advanced',
  scene: ['系统'],
  aliases: ['缓冲区溢出', '栈溢出', '堆溢出', 'Buffer Overflow'],
  oneLiner:
    '程序向固定长度内存写超长数据、覆盖相邻内存（返回地址/函数指针）时，攻击者能劫持执行流，让服务器执行自己的代码。',
  cause:
    'C/C++ 的 strcpy、sprintf、gets、memcpy 不校验长度；整数溢出导致分配长度算错（联动 11.2）；格式化字符串（联动 11.2）。为什么覆盖返回地址能劫持执行流：函数调用时栈上依次放着局部变量和返回地址（函数干完活该回哪儿继续执行）；超长输入从局部变量往外盖，盖到返回地址时就把「回哪儿」改成了攻击者指定的地址——程序以为在按流程走，其实拐到了攻击者写的地方。',
  where: 'C/C++ 原生程序、网络协议解析器、文件解析器、固件/嵌入式、任何调用不安全字符串函数处。',
  kinds: [
    { name: '栈溢出', plain: '盖掉栈上的返回地址', signal: '崩溃地址像可控数据（0x41414141）' },
    { name: '堆溢出', plain: '盖掉堆元数据/函数指针', signal: '堆布局被破坏后的异常崩溃' },
    { name: '整数溢出致溢出', plain: '长度算错导致分配过小', signal: '联动 11.2 的长度计算' },
  ],
  signals: ['输入超长字符串导致段错误', '崩溃地址像可控数据（0x41414141 = AAAA）', '保护机制状态（ASLR/DEP/Canary/PIE）影响利用难度'],
  impact: '本地或远程代码执行；权限提升（联动 11.3）；拒绝服务。',
  verify: [
    '模糊测试（AFL 类工具）→ 定位崩溃点（演示样例，授权环境）。',
    '判断是否可控 EIP/RIP（崩溃地址是否等于输入字节）。',
    '检查保护机制（checksec）——Canary/NX/PIE/RELRO。',
    '构造利用：ROP 绕过 DEP、信息泄露绕过 ASLR（链接现有 4 个实战沙箱，不复制内容）。',
  ],
  protect: {
    root: '安全函数（strncpy_s、snprintf）与带边界检查的容器；内存安全语言（Rust/Go）重写关键组件。',
    harden: '编译期 -fstack-protector、-D_FORTIFY_SOURCE、ASLR、PIE、RELRO。',
    fallback: '输入长度硬限制；崩溃监控。',
  },
  mistakes: [
    '以为「开了 Canary 就安全」（可被信息泄露绕过）。',
    '忽略堆溢出与整数溢出（只盯栈）。',
    '只看崩溃不看可控性（崩溃≠可利用，可控才可利用）。',
  ],
  terms: ['buffer-overflow', 'stack', 'shellcode', 'checksec', 'canary', 'nx', 'rop'],
  relatedTerms: ['integer-overflow', 'format-string', 'stack', 'canary', 'nx', 'rop'],
  pinyin: { full: 'huan chong qu yi chu', joined: 'huanchongquyichu', initial: 'hcyqc' },
  related: ['format-string', 'integer-overflow', 'shellcode'],
  caseDemo: {
    material:
      "场景（演示样例，C 程序，授权测试环境）：\n服务端逻辑（演示样例）：\n  void vuln(char *input) {\n    char buf[64];              ← 64 字节缓冲区\n    strcpy(buf, input);        ← 不校验长度（演示样例）\n  }\n  栈布局：buf[64] 之后紧接 saved_ebp(4 字节) + 返回地址(4 字节)\n\n攻击步骤：\n1. 发送 64 个 'A' → 填满 buf（注：strcpy 会追加 \\0，实写 65 字节、盖掉 saved_ebp 首字节；不碰返回地址，结论仍成立）（正常）\n2. 发送 68 个 'A' → 多出的 4 字节盖住 saved_ebp\n3. 发送 72 个 'A' → 再多 4 字节盖住返回地址 → 崩溃时 EIP=0x41414141\n   （0x41414141 = 'AAAA' 的 ASCII——崩溃地址就是可控数据的证据）\n4. 把最后 4 字节换成目标地址 → 执行流被劫持（演示样例，无害地址）\n\n逻辑链自查（硬标准：字节偏移与栈布局逐字符对上）：\n输入（72 字节 'A'）\n→ 机制（strcpy 无长度校验，从 buf 起连续写——64 字节填满 buf、+4 盖 saved_ebp、+4 盖返回地址）\n→ 结果（返回地址 = 0x41414141 = 'AAAA'，执行流可控）✔\n逐字符核对：buf[64] → 64 字节对齐 ✔；saved_ebp 在第 65~68 字节 ✔；返回地址在第 69~72 字节 ✔\n           0x41414141 逐字符 = 四个 0x41 = 'AAAA' ✔\n           （开 Canary 时第 65~68 字节是栈保护值，覆盖触发 __stack_chk_fail——修法即此）✔",
    language: 'plaintext',
    note: '材料为演示样例，程序与地址为虚构，非现场运行、非真实系统（仅限授权测试环境）。修法对照：安全函数（限制拷贝长度）+ Canary（第 65 字节前的保护值被改即报警）+ ASLR/PIE（地址不可预测）。',
    source: 'demo',
  },
  guide: {
    why: '盯「写入有没有边界」。C 字符串函数把「写多少」交给数据自己决定——数据说写多长就写多长，栈上返回地址就在旁边。判断链：崩溃→可控性（EIP 是否等于输入字节）→保护机制（Canary/NX/PIE）→能否绕。',
    how: '① 找不安全函数；② 模糊测试定位崩溃；③ 看崩溃地址是否可控；④ 检查保护机制；⑤ 修复按「安全函数+编译期保护+内存安全语言」三件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1101', summary: '缓冲区溢出实战沙箱（现有 4 个案例；成因：不安全字符串函数无长度校验；教训：安全函数+编译期保护）', lesson: '安全函数 + 编译期保护', source: '〔本站〕主线二进制实战案例（/learn 站内链接）', credibility: '平台' },
  ],
};

const formatString: InteractiveEntry = {
  id: 'format-string',
  kind: 'vuln',
  chapter: 11,
  title: '格式化字符串 / 整数溢出',
  hazard: 4,
  difficulty: 'advanced',
  scene: ['系统'],
  aliases: ['格式化字符串', '格式串漏洞', 'Format String'],
  oneLiner:
    '把用户输入当 printf 的格式串时，%x 能泄露内存、%n 能写内存——格式串本该是常量，用户数据只能当参数。',
  cause:
    'printf(user_input) 把用户数据放到了格式串参数的位置；整数计算（int len = a * b）回绕成小值。为什么 %x 能泄露、%n 能写：printf 按格式串里的 % 个数从栈上依次取参数——如果格式串是用户给的，用户就能「凭空指定取几个参数」（%x%x%x 把栈上值当十六进制打印=泄露），%n 更把「已打印字符数」写到指定地址（写内存）。格式串本该是常量，用户数据是参数——位置错了，读写权限就交出去了。',
  where: 'C/C++ 的 printf/sprintf/syslog 类调用；日志格式化（联动 8.9 日志内容）；长度/大小计算（malloc(size) 前的乘法/加法）。',
  kinds: [
    { name: '格式串泄露', plain: '%x/%p 打印栈内容', signal: '输入 %x%x%x 回显十六进制内存' },
    { name: '格式串写内存', plain: '%n 写指定地址', signal: '输入含 %n 导致异常写' },
    { name: '崩溃型', plain: '%s 指向非法地址', signal: '输入 %s 导致崩溃' },
    { name: '整数溢出', plain: '长度算错绕过检查', signal: '大数相乘后分配远小于写入量' },
  ],
  signals: ['输入 %x%x%x 回显十六进制内存', '输入 %s 导致崩溃', '大数相乘后分配的内存远小于实际写入量'],
  impact: '内存泄露（绕过 ASLR，联动 11.1）；任意内存写（%n→执行流劫持）；缓冲区溢出（整数溢出致分配过小，联动 11.1）。',
  verify: [
    '找格式串来自用户的 printf 类调用（演示样例，授权环境）。',
    '构造 %x 序列看回显（泄露面）；%n 观察异常写（写面）。',
    '整数面：大数乘法构造，看分配长度与实际写入是否匹配。',
  ],
  protect: {
    root: '格式串使用常量（printf("%s", buf)）；所有长度计算做溢出检查，使用安全整数库。',
    harden: '编译器格式串警告（-Wformat-security）；静态分析。',
    fallback: '输入中 % 字符过滤（辅助，不替代根治）。',
  },
  mistakes: [
    '以为「过滤 % 就安全」（治标，根治是常量格式串）。',
    '只盯栈溢出不盯整数溢出（长度算错是另一条路）。',
    '忽略日志函数（syslog(fmt) 同样中招）。',
  ],
  terms: ['format-string', 'integer-overflow', 'buffer-overflow', 'info-leak'],
  relatedTerms: ['format-spec', 'integer-overflow', 'buffer-overflow', 'info-leak'],
  pinyin: { full: 'ge shi hua zi fu chuan', joined: 'geshihuazifuchuan', initial: 'gshzfc' },
  related: ['buffer-overflow', 'integer-overflow', 'info-leak'],
  caseDemo: {
    material:
      '场景（演示样例，C 程序，授权测试环境）：\n服务端逻辑（演示样例）：\n  printf(user_input);            ← 用户输入直接当格式串（演示样例）\n  正确写法应是：printf("%s", user_input);\n\n攻击步骤：\n1. 输入 %x%x%x → 回显类似 8048a3b f7e2c110 41414141\n   ——printf 按 % 的个数从栈上取了 3 个值当十六进制打印 = 内存泄露\n2. 输入 %p → 打印指针值（泄露地址，绕过 ASLR，联动 11.1）\n3. 输入 %n（配合可控地址）→ 把「已打印字符数」写到指定地址 = 写内存\n\n逻辑链自查（硬标准：格式符字面与服务端解析逐字符对上）：\n输入（%x%x%x）\n→ 机制（printf 按格式串里的 % 个数从栈取参数——用户提供格式串则「取几个」由用户定）\n→ 结果（栈上值被打印出来 = 内存泄露）✔\n逐字符核对：%x 字面逐字符（小写 x；写成 %X 是大写十六进制，输出形态不同）✔\n           %p 逐字符（指针格式，泄露地址；%s 则按地址取字符串，非法地址即崩溃）✔\n           %n 逐字符（写已打印字符数到指针参数——字面 n 不是数字，混淆即构造不成立）✔',
    language: 'plaintext',
    note: '材料为演示样例，回显值为虚构，非现场运行、非真实系统（仅限授权测试环境）。修法对照：常量格式串（第 1 步 %x 变为普通文本打印，不被解析）+ 整数溢出检查。',
    source: 'demo',
  },
  guide: {
    why: '盯「谁在决定 %」。格式串是指令（告诉 printf 怎么取参数），用户数据是材料——把材料放到指令位置，用户就拿到了「取几个参数、往哪写」的控制权。',
    how: '① 找格式串来自用户的 printf 类调用；② %x/%p 测泄露、%n 测写；③ 整数面测长度计算；④ 修复按「常量格式串+溢出检查+编译警告」三件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1102', summary: '格式化字符串漏洞实战沙箱（成因：用户输入当格式串；教训：常量格式串）', lesson: '常量格式串', source: '〔本站〕主线二进制实战案例（/learn 站内链接）/ OWASP 格式串防护', credibility: '平台' },
  ],
};

const osPrivesc: InteractiveEntry = {
  id: 'os-privesc',
  kind: 'vuln',
  chapter: 11,
  title: '本地权限提升（Linux）',
  hazard: 5,
  difficulty: 'intermediate',
  scene: ['系统'],
  aliases: ['本地权限提升', 'Linux 提权', 'OS 提权', 'Local Privilege Escalation'],
  oneLiner:
    '从低权限用户提到 root，多数时候不是内核 0day，而是——配置错误（SUID、sudo、可写计划任务）摆在那里等人用。',
  cause:
    '为什么 SUID 能提权：普通程序以运行者身份执行；带 SUID 位的程序以文件所有者（常是 root）身份执行——如果一个 root 拥有的 SUID 程序能被诱导执行任意命令（find … -exec、vim shell 逃逸），普通用户就借它拿到了 root 的权力。提权多半是「配置给了钥匙」而不是「撬锁」——这是它与应用层越权（4.2）的根本区别：层级在 OS。',
  where:
    'SUID 程序（find / -perm -4000 -type f 2>/dev/null）；sudo 配置（sudo -l 的 NOPASSWD/通配符滥用）；计划任务（crontab -l、/etc/cron* 脚本可写）；服务配置（systemctl list-units 且配置可写）；敏感文件（/etc/passwd、/etc/shadow、/etc/sudoers 权限过宽）；环境变量/PATH/LD_PRELOAD 劫持；内核版本（uname -a，DirtyPipe/PwnKit 类已知 CVE）；容器特征（/.dockerenv、cgroup——逃逸路径）。',
  kinds: [
    { name: 'SUID 滥用', plain: '借 root 程序办事', signal: 'find/vim/nmap 的 -exec/shell 逃逸' },
    { name: 'sudo 配置错误', plain: '免密/任意命令', signal: 'NOPASSWD、通配符滥用' },
    { name: '可写计划任务/服务', plain: '改脚本等 root 执行', signal: 'cron 脚本可写、root 服务配置可写' },
    { name: '敏感文件可写', plain: '直接加 root 用户', signal: '/etc/passwd/sudoers 权限过宽' },
    { name: '环境变量劫持', plain: '换掉 root 调用的程序', signal: '$PATH/LD_PRELOAD' },
    { name: '内核/容器', plain: '已知洞或逃逸', signal: 'uname -a、Docker 特征' },
  ],
  signals: ['SUID 二进制列表', 'sudo -l 结果', '可写的 cron/服务脚本', '敏感文件权限', '内核版本', '容器特征'],
  impact: '普通用户→root（全机失守）；为 11.5 凭据窃取（读 LSASS 等效的 root 内存凭据）、11.6 横向、11.7 持久化铺路。',
  verify: [
    '逐项跑清单（演示样例，授权环境）：SUID、sudo、cron、服务、敏感文件、环境变量、内核、容器。',
    '每项问「能不能借它执行 root 命令」。',
    '无害验证（如 id 看 UID 变化），不做破坏性操作。',
  ],
  protect: {
    root: '最小权限原则；服务账号降权；文件权限收紧。',
    harden: '定期基线核查（SUID/sudo/定时任务）；补丁管理（内核 CVE）；SELinux/AppArmor。',
    fallback: '提权行为检测（异常 UID 切换告警）。',
  },
  mistakes: [
    '只查内核 CVE 不查配置错误（多数提权是配置问题）。',
    '混淆应用层越权（4.2）与 OS 提权（本条）——层级不同。',
    '做破坏性验证（生产环境加用户）——授权环境+无害验证。',
  ],
  terms: ['os-privesc', 'permission-model'],
  relatedTerms: ['windows-privesc'],
  pinyin: { full: 'ben di quan xian ti sheng', joined: 'bendiquanxiantisheng', initial: 'bdqxts' },
  related: ['permission-model', 'windows-privesc', 'credential-theft'],
  caseDemo: {
    material:
      '场景（演示样例，Linux 主机，授权测试环境）：\n服务端逻辑（演示样例）：\n  当前用户 alice（uid=1001），非 root\n  /usr/bin/find 带 SUID 位且属主 root（历史配置）→ 以 root 身份执行\n\n攻击步骤：\n1. find / -perm -4000 -type f 2>/dev/null → 列出 SUID 程序，发现 /usr/bin/find\n2. 利用 find 的 -exec 执行命令（演示样例，无害验证）：\n   find /tmp -exec /bin/sh -p \\; -quit\n   → 对第一个匹配文件即执行 -exec；sh -p 保留 root 权限（-p 是逐字符关键选项；前提：/bin/sh 指向 bash 时 -p 生效，dash 下行为不同，可改 /bin/bash -p）\n3. id → uid=0(root)（无害确认，不做破坏性操作）\n\n逻辑链自查（硬标准：命令字面与权限模型逐字符对上）：\n输入（find /usr/bin/find 的 SUID + 构造的 -exec 命令）\n→ 机制（SUID 让 find 以 root 身份执行——find 的 -exec 就用 root 权限跑 sh）\n→ 结果（uid 从 1001 变 0，提权成立）✔\n逐字符核对：选项字面 -perm -4000（SUID 位）逐字符 ✔\n           -exec /bin/sh -p 中 -p 逐字符（保留权限选项；写成 -P 语义不同，构造不成立）✔\n           触发条件核对：-exec 需至少一个匹配文件——v1 的 -name x 会让构造依赖 /tmp 预置文件（无匹配则 -exec 不执行，GTFOBins 标准载荷不带 -name）；改用不带 -name 的写法，对第一个匹配文件即执行 ✔\n           -quit 逐字符（找到第一个匹配即停止，避免重复弹 shell）✔',
    language: 'plaintext',
    note: '材料为演示样例，主机与命令为虚构，非现场运行、非真实系统（仅限授权测试环境，无害验证）。修法对照：去掉 find 的 SUID 位（第 1 步列表里没有可利用项）+ 基线核查。',
    source: 'demo',
  },
  guide: {
    why: '盯「谁把钥匙给了谁」。提权多半不是撬锁是拿错钥匙——SUID 让程序借 root 身份运行、sudo 免密放行了命令、cron 脚本能被普通用户改。权限层级是 OS（4.2 是应用层角色，本条是 uid 0）。',
    how: '① 八项清单逐跑；② 每项问「能否借它执行 root 命令」；③ 无害验证；④ 修复按「最小权限+基线核查+补丁+MAC」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1103', summary: 'Linux 本地提权基线核查（成因：SUID/sudo/计划任务配置错误；教训：最小权限+基线核查）', lesson: '最小权限 + 基线核查', source: 'OWASP/CIS Linux 基线', credibility: '权威' },
  ],
};

const windowsPrivesc: InteractiveEntry = {
  id: 'windows-privesc',
  kind: 'vuln',
  chapter: 11,
  title: 'Windows 特权与提权',
  hazard: 5,
  difficulty: 'intermediate',
  scene: ['系统'],
  aliases: ['Windows 提权', '特权提升', 'Windows 特权', 'Windows Privilege Escalation'],
  oneLiner:
    '服务二进制路径可写、未加引号、AlwaysInstallElevated 开启、令牌可模拟——普通用户借 Windows 的配置漏洞升到 SYSTEM。',
  cause:
    '为什么服务路径能提权：Windows 服务常以 SYSTEM 运行，如果服务的二进制路径可写，把那个文件换成自己的程序，下次服务启动就以 SYSTEM 跑攻击者的代码；未加引号的服务路径（C:\\Program Files\\...）还会被 Windows 按空格截断优先执行前半段的程序（路径劫持）。为什么令牌能提权：SeImpersonatePrivilege 允许模拟其他用户的令牌（Potato 系列把 SYSTEM 令牌「借」过来）——SYSTEM 是比管理员更高的权限环。',
  where:
    '服务权限（二进制路径可写、未加引号路径、服务账号权限过高）；AlwaysInstallElevated 注册表策略；可写计划任务脚本；令牌窃取与模拟（SeImpersonatePrivilege→Potato）；UAC 绕过（自动提升的二进制、COM 接口）；未打补丁的内核漏洞。',
  kinds: [
    { name: '服务配置错误', plain: '换掉服务程序', signal: '二进制路径可写、路径未加引号' },
    { name: '策略开启', plain: '任意 MSI 以 SYSTEM 装', signal: 'AlwaysInstallElevated=1' },
    { name: '令牌模拟', plain: '借 SYSTEM 令牌', signal: 'SeImpersonatePrivilege + Potato' },
    { name: 'UAC 绕过', plain: '绕过弹窗提升', signal: '自动提升二进制/COM 接口' },
    { name: '内核漏洞', plain: '补丁缺失', signal: '未打补丁版本' },
  ],
  signals: ['服务路径可写/未加引号', 'AlwaysInstallElevated 注册表开启', '计划任务脚本可写', '有 SeImpersonatePrivilege', 'UAC 可绕过特征'],
  impact: '普通用户→SYSTEM（全机最高权限）；为凭据窃取（LSASS）、横向、持久化铺路。',
  verify: [
    '枚举服务配置（路径可写/未加引号/账号权限），查 AlwaysInstallElevated（演示样例，授权环境）。',
    '查当前令牌特权（whoami /priv 看 SeImpersonatePrivilege）。',
    '无害验证（如 whoami 看是否变 SYSTEM）。',
  ],
  protect: {
    root: '服务目录权限收紧、路径加引号、禁用 AlwaysInstallElevated、最小权限服务账号。',
    harden: '及时补丁；开启 Credential Guard / LSA 保护（联动 11.5）。',
    fallback: '异常特权使用检测。',
  },
  mistakes: [
    '只盯内核漏洞不查服务配置（配置错误更常见）。',
    '忽略「未加引号路径」这种细节（逐字符级别的配置差异）。',
    '与 4.2 应用层越权混淆（层级不同）。',
  ],
  terms: ['windows-privesc', 'os-privesc', 'credential-theft'],
  relatedTerms: ['os-privesc', 'credential-theft', 'lateral-movement'],
  pinyin: { full: 'windows te quan yu ti quan', joined: 'windowstequanyutiqun', initial: 'wdtqytq' },
  related: ['os-privesc', 'credential-theft', 'lateral-movement'],
  caseDemo: {
    material:
      '场景（演示样例，Windows 主机，授权测试环境）：\n服务端逻辑（演示样例）：\n  服务 VulnSvc 以 SYSTEM 运行，二进制路径 C:\\svc\\app.exe 的目录对 Users 可写\n\n攻击步骤：\n1. 枚举服务配置（演示样例，无害）：\n   sc qc VulnSvc → BINARY_PATH_NAME : C:\\svc\\app.exe（SYSTEM 运行）\n2. 检查目录权限：icacls C:\\svc → Users 有 (W)/(M) 权限掩码（写/修改）\n3. 把 app.exe 换成无害测试程序（演示样例，写一行标记文件）\n4. 前提：普通用户通常无 SERVICE_STOP/START 权限——改完二进制后等服务崩溃自动拉起 / 系统重启生效，或（演示样例）注明该用户对服务有异常启动权限后再 sc stop/start\n   → 服务以 SYSTEM 重启加载替换后的程序 → 标记文件生成（证明提权）\n\n逻辑链自查（硬标准：命令字面与权限模型逐字符对上）：\n输入（服务路径 C:\\svc\\app.exe 可写 + 服务以 SYSTEM 运行）\n→ 机制（服务启动时加载该路径的二进制——换成攻击者程序即以 SYSTEM 执行）\n→ 结果（测试程序以 SYSTEM 运行，提权成立）✔\n逐字符核对：sc qc 逐字符（查询服务配置；写成 sc qc VulnSvc 的服务名须逐字符一致）✔\n           BINARY_PATH_NAME 逐字符（服务路径字段名；C:\\svc\\app.exe 路径逐字符）✔\n           icacls 的 (W)/(M) 权限掩码逐字符（写成 (RX) 只读执行则不成立；(W)=写、(M)=修改）✔',
    language: 'plaintext',
    note: '材料为演示样例，服务名与路径为虚构，非现场运行、非真实系统（仅限授权测试环境，无害验证）。修法对照：收紧 C:\\svc 目录权限（第 2 步无 (W)/(M) 权限）+ 路径加引号 + 最小权限服务账号。',
    source: 'demo',
  },
  guide: {
    why: '盯「SYSTEM 的服务听谁的」。服务以最高权限运行，但加载的二进制/配置如果普通用户能改，SYSTEM 的权力就借给了普通用户。与 11.3 并记：Linux 借 SUID、Windows 借服务配置——同一个「配置给错钥匙」的道理。',
    how: '① 服务路径/引号/账号；② AlwaysInstallElevated；③ 令牌特权；④ 无害验证；⑤ 修复按「权限收紧+路径引号+禁策略+补丁+LSA 保护」五件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1104', summary: 'Windows 特权提升防护指引（成因：服务配置错误/策略开启/令牌模拟；教训：最小权限+路径引号+禁策略）', lesson: '最小权限 + 路径引号 + 禁策略', source: 'Microsoft 安全基线 / CIS Windows Benchmark', credibility: '权威' },
  ],
};

const credentialTheft: InteractiveEntry = {
  id: 'credential-theft',
  kind: 'vuln',
  chapter: 11,
  title: '凭据窃取',
  hazard: 5,
  difficulty: 'intermediate',
  scene: ['系统'],
  aliases: ['凭据窃取', '凭证窃取', '口令抓取', 'Credential Theft'],
  oneLiner:
    '凭据散落在配置文件、浏览器、Git、SSH 私钥、内存和日志里——拿到一台主机后，偷凭据比打洞更快。',
  cause:
    '为什么内存里有凭据：登录后的口令/票据会在内存（Windows 的 LSASS 进程）里以可还原形式存在——拿到主机权限就能抓取；浏览器/数据库客户端把口令存在本地（方便自动登录）；Git 历史里躺着旧密钥（联动信息泄露与配置主题 8.1）。偷比猜省事：撞库/弱口令是猜（3.1），凭据窃取是直接拿——拿到即能用。',
  where:
    '配置文件（.env、web.config、application.yml）；浏览器保存的口令；Git 凭据；SSH 私钥；数据库客户端配置；内存（LSASS）；SAM 数据库；日志中的明文口令（联动 8.9）。',
  kinds: [
    { name: '文件型', plain: '翻配置/历史', signal: '.env、web.config、Git 历史' },
    { name: '客户端型', plain: '读浏览器/客户端缓存', signal: '保存的口令、DB 客户端配置、SSH 私钥' },
    { name: '内存型', plain: '抓进程内存', signal: 'LSASS 抓取（需 LSA 保护才难抓）' },
    { name: '数据库型', plain: '读 SAM', signal: '本地账号哈希' },
    { name: '日志型', plain: '翻日志', signal: '明文口令入日志（8.9）' },
  ],
  signals: ['凭据字面（password=、BEGIN PRIVATE KEY）', 'LSASS 可访问', 'SAM 可读', '日志有明文口令'],
  impact: '直接拿到可用凭证→11.6 横向移动；云 AK/SK 泄露→云资源接管；为 11.7 持久化提供长期访问。',
  verify: [
    '枚举凭据位置（演示样例，授权环境）：配置文件、浏览器、Git、SSH、LSASS、SAM、日志。',
    '判断主机权限是否足以读取（LSASS 需高权限+LSA 保护状态）。',
    '无害验证（拿到凭据后证明「可用」，不做未授权登录）。',
  ],
  protect: {
    root: '凭据集中管理（Vault/KMS，联动密码学与随机数主题 key-management）；不在磁盘明文存储。',
    harden: '启用 LSA 保护；限制本地管理员数量；定期轮换（联动 key-management）。',
    fallback: '监控异常凭据访问（LSASS 访问告警）。',
  },
  mistakes: [
    '只防网络不防主机（凭据在主机上，网络防护无用）。',
    '与 8.1 硬编码/10.2 密钥管理混淆（那些讲「怎么存错」，本条讲「怎么被偷」）。',
    '忽略 Git 历史和日志这种「非标准位置」。',
  ],
  terms: ['credential-theft', 'hardcoded-secret', 'key-management'],
  relatedTerms: ['hardcoded-secret', 'key-management', 'lateral-movement', 'persistence'],
  pinyin: { full: 'ping ju qie qu', joined: 'pingjuqiequ', initial: 'pjqq' },
  related: ['hardcoded-secret', 'key-management', 'lateral-movement'],
  caseDemo: {
    material:
      '场景（演示样例，主机已拿到普通用户权限，授权测试环境）：\n服务端逻辑（演示样例）：\n  应用配置 /opt/app/.env 含 DB_PASSWORD=secret123（演示样例，虚构）\n  该文件权限 644 → 普通用户可读\n\n攻击步骤：\n1. 枚举凭据位置：ls -la /opt/app/.env、浏览器配置、~/.ssh/、日志\n2. cat /opt/app/.env → DB_PASSWORD=secret123（演示样例）\n3. 用该口令连数据库（演示样例，无害验证）→ 证明凭据可用\n4. 内存型变体：更高权限下抓 LSASS（演示样例，不展开工具细节）\n\n逻辑链自查（硬标准：字段名与凭据字面逐字符对上）：\n输入（可读的 .env 文件）\n→ 机制（凭据明文存在配置文件里且权限过宽——任何人能读）\n→ 结果（拿到可用口令）✔\n逐字符核对：字段名 DB_PASSWORD 逐字符（大小写/下划线，写错字段名则取不到值）✔\n           凭据值 secret123 逐字符（演示样例虚构值）✔\n           LSASS 变体：需更高权限 + LSA 保护未开——两个前提逐字符核对（whoami /priv）✔',
    language: 'plaintext',
    note: '材料为演示样例，口令与路径为虚构，非现场运行、非真实系统（仅限授权测试环境，无害验证）。修法对照：凭据进 Vault（文件里无明文）+ 收紧文件权限 + LSA 保护。',
    source: 'demo',
  },
  guide: {
    why: '盯「凭据散在哪」。偷凭据比打洞快——配置文件/浏览器/Git/SSH/内存/SAM/日志都能出 credential。与 8.1/10.2 分工：那边讲「凭证怎么存错」，这边讲「存错了怎么被偷」。',
    how: '① 七类位置枚举；② 权限能否读取；③ 无害验证可用性；④ 修复按「Vault+不落明文+LSA 保护+轮换+监控」五件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1105', summary: '凭据保护指引（成因：凭据散落明文存储；教训：Vault+LSA 保护+轮换）', lesson: 'Vault + LSA 保护 + 轮换', source: 'Microsoft Credential Guard 文档 / OWASP', credibility: '权威' },
  ],
};

const lateralMovement: InteractiveEntry = {
  id: 'lateral-movement',
  kind: 'vuln',
  chapter: 11,
  title: '横向移动',
  hazard: 5,
  difficulty: 'intermediate',
  scene: ['系统'],
  aliases: ['横向移动', '内网横向', 'Lateral Movement', '内网渗透'],
  oneLiner:
    '用偷来的口令哈希或票据，从一台主机跳到内网其他主机——不破解口令，直接「拿证通关」。',
  cause:
    '为什么哈希能当口令用：Windows 的 NTLM 认证在很多场景直接用口令哈希做凭据（Pass-the-Hash）——攻击者拿到哈希不用解出明文就能认证；Kerberos 票据同理（Pass-the-Ticket）。为什么口令复用是帮凶：一台机的本地管理员口令和别的机一样，偷到一处就能到处试——LAPS（本地管理员密码随机化）就是堵这个。',
  where: 'Pass-the-Hash、Pass-the-Ticket（Kerberoasting、AS-REP Roasting）；RDP 复用口令；SMB/WMI/WinRM 远程执行；PsExec；计划任务远程创建；SSH 密钥复用。',
  kinds: [
    { name: '哈希/票据复用', plain: '拿证通关', signal: 'PtH、PtT、Kerberoasting、AS-REP Roasting（后两者是获取凭据的 Kerberos 手段，按「拿到即可复用作横向」归入）' },
    { name: '远程执行', plain: '直接在别处跑命令', signal: 'SMB/WMI/WinRM/PsExec/计划任务' },
    { name: '口令/密钥复用', plain: '一处偷到处用', signal: 'RDP 复用口令、SSH key 复用' },
  ],
  signals: ['拿到哈希/票据', '内网主机开放远程管理端口', '同账号多地登录', '非工作时间异常登录'],
  impact: '全网扩散（一台失守变全网失守）；拿到域控（横向的终点）；为 11.7 持久化铺路。',
  verify: [
    '清点已拿凭据（联动 11.5）与内网可达主机（演示样例，授权环境）。',
    '判断凭据可否复用（哈希/票据/口令/密钥）。',
    '无害验证（如列出远程主机信息，不做破坏性操作）。',
  ],
  protect: {
    root: '禁止口令复用；启用 LAPS（本地管理员随机口令）；特权访问工作站（PAW）。',
    harden: '最小化横向可达性（微分段）；限制 NTLM。',
    fallback: '监控异常登录（同一账号多地登录、非工作时间）。',
  },
  mistakes: [
    '只防边界不防内网（横向发生在内网）。',
    '与认证主题会话令牌混淆（会话是应用凭证，本条是主机账号/票据）。',
    '忽略本地管理员口令复用（LAPS 要覆盖）。',
  ],
  terms: ['lateral-movement', 'credential-theft', 'authentication'],
  relatedTerms: ['credential-theft', 'persistence', 'authentication'],
  pinyin: { full: 'heng xiang yi dong', joined: 'hengxiangyidong', initial: 'hxyd' },
  related: ['credential-theft', 'persistence', 'authentication'],
  caseDemo: {
    material:
      '场景（演示样例，已拿到主机 A 的本地管理员哈希，授权测试环境）：\n服务端逻辑（演示样例）：\n  主机 A 与主机 B 使用相同的本地管理员口令（演示样例：未启 LAPS）\n  → 两边 NTLM 哈希相同\n\n攻击步骤：\n1. 从主机 A 抓本地管理员哈希（联动 11.5，演示样例）：\n   Administrator:500:aad3b435b51404eeaad3b435b51404ee:<hash>\n2. Pass-the-Hash：用该哈希向主机 B 认证（演示样例，不展开工具）\n   → 认证通过（哈希相同 = 口令相同）\n3. 在主机 B 上执行无害命令（whoami）→ 横向成功\n\n逻辑链自查（硬标准：哈希与账号字段逐字符对上）：\n输入（主机 A 的 Administrator 哈希 + 主机 B 可达）\n→ 机制（口令复用导致两边哈希相同；NTLM 用哈希认证——不需明文）\n→ 结果（用哈希认证到主机 B）✔\n逐字符核对：用户名 Administrator:500 的 RID 500 逐字符（内置管理员 RID 固定为 500）✔\n           哈希值与主机 B 上管理员哈希逐字符一致——若不启用 LAPS 则相同 ✔\n           （启用 LAPS 后各主机管理员口令随机 → 哈希不同 → 第 2 步不成立）✔',
    language: 'plaintext',
    note: '材料为演示样例，哈希与主机为虚构，非现场运行、非真实系统（仅限授权测试环境，无害验证）。修法对照：LAPS（哈希不再相同）+ 微分段（主机 B 不可达）+ 禁口令复用。',
    source: 'demo',
  },
  guide: {
    why: '盯「凭据能不能当通行证」。横向不用打洞——拿证通关（哈希/票据复用）。口令复用让一处失守变全网失守，LAPS 让每台机的钥匙都不同。',
    how: '① 凭据清点（联动 11.5）；② 复用面判断；③ 无害验证；④ 修复按「禁复用+LAPS+微分段+限 NTLM+PAW」五件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1106', summary: '横向移动防护指引（成因：口令复用/哈希复用/NTLM；教训：LAPS+微分段+PAW）', lesson: 'LAPS + 微分段 + PAW', source: 'Microsoft 横向移动防护指南 / MITRE ATT&CK', credibility: '权威' },
  ],
};

const persistence: InteractiveEntry = {
  id: 'persistence',
  kind: 'vuln',
  chapter: 11,
  title: '持久化',
  hazard: 4,
  difficulty: 'intermediate',
  scene: ['系统'],
  aliases: ['持久化', '后门驻留', 'Persistence', '权限维持'],
  oneLiner:
    '在系统里留下开机自启、计划任务、SSH key 或 WebShell——重启、改密码都甩不掉，攻击者赖着不走。',
  cause:
    '为什么改密码甩不掉：持久化机制（服务、计划任务、SSH 公钥、WMI 订阅）是独立于口令的自动触发点——系统重启或被访问时自动执行攻击者的代码，跟口令改没改无关。攻击链最后一步：拿到权限（11.3/11.4）→偷凭据（11.5）→横向（11.6）→留后路（本条）。',
  where: '启动项、服务、计划任务、WMI 事件订阅、SSH authorized_keys、Web 目录 WebShell、Cron、LD_PRELOAD、注册表 Run 键、浏览器扩展。',
  kinds: [
    { name: '自启型', plain: '开机就跑', signal: '启动项/服务/Run 键/cron/@reboot' },
    { name: '触发型', plain: '满足条件就跑', signal: 'WMI 事件订阅/计划任务' },
    { name: '凭据型', plain: '留把钥匙', signal: 'SSH authorized_keys/新增账号' },
    { name: 'Web 型', plain: '藏在站点目录', signal: 'WebShell' },
    { name: '库劫持型', plain: '借系统加载', signal: 'LD_PRELOAD' },
  ],
  signals: ['陌生启动项/服务/计划任务', 'authorized_keys 多出公钥', 'Web 目录出现陌生脚本', '注册表 Run 键异常', 'WMI 事件订阅'],
  impact: '长期驻留（重启/改密码均无效）；攻击者随时回访；为潜伏与二次攻击提供落脚点。',
  verify: [
    '基线比对（演示样例，授权环境）：启动项/服务/计划任务/cron/Run 键与已知基线比对。',
    '检查 authorized_keys、Web 目录陌生文件、WMI 订阅、LD_PRELOAD。',
    '无害验证（确认机制存在，不触发恶意行为）。',
  ],
  protect: {
    root: '文件完整性监控（FIM）；启动项与服务基线比对；只允许签名二进制。',
    harden: 'EDR 行为检测；定期排查异常账号与密钥。',
    fallback: '新服务/计划任务创建告警。',
  },
  mistakes: [
    '只杀进程不清持久化（重启后回来）。',
    '只查启动项不查 WMI 订阅/SSH key（藏在非标准位置）。',
    '与认证主题会话令牌混淆（会话会过期，持久化不会）。',
  ],
  terms: ['persistence', 'lateral-movement', 'credential-theft', 'os-privesc'],
  relatedTerms: ['lateral-movement', 'os-privesc'],
  pinyin: { full: 'chi jiu hua', joined: 'chijiuhua', initial: 'cjh' },
  related: ['lateral-movement', 'credential-theft', 'os-privesc'],
  caseDemo: {
    material:
      '场景（演示样例，Linux 主机，授权测试环境）：\n服务端逻辑（演示样例）：\n  攻击者写入 /etc/cron.d/heartbeat（演示样例，无害标记）：\n  * * * * * root /tmp/marker.sh\n\n攻击步骤：\n1. 写入 cron 条目（演示样例，权限已取得）：\n   * * * * * root /tmp/marker.sh   ← 每分钟以 root 执行一次\n2. 等待一分钟 → marker.sh 生成标记文件（无害验证）\n3. 改 root 密码、重启 → cron 条目仍在 → 标记文件继续生成（甩不掉）\n\n逻辑链自查（硬标准：cron 字段与执行主体逐字符对上）：\n输入（cron 条目 * * * * * root /tmp/marker.sh）\n→ 机制（cron 每分钟以指定用户 root 执行命令——独立于口令的自动触发点）\n→ 结果（改密码/重启后仍执行 = 持久化成立）✔\n逐字符核对：cron 五段 * * * * * 逐字符（分/时/日/月/周；写成四段则 cron 不生效）✔\n           root 执行主体逐字符（决定以谁的身份运行；写成 user 则无 root 效果）✔\n           脚本路径 /tmp/marker.sh 逐字符（路径错则找不到脚本，构造不成立）✔',
    language: 'plaintext',
    note: '材料为演示样例，路径与脚本为虚构，非现场运行、非真实系统（仅限授权测试环境，无害验证）。修法对照：FIM 监控 /etc/cron.d 变更（第 1 步即告警）+ 基线比对（多出条目被发现）+ 只允许签名脚本。',
    source: 'demo',
  },
  guide: {
    why: '盯「重启后还在吗」。持久化是独立于口令的自动触发点——服务/计划任务/SSH key/WMI 订阅不随密码修改失效。它是攻击链最后一步，也是清理时最容易漏的一步（杀进程≠清持久化）。',
    how: '① 九类位置基线比对；② FIM 监控；③ 无害验证；④ 修复按「FIM+基线+签名二进制+EDR+账号密钥排查」五件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1107', summary: '持久化检测与防护指引（成因：独立自动触发点；教训：FIM+基线比对+EDR）', lesson: 'FIM + 基线比对 + EDR', source: 'MITRE ATT&CK Persistence 战术 / CIS 基线', credibility: '权威' },
  ],
};

export const ch11Entries: LearningEntry[] = [
  bufferOverflow,
  formatString,
  osPrivesc,
  windowsPrivesc,
  credentialTheft,
  lateralMovement,
  persistence,
];

export default ch11Entries;
