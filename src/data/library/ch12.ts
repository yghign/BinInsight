/**
 * 网络与传输 —— 7 条。内容取自 docs/21。
 * 7 条全为形态 B 知识卡 + 案例演示 + 指导（本主题无低档条目，故无 3 题自测）：
 * 中 6（mitm/session-hijack/layer2-attack/wireless-security/dos/service-exposure）+ 高 1（route-hijack）。
 * templateId：TPL-CHAIN×7（劫持类 / 压力与暴露类两类理由）。
 * 所有示例均为「演示样例」，抓包/欺骗/压测验证仅限授权测试环境、不针对未授权网络。
 *
 * 术语四档标注（复用引用批次）：tls-misconfig = 复用，密码学与随机数主题批次；
 * session/session-fixation/rate-limiting = 复用，认证与会话主题批次；redos = 复用，服务端请求与数据解析主题批次；
 * default-credentials = 复用，信息泄露与配置主题批次；forced-browsing = 复用，访问控制与授权主题批次。
 */

import type { LearningEntry, InteractiveEntry } from './types';

const mitm: InteractiveEntry = {
  id: 'mitm',
  kind: 'vuln',
  chapter: 12,
  title: '嗅探与中间人（MITM）',
  hazard: 5,
  difficulty: 'intermediate',
  scene: ['网络'],
  aliases: ['中间人攻击', 'MITM', '嗅探', '链路劫持', 'ARP 欺骗'],
  oneLiner:
    '攻击者把自己插到你和服务器之间的链路上时，你看到的地址、拿到的证书、走的路由都可能由他说了算——加密是唯一的分界线。',
  cause:
    '底层协议没有身份认证：ARP 应答谁都能发（把网关 MAC 指给攻击者）、DNS 应答谁先到谁算数、DHCP 谁先给地址谁是网关。为什么改 ARP 就能看全流量：局域网内主机靠 ARP 表把「IP→MAC」对上，攻击者伪造 ARP 响应说自己才是网关，受害者的出网流量就先送到攻击者再转出去——攻击者成了路上的中转站。为什么 SSL 剥离要用户配合：它把 HTTPS 链接降成 HTTP（用户不输域名、只点链接或输 IP 时才可能中招）；若站点强制 HSTS，浏览器会拒绝降级——所以剥离的前提是用户没被强制。',
  where: '公共 WiFi/酒店/机场热点；同网段的办公网/宿舍网；未启用 DAI 的交换网络；未强制 HSTS 的站点；门户认证/重定向页。',
  kinds: [
    { name: 'ARP 欺骗', plain: '冒充网关抢流量', signal: '同网段 ARP 表异常、流量绕行' },
    { name: 'DNS 欺骗', plain: '抢答假 IP', signal: '解析结果与预期不符' },
    { name: 'DHCP 欺骗', plain: '冒充发地址的人', signal: '网关/DNS 被换成攻击者' },
    { name: 'SSL 剥离', plain: '把 HTTPS 降成 HTTP', signal: '访问被降级、证书告警被绕过' },
    { name: '恶意热点', plain: '同名 WiFi', signal: '同名 SSID、强制门户劫持' },
  ],
  signals: ['同网段出现重复 ARP 应答', '访问站点被降级到 HTTP', '同名 WiFi 且信号异常强', '连上热点后被要求「先认证」并跳转'],
  impact: '凭据窃取；会话劫持（联动 12.2）；流量篡改、植入恶意内容；内网横向的起点（联动系统与主机主题的横向移动）。',
  verify: [
    '确认链路位置（是否同网段/同一热点）（演示样例，仅限授权测试环境）。',
    '观察是否可被动看到明文流量；测 HTTPS 是否可被降级（授权环境自建站点）。',
    '对照站点是否强制 HSTS（响应头/浏览器预载）。',
  ],
  protect: {
    root: '全站 HTTPS + HSTS + 严格证书校验（与 10.6 联动）；敏感业务不上公共 WiFi，或走 VPN。',
    harden: '动态 ARP 检测（DAI）+ 端口安全；DNSSEC / DoH；802.1X 接入认证。',
    fallback: '异常 ARP/DNS 行为告警；证书告警不放过。',
  },
  mistakes: [
    '以为「有 HTTPS 就安全」——证书告警被点「继续」时（或应用关校验时）照样中招（联动 13.4）。',
    '假设「全站强制 HSTS」还成立——剥离的前提是用户没被强制，别把前提当结论。',
    '只在应用层做防护，不管同网段链路（ARP 层根本不经应用）。',
    '公共 WiFi 处理敏感业务（VPN 也不一定全程）。',
  ],
  terms: ['mitm', 'tls-misconfig'],
  relatedTerms: ['tls-misconfig'],
  pinyin: { full: 'xiu tan yu zhong jian ren', joined: 'xiutanyuzhongjianren', initial: 'xtyzjr' },
  related: ['tls-misconfig', 'session-hijack', 'layer2-attack'],
  caseDemo: {
    material:
      '场景（演示样例，授权测试环境，同一局域网段）：\n受害者主机 H 要访问 http://example.com（注意：HTTP，非 HTTPS）\n网关 G 的 IP 是 192.168.1.1（演示样例，虚构网段）\n\n攻击步骤：\n1. 攻击者 A 在授权实验网内伪造 ARP 响应（演示样例）：\n   "192.168.1.1 的 MAC 是 <A 的 MAC>"  → 广播给 H\n2. H 的 ARP 表被更新：出网流量先发给 A（A 成了中转站）\n3. H 访问 http://example.com/login 并提交表单\n   → A 在转发路径上读到明文表单（演示样例，无害测试账号）\n4. 若目标是 HTTPS 站点：A 尝试把链接降级为 HTTP（SSL 剥离）——\n   前提：用户点的是 http 链接或站点未强制 HSTS\n\n逻辑链自查（硬标准：核到链路机制结构层，不只核字段名）：\n输入（伪造的 ARP 响应：把网关 IP 映射到 A 的 MAC）\n→ 机制（ARP 无身份认证——谁发的应答都收；H 把「网关的 MAC」改成 A 的，于是所有出网帧的下一跳变成 A，A 转发即可看全流量）\n→ 结果（明文 HTTP 流量经过 A，凭证可见）✔\n逐字符核对：伪造应答里的 IP 192.168.1.1 与 H 的 ARP 表中网关项逐字符一致（写错一位则 H 不更新 ARP 表，第 2 步不成立）✔\n   A 的 MAC 与 H 表中该 IP 对应 MAC 的替换关系逐字符对应 ✔\n   前提核对（机制层）：目标必须是 HTTP，或 HTTPS 且用户未走 HSTS——若 HSTS 生效，第 4 步降级被浏览器拒绝（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，网段/MAC/站点均为虚构，非现场运行、非真实系统（仅限授权测试环境，不针对任何真实网络）。修法对照：HSTS（第 4 步降级被拒）+ 动态 ARP 检测（第 1 步伪造应答被丢弃）+ 敏感业务走 VPN。',
    source: 'demo',
  },
  guide: {
    why: '盯「流量走的路有没有别人」。ARP/DNS/DHCP 这些「老协议」没有身份认证，谁在路上谁就能改地址、抢应答、降协议。加密是唯一的分界线：HTTPS 且证书校验严格→读到的是密文；HTTPS 但关校验→读到密文也拦不住中间人冒充（联动 13.4）。',
    how: '① 确认链路位置与是否明文；② 测 HSTS/证书校验是否到位；③ 评估凭据暴露面；④ 修复按「HTTPS+HSTS 严格校验 / DAI+802.1X / VPN 兜底」三层。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1201', summary: '中间人攻击防护基线（成因：ARP/DNS/DHCP 无认证 + 明文传输；教训：HTTPS+HSTS+DAI+802.1X）', lesson: 'HTTPS+HSTS+DAI+802.1X', source: 'OWASP 传输层防护 / NIST 网络加固指引', credibility: '权威' },
  ],
};

const sessionHijack: InteractiveEntry = {
  id: 'session-hijack',
  kind: 'vuln',
  chapter: 12,
  title: '会话劫持与 TCP 层攻击',
  hazard: 3,
  difficulty: 'intermediate',
  scene: ['网络'],
  aliases: ['会话劫持', 'Cookie 侧录', 'TCP 会话劫持', '会话侧录'],
  oneLiner:
    '会话凭证在明文链路上被侧录走、或被 TCP 层注入劫走时，攻击者不用知道密码就能顶着你的身份把事办完。',
  cause:
    '会话凭证（Cookie）在明文 HTTP 上传；或 Cookie 没设 Secure/HttpOnly（脚本可读、HTTP 也发）；TCP 层历史手法（序列号预测）现代系统已随机化、基本不可行，RST 注入与侧录才是现实路径。为什么侧录就等于劫持：服务端认的是 Cookie 而不是「你这个人」——谁握着有效 Cookie，谁就是「你」。',
  where: '明文 HTTP 站点；同网段/公共 WiFi（联动 12.1）；未设 Secure/HttpOnly 的 Cookie；无 TLS 的内部接口。',
  kinds: [
    { name: 'Cookie 侧录', plain: '在明文链路读走 Cookie', signal: 'HTTP 请求里带会话 Cookie' },
    { name: 'RST 注入', plain: '掐断连接插入自己', signal: '连接异常中断后出现新会话' },
    { name: '序列号预测', plain: '猜 TCP 序号（现代基本不可行）', signal: '工具报告预测成功（罕见）' },
  ],
  signals: ['会话 Cookie 出现在明文请求中', 'Cookie 缺 Secure/HttpOnly', '连接被异常重置', '同一 Cookie 在不同来源 IP 先后使用'],
  impact: '冒用会话（无需口令）；越权操作；横向到其他系统（凭证复用）。',
  verify: [
    '确认站点是否明文传输会话 Cookie（演示样例，授权环境）。',
    '检查 Cookie 属性（Secure/HttpOnly/SameSite）。',
    '在授权环境侧录并复放（无害验证：只读操作）。',
  ],
  protect: {
    root: 'TLS 全链路（会话 Cookie 只在 HTTPS 上走）。',
    harden: 'Cookie Secure + HttpOnly；会话绑定（IP/设备指纹，谨慎用以免误伤）；短会话生命周期（与 3.2 联动）。',
    fallback: '异常会话来源告警（同一 Cookie 多地使用）。',
  },
  mistakes: [
    '只防会话固定（3.2）不管传输（明文链路照样泄露）。',
    'Cookie 设了 HttpOnly 但没设 Secure（HTTP 也发、链路可读）。',
    '以为「序列号预测还能打」（现代系统已随机化，别把过时手法当主线）。',
    '会话绑定做得过严（误伤正常用户），要权衡。',
  ],
  terms: ['session-hijack', 'session', 'session-fixation', 'mitm'],
  relatedTerms: ['session', 'session-fixation', 'mitm'],
  pinyin: { full: 'hui hua jie chi', joined: 'huihuajiechi', initial: 'hhjc' },
  related: ['session', 'session-fixation', 'mitm'],
  caseDemo: {
    material:
      '场景（演示样例，授权测试环境，明文 HTTP 站点）：\n受害者 H 登录 http://shop.example.com（演示样例）\n响应 Set-Cookie: SESSID=abc123（演示样例虚构令牌，未设 Secure/HttpOnly）\nH 后续请求带 Cookie: SESSID=abc123\n\n攻击步骤：\n1. 攻击者 A 与 H 同网段（已通过 12.1 的 ARP 欺骗成为中转站）\n2. H 发 HTTP 请求 → A 在转发路径上读到 Cookie: SESSID=abc123\n3. A 用自己的浏览器带上 SESSID=abc123 访问 → 服务端认为「还是 H」（演示样例，只做只读验证）\n4. 若 Cookie 设了 Secure：HTTP 请求不带它（第 2 步拿不到）；若设了 HttpOnly：脚本读不到（防 XSS 侧）\n\n逻辑链自查（硬标准：核到凭证流转机制结构层）：\n输入（明文 HTTP 请求中的 Cookie: SESSID=abc123）\n→ 机制（会话凭证是服务端唯一认的身份凭据；明文链路可被侧录；拿到 SESSID 即等价于拿到「已登录状态」）\n→ 结果（A 复用该 Cookie 即可冒用会话）✔\n逐字符核对：Cookie 名 SESSID 与服务端 Set-Cookie 里的名逐字符一致（写错名则服务端不认，第 3 步不成立）✔\n   令牌值 abc123 逐字符一致（差一位即无效会话）✔\n   前提核对（机制层）：链路是 HTTP 且 Cookie 无 Secure——若全站 HTTPS+Secure，第 2 步在明文段拿不到 Cookie（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，站点/令牌为虚构，非现场运行、非真实系统（仅限授权测试环境，仅做只读验证）。修法对照：TLS 全链路（第 2 步读到的是密文）+ Cookie Secure+HttpOnly（第 2/4 步拿不到）+ 短会话生命周期。',
    source: 'demo',
  },
  guide: {
    why: '盯「会话凭证走的路」。服务端认 Cookie 不认人——谁握着有效 Cookie 谁就是「你」。所以本条的防线不在会话机制（3.2 已讲），而在「凭证别在明文路上裸奔」。',
    how: '① 看站点是否明文传 Cookie；② 看 Cookie 三个属性；③ 授权环境侧录复放（只读）；④ 修复按「TLS 全链路 + Secure/HttpOnly + 短生命周期」三件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1202', summary: '会话凭证传输防护（成因：明文链路传 Cookie + 缺 Secure/HttpOnly；教训：TLS 全链路 + Secure/HttpOnly + 短会话）', lesson: 'TLS 全链路 + Secure/HttpOnly + 短会话', source: 'OWASP 会话管理防护', credibility: '权威' },
  ],
};

const layer2Attack: InteractiveEntry = {
  id: 'layer2-attack',
  kind: 'vuln',
  chapter: 12,
  title: '二层攻击',
  hazard: 3,
  difficulty: 'intermediate',
  scene: ['网络'],
  aliases: ['二层攻击', 'VLAN 跳跃', 'STP 劫持', 'LLMNR 投毒'],
  oneLiner:
    '交换机与二层协议默认「同一网段里都是自己人」——VLAN 能跳、生成树根能被抢、CAM 表能被灌满、名字解析能被投毒。',
  cause:
    '二层没有天然隔离：VLAN 靠标签区分（双重封装可穿）、STP 靠选根（谁优先级高谁是根）、CAM 表容量有限（灌满就泛洪）、LLMNR/NBT-NS 是「谁先答谁算」的名字解析。为什么 LLMNR 投毒能抓 NTLM 哈希：Windows 解析不到主机名时会广播 LLMNR 询问，攻击者抢先应答「我就是」，受害者就把认证请求（含 NTLM 哈希）发过来（联动系统与主机主题的凭据窃取与横向）。',
  where: '未启用端口安全的接入交换机；未开 BPDU Guard 的边缘端口；默认开 LLMNR/NBT-NS 的 Windows 内网；WPAD 自动代理发现。',
  kinds: [
    { name: 'VLAN 跳跃', plain: '跨到别的 VLAN', signal: '双重封装/交换机欺骗（授权实验）' },
    { name: 'STP 根桥劫持', plain: '抢生成树根', signal: '网络拓扑异常收敛' },
    { name: 'MAC 泛洪', plain: '灌满 CAM 表', signal: '交换机退化为集线器（全段泛洪）' },
    { name: 'LLMNR/NBT-NS 投毒', plain: '抢答名字解析', signal: '内网出现伪造应答、抓到 NTLM 哈希' },
    { name: 'WPAD 劫持', plain: '冒充代理自动配置', signal: '代理配置被指向攻击者' },
  ],
  signals: ['交换机端口未做端口安全', 'BPDU 帧出现在接入端口', '内网 LLMNR 应答异常', 'WPAD 解析到非预期主机'],
  impact: '跨网段访问（VLAN 隔离失效）；全段流量被嗅探（MAC 泛洪→泛洪到攻击者端口）；NTLM 哈希被抓（联动 11.5/11.6）；代理被劫持。',
  verify: [
    '检查交换机端口安全/BPDU Guard/DHCP Snooping 配置（演示样例，授权环境）。',
    '检查内网 LLMNR/NBT-NS 是否开启；WPAD 是否可用。',
    '授权实验环境构造验证（不做真实渗透）。',
  ],
  protect: {
    root: '关闭未使用端口；端口安全（MAC 数量限制）；禁用 LLMNR/NBT-NS。',
    harden: 'BPDU Guard / Root Guard；DHCP Snooping；动态 ARP 检测（与 12.1 联动）。',
    fallback: '二层异常告警（拓扑突变、CAM 表异常）。',
  },
  mistakes: [
    '以为「划分了 VLAN 就隔离了」（跳 VLAN 的手法存在）。',
    '内网留着 LLMNR/NBT-NS（顺手抓哈希的经典入口）。',
    '只做端口安全不做 BPDU Guard（根桥仍可被抢）。',
  ],
  terms: ['layer2-attack', 'mitm'],
  relatedTerms: ['mitm'],
  pinyin: { full: 'er ceng gong ji', joined: 'ercenggongji', initial: 'ecgj' },
  related: ['mitm', 'session-hijack'],
  caseDemo: {
    material:
      '场景（演示样例，授权测试环境，企业内网）：\n受害者 Windows 主机 H 解析 \\\\fileserver（演示样例，虚构主机名）失败时\n会广播 LLMNR 询问「谁是 fileserver」\n\n攻击步骤：\n1. 攻击者 A 在内网监听 LLMNR 询问（演示样例，授权实验网）\n2. H 广播询问 → A 抢先应答「我就是 fileserver，我的 IP 是 10.0.0.66」\n3. H 把认证请求发给 A（NTLM 认证，演示样例，只做观察不做破解）\n4. A 获得 NTLM 哈希 → 可用于横向（联动 11.6）\n\n逻辑链自查（硬标准：核到名字解析机制结构层）：\n输入（伪造的 LLMNR 应答：fileserver → 10.0.0.66）\n→ 机制（LLMNR 无认证，谁先应答谁算数；H 解析不到时退化为广播询问，攻击者抢先答即成为「文件服务器」——H 主动把认证请求送过来）\n→ 结果（拿到 NTLM 认证材料）✔\n逐字符核对：应答中的主机名 fileserver 与 H 询问的主机名逐字符一致（差一个字符 H 不认，第 3 步不成立）✔\n   应答 IP 10.0.0.66 与 A 实际地址逐字符一致（否则连不上）✔\n   前提核对（机制层）：H 必须先「解析失败」才广播 LLMNR——若内网禁用 LLMNR 且 DNS 正常工作，第 2 步无询问可抢（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，主机名/IP 为虚构，非现场运行、非真实系统（仅限授权测试环境，只做观察）。修法对照：禁用 LLMNR/NBT-NS（第 2 步无询问可抢）+ 端口安全/BPDU Guard（限制接入）+ WPAD 显式配置。',
    source: 'demo',
  },
  guide: {
    why: '盯「二层的信任假设」。交换机以为「同段都是自己人」、STP 以为「没人抢根」、LLMNR 以为「问的人可信」——这三条假设都写在协议里，不是写在配置里，只能靠加固配置去补。',
    how: '① 端口安全/BPDU Guard/DHCP Snooping；② LLMNR/NBT-NS/WPAD 状态；③ 授权实验网验证；④ 修复按「关端口+端口安全+禁 LLMNR+DAI」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1203', summary: '二层网络加固基线（成因：VLAN/STP/CAM/名字解析的信任假设；教训：端口安全+BPDU Guard+禁 LLMNR+DAI）', lesson: '端口安全+BPDU Guard+禁 LLMNR+DAI', source: 'CIS 网络设备基线 / NIST 网络加固指引', credibility: '权威' },
  ],
};

const wirelessSecurity: InteractiveEntry = {
  id: 'wireless-security',
  kind: 'vuln',
  chapter: 12,
  title: '无线安全',
  hazard: 4,
  difficulty: 'intermediate',
  scene: ['网络'],
  aliases: ['无线安全', 'WiFi 安全', 'WPA 破解', '恶意热点'],
  oneLiner:
    '无线把「物理接入」变成了「谁信号强谁进来」——WEP 秒破、弱 PSK 可离线爆破、WPS 可暴力、同名热点可冒充，而企业级如果 AP 证书不校验，伪造热点就能骗走凭据。',
  cause:
    '无线认证的历史包袱与配置缺省：WEP 加密已被破解；WPA/WPA2-PSK 的握手包可离线爆破（口令弱就破）；WPS PIN 位数少可暴力；Deauth 可强制掉线以捕获握手包；企业级 802.1X 若客户端不校验 AP 证书，伪造 AP 就能收走凭据。为什么弱口令能离线破：握手包包含认证过程的材料，攻击者可离网反复试口令——不需要连着 AP 也能破，弱口令等于明文。',
  where: '仍用 WEP 的老设备；WPA2-PSK 弱口令的办公/门店 WiFi；开启 WPS 的路由器；企业级 802.1X 未固定 CA 的终端；同名 SSID 的公共区域。',
  kinds: [
    { name: 'WEP', plain: '老加密已破', signal: '加密类型显示 WEP' },
    { name: 'WPA/WPA2-PSK 弱口令', plain: '握手包可离线爆', signal: '抓到握手包 + 字典命中' },
    { name: 'WPS PIN', plain: '8 位可暴力', signal: 'WPS 开启' },
    { name: 'Evil Twin', plain: '同名热点', signal: '同名 SSID、证书不符' },
    { name: 'Deauth', plain: '强制掉线', signal: '客户端频繁掉线（抓握手包前置）' },
  ],
  signals: ['加密类型为 WEP', 'WPS 开启', '抓到握手包可离线尝试', '同名 SSID 出现且证书与预期不符', '客户端被强制断连'],
  impact: '入网（成为内网一员，联动 12.3）；中间人（Evil Twin，联动 12.1）；凭据被窃（企业级证书不校验）；后续横向。',
  verify: [
    '检查加密类型与 WPS 状态（演示样例，仅限自有/授权无线环境）。',
    '企业级：检查客户端是否校验证书（自建测试 AP）。',
    '授权实验环境做握手包捕获与离线尝试（不影响他人网络）。',
  ],
  protect: {
    root: 'WPA3 或 WPA2-Enterprise + 严格证书校验；强口令；关闭 WPS。',
    harden: '启用 802.11w（管理帧保护，抗 Deauth）；无线入侵检测；访客网络隔离。',
    fallback: '同名 SSID/异常 AP 告警；弱口令定期排查。',
  },
  mistakes: [
    '用 WPA2-PSK + 弱口令（握手包离线爆破解掉只是时间问题）。',
    '企业级 802.1X「能连上就算配好了」——不校验 AP 证书就是给 Evil Twin 开门。',
    '留着 WPS（图方便，8 位 PIN 可暴）。',
    '访客网络与办公网不隔离（访客变内网入口）。',
  ],
  terms: ['wireless-security', 'mitm', 'layer2-attack'],
  relatedTerms: ['mitm', 'layer2-attack', 'tls-misconfig'],
  pinyin: { full: 'wu xian an quan', joined: 'wuxiananquan', initial: 'wxaq' },
  related: ['mitm', 'layer2-attack', 'tls-misconfig'],
  caseDemo: {
    material:
      '场景（演示样例，自有/授权无线环境）：\n企业 WiFi 用 WPA2-Enterprise（802.1X），但客户端配置为\n「不校验服务器证书」（演示样例，虚构配置）\nSSID：CorpWiFi（演示样例）\n\n攻击步骤：\n1. 攻击者搭建同名伪造 AP（SSID: CorpWiFi，演示样例，授权实验环境）\n2. 员工设备自动连上（同名 SSID + 客户端不校验证书 → 认不出是假的）\n3. 伪造 AP 要求 802.1X 认证 → 员工设备把凭据交给伪造 AP（演示样例，只观察不采集真实凭据）\n4. 若客户端固定了 CA 且校验证书：第 2 步握手就失败（真 AP 的证书伪造不出来）\n\n逻辑链自查（硬标准：核到 802.1X 认证机制结构层）：\n输入（同名 SSID 的伪造 AP）\n→ 机制（客户端按 SSID 自动选网；企业级认证若「不校验证书」，就无法区分「真 AP」与「冒充者」——认证材料交给谁由 SSID 决定）\n→ 结果（设备连上伪造 AP，凭据被收）✔\n逐字符核对：伪造 AP 的 SSID CorpWiFi 与目标 SSID 逐字符一致（差一个字符设备不自动连，第 2 步不成立）✔\n   客户端证书校验开关 = 关闭 这一前提逐字符核对（配置项）✔\n   前提核对（机制层）：若开启「校验服务器证书 + 固定 CA」，第 2 步握手失败——伪造 AP 拿不到可信证书（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，SSID/配置为虚构，非现场运行、非真实系统（仅限自有或授权无线环境，不针对他人网络）。修法对照：客户端严格校验证书 + 固定 CA（第 2 步失败）+ WPA3/强口令 + 关 WPS + 802.11w。',
    source: 'demo',
  },
  guide: {
    why: '盯「接入这一关怎么认证」。无线没有网线可拔——认证就是唯一的门。PSK 弱口令可离线爆（握手包拿走慢慢试），企业级则要看「客户端认不认 AP 的证书」——不认就等着被同名热点接走。',
    how: '① 加密类型/WPS/口令强度；② 企业级证书校验与 CA 固定；③ 授权环境验证；④ 修复按「WPA3/Enterprise+证书校验+关 WPS+802.11w」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1204', summary: '无线安全加固基线（成因：WEP/弱 PSK/WPS/不校验证书；教训：WPA3/Enterprise+校验证书+关 WPS+802.11w）', lesson: 'WPA3/Enterprise+校验证书+关 WPS+802.11w', source: 'CIS 无线基线 / NIST 无线安全指引', credibility: '权威' },
  ],
};

const dos: InteractiveEntry = {
  id: 'dos',
  kind: 'vuln',
  chapter: 12,
  title: '拒绝服务（DoS / DDoS）',
  hazard: 4,
  difficulty: 'intermediate',
  scene: ['网络', 'Web'],
  aliases: ['拒绝服务', 'DoS', 'DDoS', 'Slowloris', '连接池耗尽'],
  oneLiner: '服务的每一种资源都有上限——带宽、半连接队列、连接池、CPU、配额，把其中一种打满，服务就不可用。',
  cause:
    '资源有限而请求无限：流量型（UDP/ICMP Flood、反射放大 DNS/NTP/memcached）打带宽；协议型（SYN Flood、ACK Flood）打半连接队列；应用型打连接池或计算——Slowloris 的机制是「占满连接池」：发 header 但永远不发完，服务端为每个连接保留上下文等它，连接数一满，正常用户就进不来。这不是「发包量大」，而是「每个连接都半开着不走」——一句话：占着位子不办事。另有 HTTP Flood/CC、ReDoS（见 6.6）、大文件上传、接口无限流。',
  where: '无速率限制的公网接口；无连接超时的 Web 服务器；无限流的短信/导出接口（联动 15.7）；无 SYN Cookie 的边缘；无限流的 LLM 接口（联动 16.5）。',
  kinds: [
    { name: '流量型', plain: '打满带宽', signal: '带宽打满、入口丢包' },
    { name: '协议型', plain: '打满半连接队列', signal: 'SYN 队列满、新连接建立失败' },
    { name: '应用型-Slowloris', plain: '占满连接池', signal: '连接数高但每连接吞吐极低' },
    { name: '应用型-CC/HTTP Flood', plain: '打满处理能力', signal: 'QPS 暴涨、CPU 打满' },
    { name: '应用型-ReDoS', plain: '打满 CPU（见 6.6）', signal: '特定输入响应时间指数增长（互引）' },
    { name: '无限制接口', plain: '配额被刷', signal: '短信/导出/上传无限流' },
  ],
  signals: ['带宽或连接数打满', '新连接建立失败但老连接「半开」', 'QPS 与 CPU 同时暴涨', '某接口响应时间指数增长（ReDoS）', '短信/导出配额被刷爆'],
  impact: '服务不可用（业务停摆）；连带影响上下游；作为掩护（DoS 期间做别的攻击）；成本被打爆（云按量计费）。',
  verify: [
    '找瓶颈资源与限制配置（演示样例，仅限自有服务的授权压测环境）。',
    '测超时/连接数/速率限制是否存在。',
    '小流量验证机制（不压垮生产）。',
  ],
  protect: {
    root: '云清洗 / CDN；SYN Cookie；连接数与速率限制；超时与队列长度控制。',
    harden: '业务层限流（按用户/接口，与 15.7 联动）；弹性扩容；异常流量监控。',
    fallback: '告警与降级预案；成本预算告警。',
  },
  mistakes: [
    '把 Slowloris 理解成「发包量大」（机制是占满连接池：慢速发 header 不发完）。',
    '只加带宽不限流（应用型打不疼带宽）。',
    '忽略「无限流的工具类接口」（短信/导出/上传也是 DoS 面）。',
    '云上不计成本（按量计费被打爆）。',
  ],
  terms: ['dos', 'redos', 'rate-limiting'],
  relatedTerms: ['redos', 'rate-limiting'],
  pinyin: { full: 'ju jue fu wu', joined: 'jujuefuwu', initial: 'jjfw' },
  related: ['redos', 'rate-limiting', 'llm-resource-abuse'],
  caseDemo: {
    material:
      '场景（演示样例，自有服务的授权压测环境）：\nWeb 服务器连接池上限 200（演示样例虚构值），无请求头超时\n攻击者用 200 个连接，每个只发「GET / HTTP/1.1\\r\\nHost: example.com\\r\\n」，\n之后每隔几秒发一个无用 header 字符，永不发空行结束请求头\n\n攻击步骤：\n1. 建立 200 个连接，每个都把请求头发到一半（不发 \\r\\n\\r\\n 收尾）\n2. 服务端为每个连接保留上下文并等待剩余 header（连接池被占满）\n3. 第 201 个正常用户的请求 → 排队/超时（服务不可用）\n4. 若配置了请求头超时或最大并发连接受限：第 1 步的连接被逐个踢掉（资源释放）\n\n逻辑链自查（硬标准：核到连接池机制结构层，不是「量大」）：\n输入（200 个「半开」连接：header 不完整、持续微流量保活）\n→ 机制（服务端为每个未完成的请求保留连接与缓冲，等 header 收完；连接池是有限资源——被 200 个半开连接占满后，新连接无池可用）\n→ 结果（正常用户排不进来，服务不可用）✔\n逐字符核对：请求头结尾的空行 \\r\\n\\r\\n 逐字符（发齐了就是正常请求、连接被快速释放，构造不成立；正是「不发齐」才占住）✔\n   连接池上限 200 与并发连接数逐字符对应（少于上限不构成耗尽）✔\n   机制核对：不是「发包速率大」，而是「每连接占用久」——带宽可能很低仍生效 ✔',
    language: 'plaintext',
    note: '材料为演示样例，服务与数值为虚构，非现场运行、非真实系统（仅限自有服务的授权压测环境）。修法对照：请求头超时（第 1 步的半开连接被踢）+ 最大并发连接限制 + 速率限制。',
    source: 'demo',
  },
  guide: {
    why: '盯「哪一种资源先见底」。带宽、半连接队列、连接池、CPU、配额——每种都有上限，打满任一种就够。判断时先问「瓶颈是什么」，再看「对手用多大代价能打满」。',
    how: '① 列瓶颈资源；② 查超时/连接数/限流配置；③ 小流量验证机制；④ 修复按「清洗+SYN Cookie+限流+超时+扩容」五件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1205', summary: 'DoS 防护与限流基线（成因：连接池/队列/带宽无上限；教训：清洗+SYN Cookie+限流+超时）', lesson: '清洗+SYN Cookie+限流+超时', source: 'OWASP DoS 防护 / NIST 可用性指引', credibility: '权威' },
  ],
};

const serviceExposure: InteractiveEntry = {
  id: 'service-exposure',
  kind: 'vuln',
  chapter: 12,
  title: '服务暴露与弱协议',
  hazard: 5,
  difficulty: 'intermediate',
  scene: ['网络', '系统'],
  aliases: ['服务暴露', '弱协议', '未授权服务', '端口暴露'],
  oneLiner:
    '数据库、缓存、远程管理、明文旧协议本该只在内网——它们裸露在公网时，攻击者连「登录」这一步都省了。',
  cause:
    '把「内网服务」误配到公网可达：Redis/MongoDB/Elasticsearch 默认无认证、SMB 历史漏洞（永恒之蓝类）、RDP 暴露公网+弱口令、Telnet 明文、SNMP 默认团体名 public、数据库端口对外、Jenkins/Docker API 暴露。为什么这类问题致命：这些服务假设「只有自己人连」，认证与加密往往是后补的——一旦可达，认证形同虚设或干脆没有，攻击者直接进入数据/主机层。',
  where: '公网安全组放行过宽；云主机默认端口暴露；开发/测试环境直接上公网；老设备只支持 Telnet/SNMPv1；CI/CD 与容器管理面暴露（联动 14.7）。',
  kinds: [
    { name: '未授权数据服务', plain: '数据库/缓存没认证', signal: 'Redis/MongoDB/ES 直连即进' },
    { name: '远程管理暴露', plain: 'RDP/SMB/Jenkins 对公网', signal: '端口开放 + 管理端口可登录' },
    { name: '明文旧协议', plain: 'Telnet/SNMPv1', signal: '抓包见明文/默认团体名 public' },
    { name: '管理 API 暴露', plain: 'Docker/Jenkins API', signal: '未授权 API 可操作' },
  ],
  signals: ['常见服务端口对公网开放', '直连无需认证', 'Telnet 抓包见明文', 'SNMP 用 public 可读', 'Jenkins/Docker API 匿名可访问'],
  impact: '数据全量泄露/篡改；主机被控（RDP/SMB/管理 API）；内网跳板；勒索（SMB 类）。',
  verify: [
    '资产测绘与端口扫描（演示样例，仅限自有资产/授权范围）。',
    '逐服务判断是否需要认证、是否明文。',
    '记录暴露面清单，评估最小化。',
  ],
  protect: {
    root: '最小暴露面（只开必要端口）；管理端口只允许跳板机；安全组默认拒绝。',
    harden: '强认证 + TLS；关停 Telnet/SNMPv1 换安全版本；资产测绘常态化。',
    fallback: '端口开放变更告警；异常登录告警。',
  },
  mistakes: [
    '以为「改了默认口令就安全」（未授权服务根本不需要口令）。',
    '只盘点 Web 端口不盘数据库/缓存/管理面。',
    '测试环境直接对公网（数据可能是真的）。',
    '与 8.5 混为一谈（本条是端口协议暴露，不只是口令问题）。',
  ],
  terms: ['service-exposure', 'default-credentials', 'forced-browsing'],
  relatedTerms: ['default-credentials', 'forced-browsing'],
  pinyin: { full: 'fu wu bao lu yu ruo xie yi', joined: 'fuwubaoluyuruoxieyi', initial: 'fwblyrxy' },
  related: ['default-credentials', 'forced-browsing', 'k8s-misconfig'],
  caseDemo: {
    material:
      '场景（演示样例，自有云主机，授权自查范围）：\n安全组放行了 6379（Redis，演示样例虚构）\nRedis 未设 requirepass（无认证）\n\n攻击步骤：\n1. 端口探测发现 6379 可达（演示样例，仅扫自有资产）\n2. 直接连接（无需任何凭证）：\n   redis-cli -h <自有主机> ping  → PONG\n3. KEYS * → 列出全部键（演示样例，只读，不导出数据）\n4. 若配置了 requirepass 且只在内网放行：第 2 步连接即被拒（认证/网络两层）\n\n逻辑链自查（硬标准：核到服务认证机制结构层）：\n输入（可达的 6379 端口 + 无认证的 Redis 实例）\n→ 机制（Redis 默认无认证；一旦端口可达，任何客户端都能发命令——「登录」这一步不存在，认证不是被绕过而是压根没有）\n→ 结果（可读/可写数据）✔\n逐字符核对：端口 6379 与服务监听端口逐字符一致（写错端口连不上）✔\n   PONG 响应与 Redis ping 的正常应答逐字符一致（证明是 Redis 且无认证）✔\n   前提核对（机制层）：若 requirepass 已设，第 2 步返回 NOAUTH 而非 PONG；若仅内网放行，第 1 步探测不到（两层修法各堵一面）✔',
    language: 'plaintext',
    note: '材料为演示样例，主机与端口为虚构，非现场运行、非真实系统（仅限自有资产/授权范围，只读验证）。修法对照：安全组默认拒绝（第 1 步不可达）+ requirepass 强认证（第 2 步 NOAUTH）+ 管理端口走跳板机。',
    source: 'demo',
  },
  guide: {
    why: '盯「公网上到底开了什么」。这些服务的设计假设是「内网自家人」——认证是后补的、甚至没有。一旦可达，口令改没改都不重要（联动 8.5：那讲口令，本条讲端口协议）。',
    how: '① 资产测绘+端口扫描（自有/授权）；② 逐服务判认证与明文；③ 最小化清单；④ 修复按「安全组默认拒绝+跳板机+强认证+TLS」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1206', summary: '服务暴露面收敛基线（成因：内网服务误配公网/default 无认证；教训：最小暴露面+跳板机+强认证+TLS）', lesson: '最小暴露面+跳板机+强认证+TLS', source: 'CIS 基线 / 云厂商安全配置指南', credibility: '权威' },
  ],
};

const routeHijack: InteractiveEntry = {
  id: 'route-hijack',
  kind: 'vuln',
  chapter: 12,
  title: '路由与协议劫持',
  hazard: 4,
  difficulty: 'advanced',
  scene: ['网络'],
  aliases: ['路由劫持', 'BGP 劫持', '路由泄露', 'DNS 缓存投毒', 'IPv6 RA 伪造'],
  oneLiner:
    'BGP 默认相信邻居的公告、IPv6 主机默认相信谁发路由通告、DNS 缓存默认相信第一个答案——这三处信任一旦被利用，流量就被导向攻击者。',
  cause:
    '路由与解析协议的信任模型太松：BGP 默认相信对等体公告（可把他人网段公告成自己的——劫持/泄露）；IPv6 RA 主机默认接受路由通告（伪造 RA 即成为默认网关）；DNS 缓存投毒把假记录写进缓存（之后所有人问都拿到假的）。为什么 BGP 劫持影响面大：互联网靠 BGP 拼路由表，一条错误公告可能让大段流量绕到攻击者网络——不是一台机器，是一片网。',
  where: '未做 RPKI/前缀过滤的自治系统；未启用 RA Guard 的 IPv6 网络；未开 DNSSEC 的递归解析器；老旧 DNS 软件。',
  kinds: [
    { name: 'BGP 劫持/泄露', plain: '把别人网段公告成自己的', signal: '路由表异常、流量绕行' },
    { name: 'IPv6 RA 伪造', plain: '冒充默认网关', signal: '主机默认路由被改' },
    { name: 'DNS 缓存投毒', plain: '假记录写进缓存', signal: '解析结果被投毒且持续' },
  ],
  signals: ['路由公告异常（前缀来源可疑）', 'IPv6 主机默认网关突变', 'DNS 解析结果与权威记录不一致且带 TTL 残留'],
  impact: '大范围流量重定向（BGP）；整段主机被导向攻击者（RA）；域名解析被持久污染（缓存投毒）——三者都是 12.1 MITM 的上游规模化版本。',
  verify: [
    '核对路由公告与 RPKI 状态（演示样例，仅限自有 AS/授权范围）。',
    '检查 IPv6 网络是否启用 RA Guard。',
    '检查递归解析器是否 DNSSEC 验证、软件版本。',
  ],
  protect: {
    root: 'RPKI 路由起源验证 + BGP 前缀过滤；RA Guard；DNSSEC。',
    harden: '与运营商确认路由策略；DNS 软件及时升级。',
    fallback: '路由异常监测；解析结果抽样核对。',
  },
  mistakes: [
    '以为「BGP 是运营商的事」（自有 AS 不做过滤照样被利用）。',
    'IPv6 只当「加个地址」（RA 伪造面没防）。',
    '与 12.1 的 DNS 欺骗混为一谈（在途伪造 vs 缓存投毒，章导语边界 5）。',
  ],
  terms: ['route-hijack', 'mitm', 'wireless-security'],
  relatedTerms: ['mitm', 'wireless-security'],
  pinyin: { full: 'lu you yu xie yi jie chi', joined: 'luyouyuxieyijiechi', initial: 'lyyxjc' },
  related: ['mitm', 'wireless-security', 'layer2-attack'],
  caseDemo: {
    material:
      '场景（演示样例，授权实验网络，虚构网段）：\n主机 H 启用 IPv6，接受路由通告（RA）\n攻击者 A 在链路上发送伪造 RA（演示样例，仅授权实验网）\n\n攻击步骤：\n1. A 发送 RA：前缀 2001:db8:1::/64（演示样例虚构），\n   并把自己声明为默认路由器（Router Lifetime > 0）\n2. H 收到 RA → 默认路由指向 A（H 的出网流量交给 A）\n3. A 转发并可观察 H 的流量（演示样例，只观察不篡改）\n4. 若网络启用 RA Guard：非授权端口来的 RA 被丢弃（第 2 步不成立）\n\n逻辑链自查（硬标准：核到 IPv6 路由通告机制结构层）：\n输入（伪造的 RA：声明自己是默认路由器）\n→ 机制（IPv6 主机默认接受 RA 来学习默认网关；协议本身不认证发送者——谁发 RA，谁就可能被当成路由器）\n→ 结果（H 默认路由被改，流量经 A）✔\n逐字符核对：RA 中前缀 2001:db8:1::/64 与实验网段逐字符一致（前缀不符则 H 不采纳为同链路路由）✔\n   Router Lifetime > 0 逐字符条件（为 0 表示不作默认路由，构造不成立）✔\n   前提核对（机制层）：RA Guard 未启用——若启用，非授权 RA 被丢（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，网段为虚构，非现场运行、非真实系统（仅限授权实验网络）。修法对照：RA Guard（第 1 步 RA 被丢弃）+ RPKI/前缀过滤（BGP 面）+ DNSSEC（解析面）。',
    source: 'demo',
  },
  guide: {
    why: '盯「路由和解析的信任从哪来」。BGP 信邻居、RA 信发送者、DNS 缓存信第一个答案——这三处都是「协议层的信任假设」，影响面比单台主机大一个数量级。',
    how: '① 查 RPKI/前缀过滤；② 查 RA Guard；③ 查 DNSSEC 与解析器版本；④ 修复按「RPKI+前缀过滤+RA Guard+DNSSEC」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1207', summary: '路由与解析安全加固（成因：BGP/RA/DNS 缓存的信任假设；教训：RPKI+前缀过滤+RA Guard+DNSSEC）', lesson: 'RPKI+前缀过滤+RA Guard+DNSSEC', source: 'RPKI 部署指引 / NIST 路由安全', credibility: '权威' },
  ],
};

export const ch12Entries: LearningEntry[] = [
  mitm,
  sessionHijack,
  layer2Attack,
  wirelessSecurity,
  dos,
  serviceExposure,
  routeHijack,
];

export default ch12Entries;
