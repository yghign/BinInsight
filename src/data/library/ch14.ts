/**
 * 云、容器与虚拟化 —— 7 条。内容取自 docs/23。
 * 中 3（object-storage-misconfig/image-registry/serverless-risk）+ 高 4（iam-overprivilege/imds-abuse/k8s-misconfig/container-escape）。
 * templateId：TPL-CHAIN×7（身份链 / 隔离链 / 制品与运行链三类理由）。
 * 所有示例均为「演示样例」，云 API/元数据/K8s 探测仅限自有云账号/集群或书面授权环境。
 *
 * 术语四档标注（复用引用批次）：service-exposure = 复用，网络与传输主题批次；ssrf = 复用，服务端请求与数据解析主题批次；
 * sandbox-escape = 复用，服务端请求与数据解析主题批次；os-privesc/credential-theft = 复用，系统与主机主题批次；
 * vulnerable-component/dependency-confusion/build-chain = 复用，组件依赖与供应链主题批次。
 */

import type { LearningEntry, InteractiveEntry } from './types';

const objectStorageMisconfig: InteractiveEntry = {
  id: 'object-storage-misconfig',
  kind: 'vuln',
  chapter: 14,
  title: '对象存储配置错误',
  hazard: 5,
  difficulty: 'intermediate',
  scene: ['云'],
  aliases: ['对象存储配置错误', '公开桶', '桶策略错误', 'S3 公开读'],
  oneLiner: '对象存储桶配成公开可读就是数据泄露，配成公开可写就是篡改与挂马——而这一切只需要一条桶策略写错。',
  cause:
    '桶策略要么图省事给了 *，要么默认继承了「公共读」的历史配置；目录可列举让攻击者能先「看清单」再「挑着拿」。为什么对象存储错配这么常见：桶是「独立资源 + 独立授权模型」，和应用代码的权限体系不在一处——应用做得很严，桶却漏了；而且访问不需要登录（匿名即可），所以一旦公开，搜索引擎与扫描器第一时间就能发现。',
  where: 'S3/OSS/COS 等对象存储桶；桶策略含 Principal: "*"；目录列举开启（?list-type=2）；静态资源/备份/日志桶；临时分享链接过长时效。',
  kinds: [
    { name: '公开可读', plain: '匿名能下文件', signal: '匿名 GET 成功' },
    { name: '公开可写', plain: '匿名能传文件', signal: '匿名 PUT 成功（篡改/挂马）' },
    { name: '桶策略过宽', plain: '* 通配', signal: '策略里 Principal:"*"+Action:"*"' },
    { name: '目录可列举', plain: '能看文件清单', signal: '?list-type=2 返回列表' },
  ],
  signals: ['匿名 GET 能取到对象', '?list-type=2 能列目录', '匿名 PUT 能写入', '桶策略含 *'],
  impact: '数据全量泄露（备份/日志/用户文件）；篡改与挂马（公开可写→替换前端资源）；存储成本被刷；作为进一步攻击的情报源（配置/密钥文件）。',
  verify: [
    '从 JS/App/日志/报错里收集桶域名（演示样例，仅限自有账号/授权范围）。',
    '试列举（?list-type=2）；试未授权 GET/PUT（只读验证，不写入）。',
    '核对桶策略与「阻止公共访问」开关。',
  ],
  protect: {
    root: '默认私有；桶策略最小化；开启「阻止公共访问」。',
    harden: '用预签名 URL 且短时效；定期扫描公开桶；开启访问日志。',
    fallback: '公开桶告警；异常访问量告警。',
  },
  mistakes: [
    '以为「桶是内部资源」（匿名可访问，不需要「内部」）。',
    '只检查「读」不检查「写」（公开可写更危险——挂马）。',
    '分享链接给很长的时效（等于长期公开）。',
    '与 12.6 混（12.6 是端口协议暴露，本条是对象存储授权配置）。',
  ],
  terms: ['object-storage-misconfig', 'service-exposure'],
  relatedTerms: ['service-exposure', 'iam-overprivilege', 'image-registry'],
  pinyin: { full: 'dui xiang cun chu pei zhi cuo wu', joined: 'duixiangcunchupeizhicuowu', initial: 'dxccpzcw' },
  related: ['service-exposure', 'iam-overprivilege', 'image-registry'],
  caseDemo: {
    material:
      '场景（演示样例，自有云账号，授权自查范围）：\n桶 demo-backup（演示样例虚构）的桶策略为公开读：\n  Principal: "*", Action: "s3:GetObject", Resource: "arn:...:demo-backup/*"\n\n攻击步骤：\n1. 在自有测试页的 JS 里找到桶域名（演示样例）\n2. 列举对象：GET https://demo-backup.<endpoint>/?list-type=2\n   → 返回 XML 对象清单（演示样例，只读）\n3. 直接下载其中一个对象：GET /db-backup.sql → 200 + 内容（演示样例，只读）\n4. 若桶策略收紧为指定主体 + 开「阻止公共访问」：第 2/3 步 403（修法即此）\n\n逻辑链自查（硬标准：核到对象存储授权机制结构层，含 API 路径/参数逐字符）：\n输入（匿名请求 + 公开读桶策略）\n→ 机制（对象存储的授权在桶策略层判定；Principal:"*" 表示任何人，匿名请求也通过——GET 不需要任何凭证）\n→ 结果（匿名可列举、可下载）✔\n逐字符核对：列举参数 ?list-type=2 逐字符（写成 list-type=1 或省略则该列举方式不生效）✔\n   桶名 demo-backup 与桶端点前缀逐字符一致（桶名错则 404/403）✔\n   策略中 Resource 的 /* 通配逐字符（范围只写具体前缀则只泄露那部分）✔\n   前提核对（机制层）：桶策略 Principal:"*" 且未开「阻止公共访问」——若开启阻止公共访问，即使策略写了 * 也会被拒（修法之二）✔',
    language: 'plaintext',
    note: '材料为演示样例，桶名/端点/文件为虚构，非现场运行、非真实系统（仅限自有云账号/授权范围，只读验证不写入）。修法对照：桶策略收紧到指定主体（第 2/3 步 403）+ 开「阻止公共访问」+ 预签名短时效分享。',
    source: 'demo',
  },
  guide: {
    why: '盯「桶的授权在谁手里」。对象存储是独立授权体系——应用做得再严，桶配错了照样匿名可读/可写。判断三步：能不能匿名读、能不能列举、能不能匿名写。',
    how: '① 收集桶域名；② 试列举/只读 GET（不写入）；③ 核对桶策略与「阻止公共访问」；④ 修复按「默认私有+策略最小化+阻止公共访问+预签名短时效」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1401', summary: '对象存储安全配置基线（成因：桶策略 */公开读写/可列举；教训：默认私有+最小策略+阻止公共访问+预签名）', lesson: '默认私有+最小策略+阻止公共访问+预签名', source: '云厂商对象存储安全指南 / CIS 云基线', credibility: '权威' },
  ],
};

const iamOverprivilege: InteractiveEntry = {
  id: 'iam-overprivilege',
  kind: 'vuln',
  chapter: 14,
  title: 'IAM 过度授权与角色链',
  hazard: 5,
  difficulty: 'advanced',
  scene: ['云'],
  aliases: ['IAM 过度授权', '权限过宽', '角色链提权', 'PassRole 提权'],
  oneLiner:
    '云上最大的风险不是漏洞而是权限给多了——Action:"*" 或一条 iam:PassRole 就够把「只能启动一台机器」变成「能变成任何角色」。',
  cause:
    '图省事给 Action:"*"/Resource:"*"；允许 iam:PassRole 同时能启动实例（→ 把高权限角色「戴」到新实例上）；长期 AccessKey 硬编码；跨账号信任过宽（Principal:"*"）。为什么 PassRole 等于提权：PassRole 是「把某个角色交给某个服务去用」的权限——能 PassRole + 能启动实例，就能启动一台带着管理员角色的机器再登进去，等于绕了一圈拿到了那个角色的全部权限。权限在云上是可传递的，这是它和传统账号权限最大的不同。',
  where: 'IAM 策略（Action/Resource 通配）；iam:PassRole 与计算资源启动权限的组合；长期 AccessKey（硬编码/配置文件）；跨账号信任策略（Principal:"*"）；CI/CD 用的部署角色。',
  kinds: [
    { name: '通配权限', plain: '什么都能干', signal: 'Action:"*"/Resource:"*"' },
    { name: '角色链提权', plain: '借角色传递权限', signal: 'PassRole + 启动实例组合' },
    { name: '长期密钥', plain: '永不过期的钥匙', signal: 'AccessKey 硬编码/长期有效' },
    { name: '跨账号过宽', plain: '谁都能扮演', signal: 'Principal:"*"' },
  ],
  signals: ['策略里有 *', '同时具备 PassRole 与实例启动权限', '代码/配置里发现长期 AccessKey', '信任策略 Principal:"*"'],
  impact: '账号接管（提权到管理员）；数据全量访问（对象存储/数据库）；横向到其他账号（跨账号信任）；成本被刷（挖矿）。',
  verify: [
    '拉当前身份的权限清单（自有账号，simulate/权限分析工具）（演示样例）。',
    '找 *、PassRole 组合、长期 AK、跨账号信任。',
    '构造提权链验证（自有账号，无害：只验证能否扮演目标角色，不做破坏）。',
  ],
  protect: {
    root: '最小权限 + 权限边界（Permissions Boundary）；用角色而非长期密钥。',
    harden: '定期做权限收敛分析；关键操作加审批（SCP）；开启 CloudTrail 审计与异常告警。',
    fallback: '异常凭证使用告警（异地/异常 API 组合）。',
  },
  mistakes: [
    '以为「给了只读就没风险」（读权限也能拖全量数据）。',
    '忽略 PassRole + 启动实例的组合（单看每条权限都「不算大」）。',
    '长期 AK 图方便（漏一次永久有效，联动 13.5/8.1）。',
    '跨账号信任 Principal:"*"（谁都能扮演）。',
  ],
  terms: ['iam-overprivilege', 'credential-theft'],
  relatedTerms: ['credential-theft', 'object-storage-misconfig', 'imds-abuse'],
  pinyin: { full: 'iam guo du shou quan', joined: 'iamguodushouquan', initial: 'iamgdsw' },
  related: ['object-storage-misconfig', 'imds-abuse', 'credential-theft'],
  caseDemo: {
    material:
      '场景（演示样例，自有云账号的 CI 部署身份，授权自查）：\n身份 deploy-bot 的权限（演示样例，虚构策略片段）：\n  { "Action": ["iam:PassRole", "ec2:RunInstances"], "Resource": "*" }\n存在一个高权限角色 AdminRole（演示样例）\n\n攻击步骤：\n1. 发现 deploy-bot 同时有 PassRole 与 RunInstances（演示样例，只读自查）\n2. 启动一台实例并指定 AdminRole（演示样例，无害：最小规格、启动后立即确认再释放）：\n   --iam-instance-profile AdminRole\n3. 登录该实例 → 实例元数据里拿到 AdminRole 的临时凭证 → 拥有管理员权限\n4. 若策略把 PassRole 的 Resource 限定为「只能传低权角色」：第 2 步被拒（修法即此）\n\n逻辑链自查（硬标准：核到 IAM 角色传递机制结构层）：\n输入（同时具备 iam:PassRole 与 ec2:RunInstances 的身份）\n→ 机制（PassRole 允许「把角色交给服务使用」；RunInstances 允许启动实例；两者组合 = 启动一台带着高权限角色的机器，再从实例元数据取该角色凭证——权限经由「角色 → 实例 → 元数据」传递到攻击者手里）\n→ 结果（拿到 AdminRole 权限，账号接管）✔\n逐字符核对：权限动作名 iam:PassRole / ec2:RunInstances 逐字符（拼写不对则是不同权限，构造不成立）✔\n   角色名 AdminRole 与目标高权角色逐字符一致 ✔\n   前提核对（机制层）：PassRole 的 Resource 为 "*"——若限定为「只能传低权角色 ARN」，第 2 步无法指定 AdminRole（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，策略/角色为虚构，非现场运行、非真实系统（仅限自有云账号的授权自查，无害验证并释放资源）。修法对照：PassRole 限定可传角色（第 2 步被拒）+ 权限边界 + 角色替代长期密钥 + CloudTrail 告警。',
    source: 'demo',
  },
  guide: {
    why: '盯「这个身份能变成谁」。云权限是可传递的——PassRole 是传递的桥。单看一条权限都不大，组合起来就是提权链。判断法：把当前身份的权限列出来，问「能不能借它变成另一个身份」。',
    how: '① 拉权限清单；② 找 */PassRole 组合/长期 AK/跨账号信任；③ 自有账号验证提权路径；④ 修复按「最小权限+权限边界+角色替代 AK+SCP 审批」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1402', summary: '云 IAM 最小权限与权限边界（成因：* 通配/PassRole 组合/长期 AK/跨账号过宽；教训：最小权限+边界+角色+SCP）', lesson: '最小权限+边界+角色+SCP', source: '云厂商 IAM 最佳实践 / CIS 云基线', credibility: '权威' },
  ],
};

const imdsAbuse: InteractiveEntry = {
  id: 'imds-abuse',
  kind: 'vuln',
  chapter: 14,
  title: '元数据服务利用',
  hazard: 5,
  difficulty: 'advanced',
  scene: ['云'],
  aliases: ['元数据服务利用', 'IMDS', '实例角色凭证', '169.254.169.254'],
  oneLiner:
    'SSRF 打到 169.254.169.254 就能拿到实例角色的临时凭证——这是云上最经典的攻击链：一个「帮用户抓网页」的功能，最后变成了整个账号的钥匙。',
  cause:
    '实例上有个「本机配置查询口」（元数据服务），能查到实例绑定的角色临时凭证；如果应用有 SSRF（6.1）且网络能到该地址，攻击者就能借应用的手去问口令。IMDSv1 与 IMDSv2 的差别就在要不要 token：IMDSv1 直接 GET 就给（http://169.254.169.254/... 无需任何凭证）；IMDSv2 要先 PUT 拿 token、再带 token 请求，并可限制 hop 数=1——SSRF 通常拿不到第一步的 token，链路就断了。别把 v1 写成「需要 token」，那不是它的样子。',
  where: '有 SSRF 的抓取/预览/导出功能；允许访问 169.254.169.254 的容器网络；仍启用 IMDSv1 的实例；实例角色权限过大的机器。',
  kinds: [
    { name: 'IMDSv1 直读', plain: '不用 token 就能问', signal: '直接 GET 元数据路径即返回' },
    { name: 'SSRF 打元数据', plain: '借应用的手去问', signal: '应用能访问内网/元数据地址' },
    { name: '角色凭证滥用', plain: '拿到临时凭证接管', signal: '凭证出现在异常位置/异常调用' },
    { name: 'hop 未限制', plain: '代理跳数不控', signal: '经一层代理仍能到元数据' },
  ],
  signals: ['169.254.169.254 从业务容器可达', 'IMDSv1 未关闭', 'SSRF 功能存在（6.1）', '实例角色权限大'],
  impact: '实例角色临时凭证泄露 → 接管云资源（读写存储、调 API、横向）；从「一个网页功能」到「整个账号」；临时凭证有效期短但足够做完事。',
  verify: [
    '确认 SSRF 面（6.1 的方法）（演示样例，自有账号/授权环境）。',
    '测元数据地址可达性；测 IMDSv1/v2 差别（v2 需 token）。',
    '验证链路（自有账号，只读验证：能列角色名即证明，不导出数据）。',
  ],
  protect: {
    root: '强制 IMDSv2（需 token、限制 hop 数=1）；业务容器网络策略禁止访问元数据地址。',
    harden: '最小化实例角色权限（即使拿到也只能做很少的事）。',
    fallback: '监控异常凭证使用（6.1 与 14.2 的告警联动）。',
  },
  mistakes: [
    '说「IMDS 需要 token」——那是 IMDSv2；IMDSv1 直接 GET 就给。',
    '只关 SSRF 不放网络策略（SSRF 修不干净时还有第二道）。',
    '实例角色给 *（拿到凭证等于拿到账号）。',
    '以为「临时凭证过期就没事」（有效期内足够做完事）。',
  ],
  terms: ['imds-abuse', 'ssrf', 'iam-overprivilege'],
  relatedTerms: ['ssrf', 'iam-overprivilege', 'credential-theft'],
  pinyin: { full: 'yuan shu ju fu wu li yong', joined: 'yuanshujufuwuliyong', initial: 'ysjfwly' },
  related: ['ssrf', 'iam-overprivilege', 'credential-theft'],
  caseDemo: {
    material:
      '场景（演示样例，自有云账号，授权自查）：\n应用有个「网页预览」功能：GET /preview?url=<用户给的地址>（即 6.1 的 SSRF 面）\n实例开了 IMDSv1（演示样例），实例角色 DemoRole 有读对象存储权限\n\n攻击步骤：\n1. 探测元数据可达（演示样例，只读）：\n   GET /preview?url=http://169.254.169.254/latest/meta-data/iam/security-credentials/\n   → 返回角色名 DemoRole（证明可达且 IMDSv1 直接给）\n2. 取凭证（演示样例，仅验证字段存在，不导出使用）：\n   GET /preview?url=http://169.254.169.254/latest/meta-data/iam/security-credentials/DemoRole\n   → 返回临时凭证字段（AccessKeyId/Token 等）\n3. 用该凭证调云 API → 读对象存储（演示样例，只读验证后立即丢弃凭证）\n4. 若强制 IMDSv2：第一步要先 PUT 拿 token——SSRF 通常拿不到该 token，且 hop 数限制=1 使经代理的请求被拒（修法即此）\n\n逻辑链自查（硬标准：核到元数据服务鉴权机制结构层，API 路径逐字符）：\n输入（SSRF 让服务端代为请求 http://169.254.169.254/...）\n→ 机制（元数据服务在实例本地可达，返回实例角色凭证；IMDSv1 不要求 token——只要「谁来问」都答，SSRF 借服务端的手来问就成立）\n→ 结果（拿到临时凭证 → 用凭证调云 API）✔\n逐字符核对：元数据地址 169.254.169.254 逐字符 ✔\n   API 路径 /latest/meta-data/iam/security-credentials/ 逐字符（路径少一段则 404，构造不成立）✔\n   角色名 DemoRole 与返回的角色名逐字符一致才能取到该角色凭证 ✔\n   前提核对（机制层）：IMDSv1 未关——IMDSv2 要 PUT 拿 token，SSRF 拿不到第 1 步 token（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，账号/角色/路径为虚构，非现场运行、非真实系统（仅限自有云账号的授权自查，只读验证并立即丢弃凭证）。修法对照：强制 IMDSv2（第 1 步先要 token，SSRF 拿不到）+ hop 限制=1 + 网络策略禁访问 + 实例角色最小权限。',
    source: 'demo',
  },
  guide: {
    why: '盯「实例上有个不用密码就能问的口」。元数据服务的设计假设是「本机上的进程都是可信的」——SSRF 恰恰让远程攻击者借本机进程的手去问。IMDSv2 的差别是要不要 token，这一句话就是这条链的生死线。',
    how: '① 找 SSRF 面（6.1）；② 测元数据可达与 IMDS 版本；③ 验证角色权限（自有账号只读）；④ 修复按「IMDSv2+hop=1+网络策略+最小角色」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1403', summary: '云元数据服务防护（成因：SSRF + IMDSv1 直接给凭证；教训：强制 IMDSv2 + hop=1 + 网络策略 + 最小角色）', lesson: '强制 IMDSv2 + hop=1 + 网络策略 + 最小角色', source: '云厂商 IMDSv2 文档 / MITRE ATT&CK 云矩阵', credibility: '权威' },
  ],
};

const k8sMisconfig: InteractiveEntry = {
  id: 'k8s-misconfig',
  kind: 'vuln',
  chapter: 14,
  title: 'Kubernetes 安全',
  hazard: 5,
  difficulty: 'advanced',
  scene: ['云', '系统'],
  aliases: ['Kubernetes 安全', 'K8s 配置缺陷', 'kubelet 未授权', 'RBAC 过宽'],
  oneLiner:
    'K8s 把「服务器」拆成了控制面与一堆 Pod——控制面匿名可访、kubelet 端口裸奔、RBAC 给成 cluster-admin、Pod 能挂宿主目录时，集群就从「编排平台」变成「攻击者的跳板」。',
  cause:
    '控制面默认配置偏宽松、权限模型被图省事放宽：API Server 匿名访问/弱 token；kubelet 10250 未授权（可执行命令）；Dashboard 未授权（历史多次被挖矿利用）；RBAC 过宽（cluster-admin 绑给默认 SA）；Secret 以 base64 明文存 etcd（base64 不是加密）；Pod 可读 SA token；hostPath/privileged: true/hostNetwork/hostPID。为什么 RBAC 过宽等于全失守：K8s 的一切操作都走 API Server，cluster-admin 意味着「什么都能改」——包括创建一个特权 Pod 去挂宿主目录（这就接到 14.5 的逃逸链）。',
  where: 'API Server 的匿名访问开关；kubelet 10250；Dashboard；RBAC 绑定（ClusterRoleBinding）；Secret 存储（etcd）；Pod spec 的 hostPath/privileged/hostNetwork/hostPID；默认 SA 的 token 挂载。',
  kinds: [
    { name: '控制面匿名', plain: '不用认证就能调 API', signal: '匿名请求 API 成功' },
    { name: 'kubelet 未授权', plain: '10250 端口能执行', signal: '未授权访问 kubelet API' },
    { name: 'RBAC 过宽', plain: '默认 SA 是管理员', signal: 'cluster-admin 绑给默认 SA' },
    { name: 'Secret 明文', plain: 'base64 不是加密', signal: 'etcd 里可读明文 Secret' },
    { name: '危险 Pod 配置', plain: '能碰宿主', signal: 'hostPath/privileged/hostNetwork' },
  ],
  signals: ['匿名 API 可访问', '10250 未授权', 'cluster-admin 绑定范围过宽', 'Secret 在 etcd 明文可见', 'Pod 用 hostPath 或 privileged'],
  impact: '集群接管（RBAC 过宽 → 创建特权 Pod）；节点失守（hostPath/privileged → 联动 14.5）；Secret 泄露（凭据/证书）；横向（集群内服务互信）。',
  verify: [
    '从自有集群外部/内部测匿名 API、kubelet 端口（演示样例，自有集群/授权环境）。',
    '查 RBAC 绑定、Secret 存储方式、Pod 安全配置（只读）。',
    '验证链路（只读：能否列出命名空间即证明）。',
  ],
  protect: {
    root: '关闭匿名访问；RBAC 最小化；Pod Security Standards（restricted）。',
    harden: '启用 NetworkPolicy；Secret 加密（KMS）；审计日志；准入控制（OPA/Kyverno）。',
    fallback: '异常 API 调用告警；异常 Pod 创建告警。',
  },
  mistakes: [
    '以为「Secret 是加密的」（base64 只是编码）。',
    '默认 SA 绑 cluster-admin（图省事，全集群裸奔）。',
    '只防外部不防 Pod 内（SA token 就在容器里）。',
    '与 4.x 应用层 RBAC 混淆（本条是集群控制面）。',
  ],
  terms: ['k8s-misconfig', 'service-exposure'],
  relatedTerms: ['container-escape', 'service-exposure'],
  pinyin: { full: 'kubernetes an quan', joined: 'kubernetesanquan', initial: 'k8saq' },
  related: ['container-escape', 'service-exposure', 'iam-overprivilege'],
  caseDemo: {
    material:
      '场景（演示样例，自有测试集群，授权环境）：\ndefault 命名空间的 default ServiceAccount 被绑定 cluster-admin（演示样例）\n某个业务 Pod 用该 SA 运行，Pod 里可读 /var/run/secrets/.../token\n\n攻击步骤：\n1. 攻击者通过业务漏洞进入 Pod（演示样例，只读验证）\n2. 读 SA token：cat /var/run/secrets/kubernetes.io/serviceaccount/token\n3. 用该 token 调 API Server（演示样例，只读）：\n   GET /api/v1/namespaces → 列出全部命名空间（证明是 cluster-admin）\n4. 若 RBAC 收敛（默认 SA 只读自身命名空间的必要资源）：第 3 步 403（修法即此）\n\n逻辑链自查（硬标准：核到 RBAC 与 SA 机制结构层，API 路径逐字符）：\n输入（Pod 内的 SA token + 该 SA 的 cluster-admin 绑定）\n→ 机制（K8s 的一切操作经 API Server；Pod 挂载的 SA token 就是它的身份；该 SA 被绑 cluster-admin → token 即「集群管理员凭证」，从「一个 Pod」变成「整个集群」）\n→ 结果（用 token 调 API 成功，集群权限到手）✔\n逐字符核对：token 路径 /var/run/secrets/kubernetes.io/serviceaccount/token 逐字符 ✔\n   API 路径 /api/v1/namespaces 逐字符（少一段即 404，构造不成立）✔\n   绑定对象 cluster-admin 逐字符（绑到别的低权角色则不成立）✔\n   前提核对（机制层）：default SA 被绑 cluster-admin——若 RBAC 最小化，第 3 步 403（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，集群/绑定为虚构，非现场运行、非真实系统（仅限自有集群/授权环境，只读验证）。修法对照：RBAC 最小化（第 3 步 403）+ 关匿名 + PSP restricted（防特权 Pod）+ Secret 加密 + NetworkPolicy。',
    source: 'demo',
  },
  guide: {
    why: '盯「谁能调 API Server、调了能干什么」。K8s 的权限全在 RBAC 上——cluster-admin 绑给默认 SA 等于「每个 Pod 都是管理员」。而 hostPath/privileged 是把「集群权限」换成「宿主权限」的桥（接 14.5）。',
    how: '① 测匿名 API 与 kubelet；② 查 RBAC 绑定范围；③ 查 Secret 存储与 Pod 安全配置；④ 修复按「关匿名+RBAC 最小化+PSP restricted+NetworkPolicy+Secret 加密」五件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1404', summary: 'Kubernetes 安全基线（成因：匿名/kubelet/RBAC 过宽/Secret 明文/危险 Pod 配置；教训：关匿名+RBAC 最小化+PSP+NetworkPolicy）', lesson: '关匿名+RBAC 最小化+PSP+NetworkPolicy', source: 'CIS Kubernetes Benchmark / NSA-CISA K8s 加固指南', credibility: '权威' },
  ],
};

const containerEscape: InteractiveEntry = {
  id: 'container-escape',
  kind: 'vuln',
  chapter: 14,
  title: '容器逃逸',
  hazard: 5,
  difficulty: 'advanced',
  scene: ['云', '系统'],
  aliases: ['容器逃逸', '特权容器', 'docker.sock 挂载', 'release_agent 逃逸'],
  oneLiner:
    '容器共享宿主内核，隔离靠命名空间与 cgroup——一旦容器是特权的、挂了 docker.sock、或能写 release_agent，隔离就只剩一层纸，捅破就是宿主 root。',
  cause:
    '容器不是虚拟机——共享内核，隔离靠命名空间/cgroup/capability/seccomp 组合。配置一松，边界就没了：特权容器（privileged: true）几乎等于宿主权限；挂载 docker.sock 等于把 Docker 控制权交给容器（可再起一个挂宿主根目录的容器）；/proc 与 cgroup 的 release_agent 利用（在 cgroup 释放时以宿主 root 执行程序）；内核漏洞（Dirty Pipe、runc 漏洞）；CAP_SYS_ADMIN 滥用。为什么特权容器等于没隔离：privileged 移除了大部分限制（可访问宿主设备、可改内核参数）——它不是「多给了点权限」，而是「把隔离拆了」。',
  where: 'privileged: true 的 Pod；挂载 /var/run/docker.sock 的容器；可写 cgroup 的容器；未限制 capability 的容器；未打补丁的 runc/内核；共享宿主命名空间（hostPID/hostNetwork）。',
  kinds: [
    { name: '特权容器', plain: '限制基本被移除', signal: 'privileged: true' },
    { name: 'docker.sock 挂载', plain: '容器能指挥 Docker', signal: 'socket 出现在容器内' },
    { name: 'release_agent', plain: '借 cgroup 执行宿主程序', signal: 'cgroup 可写' },
    { name: '内核/runc 漏洞', plain: '打补丁就能逃', signal: '版本低于修复版' },
    { name: 'CAP_SYS_ADMIN', plain: '高危能力在手', signal: 'capability 包含它' },
  ],
  signals: ['Pod spec 有 privileged/hostPath/hostPID', '容器内有 docker.sock', 'cgroup 挂载可写', 'runc/内核版本旧', 'capability 未 drop'],
  impact: '宿主 root（节点失守）；横向到同节点其他容器（含其他租户）；集群接管（联动 14.4）；持久化（宿主机上的后门，联动 11.7）。',
  verify: [
    '检查 Pod spec 的 privileged/挂载/命名空间（演示样例，自有集群/授权环境）。',
    '检查容器内是否可见 docker.sock、cgroup 是否可写、capability 列表。',
    '核对 runc/内核版本与已知修复版（只读）。',
  ],
  protect: {
    root: '非特权运行；不挂载 docker.sock；只读根文件系统；drop 所有 capability 再按需添加。',
    harden: 'seccomp/AppArmor；及时升级 runc 与内核；使用 gVisor/Kata 等强隔离运行时。',
    fallback: '异常容器行为检测（EDR/运行时安全）。',
  },
  mistakes: [
    '以为「容器=轻量虚拟机」（共享内核，隔离强度不同）。',
    '为了「方便调试」给 privileged（等于拆隔离）。',
    '挂 docker.sock 做「容器内构建」（把宿主机 Docker 交出去）。',
    '只升内核不升 runc（两条路都要堵）。',
  ],
  terms: ['container-escape', 'sandbox-escape', 'os-privesc', 'k8s-misconfig'],
  relatedTerms: ['sandbox-escape', 'k8s-misconfig', 'os-privesc'],
  pinyin: { full: 'rong qi tao yi', joined: 'rongqitaoyi', initial: 'rqty' },
  related: ['k8s-misconfig', 'sandbox-escape', 'os-privesc'],
  caseDemo: {
    material:
      '场景（演示样例，自有测试集群，授权环境）：\n某 Pod 挂载了宿主机的 docker.sock（演示样例）：\n  volumeMounts: [{ name: sock, mountPath: /var/run/docker.sock }]\n  volumes: [{ name: sock, hostPath: { path: /var/run/docker.sock } }]\n\n攻击步骤：\n1. 在容器内确认 socket 存在：ls -l /var/run/docker.sock（演示样例，只读）\n2. 用该 socket 指挥宿主机 Docker（演示样例，无害：只跑 whoami 容器）：\n   docker -H unix:///var/run/docker.sock run --rm -v /:/host alpine whoami\n3. 输出 root（容器里已是宿主 root 上下文）——挂 / 后即可读写宿主文件\n4. 若不挂 docker.sock 且非特权：第 1 步 socket 不存在（修法即此）\n\n逻辑链自查（硬标准：核到容器隔离机制结构层）：\n输入（容器内可见的 docker.sock）\n→ 机制（docker.sock 是 Docker 守护进程的控制接口；挂进容器后，容器内进程可指挥宿主 Docker——让它起一个挂宿主根目录的容器，就等于以宿主 root 身份读写宿主机文件：隔离被「借道」绕过）\n→ 结果（容器进程拿到宿主 root 能力）✔\n逐字符核对：socket 路径 /var/run/docker.sock 逐字符（路径不符则连不上守护进程）✔\n   hostPath 的 path 逐字符与宿主机实际 socket 路径一致 ✔\n   挂载目标 -v /:/host 逐字符（挂的不是 / 则读不到全盘）✔\n   前提核对（机制层）：容器挂了这个 socket——若不挂，第 1 步就失败（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，集群/镜像为虚构，非现场运行、非真实系统（仅限自有集群/授权环境，只执行无害命令）。修法对照：不挂 docker.sock（第 1 步失败）+ 非特权 + 只读根文件系统 + drop capability + seccomp。',
    source: 'demo',
  },
  guide: {
    why: '盯「容器与宿主之间的隔离还剩几层」。容器共享内核——隔离是配置出来的，不是天生就有的。判断法：特权？挂了什么？能写 cgroup 吗？capability 有没有 drop？',
    how: '① 看 Pod spec 的权限与挂载；② 看容器内可见的宿主接口；③ 核对 runc/内核版本；④ 修复按「非特权+不挂 socket+只读根+drop capability+seccomp」五件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1405', summary: '容器逃逸防护（成因：特权容器/docker.sock/release_agent/runc 漏洞；教训：非特权+不挂 socket+drop capability+seccomp+升级）', lesson: '非特权+不挂 socket+drop capability+seccomp+升级', source: 'CIS Docker Benchmark / NIST 容器安全指引', credibility: '权威' },
  ],
};

const imageRegistry: InteractiveEntry = {
  id: 'image-registry',
  kind: 'vuln',
  chapter: 14,
  title: '镜像与制品仓库',
  hazard: 4,
  difficulty: 'intermediate',
  scene: ['云'],
  aliases: ['镜像安全', '制品仓库', '镜像残留密钥', '匿名 push'],
  oneLiner:
    '镜像里残留的密钥和源码、带 CVE 的基础镜像、能匿名 push 的仓库、没人验的签名——镜像这一层的卫生没做好，前面构建链的防护就漏在最后一公里。',
  cause:
    '构建镜像时把「构建期才需要的东西」留在了最终镜像里（密钥、源码、构建工具）；基础镜像年久失修（带已知 CVE）；仓库认证不严（可匿名 push → 供应链投毒，另一端接 9.2）；镜像没签名（成品可被掉包）。为什么镜像层容易漏：镜像是一层层叠加的——COPY 进去的东西删了也在下层留痕，所以「删了密钥」不等于「镜像里没有密钥」；仓库的匿名 push 则让「别人能覆盖你的镜像」，这和 9.4 构建链是同一类信任问题、发生在制品端。',
  where: '单阶段构建的 Dockerfile（构建工具/密钥留在最终镜像）；COPY . . 把源码与 .env 带进镜像；多年未更新的基础镜像；允许匿名/弱认证 push 的私有仓库；未做签名校验的准入。',
  kinds: [
    { name: '残留密钥/源码', plain: '镜像层里还在', signal: '层里能翻到 .env/私钥' },
    { name: '基础镜像 CVE', plain: '底座有洞', signal: '扫描器报基础镜像漏洞' },
    { name: '匿名 push', plain: '谁都能覆盖', signal: '无认证 push 成功' },
    { name: '未签名', plain: '成品可被换', signal: '无 cosign 类签名' },
  ],
  signals: ['镜像层里有 .env/私钥/源码', '扫描器报基础镜像 CVE', '仓库匿名 push 成功', '无签名记录'],
  impact: '密钥泄露（联动 8.1/10.2）；已知漏洞进生产（联动 9.1）；供应链投毒（匿名 push 覆盖镜像）；成品被替换（未签名）。',
  verify: [
    '拉自有镜像看层（docker history/层内文件检索）（演示样例，自有镜像/授权仓库）。',
    '跑镜像扫描（Trivy 类）看基础镜像 CVE。',
    '测仓库 push 认证；查签名记录。',
  ],
  protect: {
    root: '多阶段构建（不在最终镜像留构建工具与密钥）；镜像扫描（Trivy 类）；镜像签名（cosign）与准入校验；私有仓库强认证。',
    harden: '最小基础镜像；.dockerignore 排除敏感文件；定期重建。',
    fallback: '仓库 push 审计；镜像变更告警。',
  },
  mistakes: [
    '以为「删了文件就没了」（镜像分层，下层留痕）。',
    '用单阶段构建（构建工具/密钥跟着上线）。',
    '私有仓库弱口令/匿名 push（供应链投毒的入口）。',
    '签了名但准入不校验（签了白签）。',
  ],
  terms: ['image-registry', 'vulnerable-component', 'dependency-confusion'],
  relatedTerms: ['vulnerable-component', 'dependency-confusion', 'container-escape'],
  pinyin: { full: 'jing xiang yu zhi pin cang ku', joined: 'jingxiangyuzhipincangku', initial: 'jxyzpck' },
  related: ['vulnerable-component', 'dependency-confusion', 'container-escape'],
  caseDemo: {
    material:
      '场景（演示样例，自有镜像，授权分析）：\nDockerfile（演示样例）单阶段构建：\n  FROM base-image:latest\n  COPY . /app            ← 把源码、.env 一起拷进去\n  RUN rm /app/.env       ← 以为删了就没了\n  CMD ["/app/server"]\n\n攻击步骤：\n1. 拉取该镜像（演示样例，自有镜像）\n2. 看层历史：docker history <image> → 找到 COPY . /app 那一层\n3. 从该层里取文件：/app/.env 仍在层里（演示样例，只读）\n4. 若用多阶段构建（builder 阶段 COPY，最终阶段只 COPY 产物）：第 3 步在最终镜像里找不到 .env（修法即此）\n\n逻辑链自查（硬标准：核到镜像分层机制结构层）：\n输入（单阶段构建 + COPY . /app + RUN rm .env）\n→ 机制（镜像由层叠加，每层只增不删；rm 只是在新层加「删除标记」，原层里的 .env 仍然存在——拉镜像解层就能取到）\n→ 结果（镜像层里读到 .env 与源码）✔\n逐字符核对：层文件路径 /app/.env 逐字符（路径不符则找不到）✔\n   COPY . /app 的目标路径逐字符（换成别处则文件在别处）✔\n   前提核对（机制层）：文件确实在某一层被 COPY 进去——多阶段构建下该文件只在 builder 阶段，最终镜像不含（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，镜像/Dockerfile 为虚构，非现场运行、非真实系统（仅限自有镜像/授权仓库，只读分析）。修法对照：多阶段构建（第 3 步无 .env）+ .dockerignore + 镜像扫描 + 签名与准入 + 仓库强认证。',
    source: 'demo',
  },
  guide: {
    why: '盯「镜像里到底装了什么」。镜像分层「只增不删」——rm 不等于没有；而仓库认证与签名决定「这份镜像还是不是你的那份」。判断三步：层里有什么、底座带不带洞、仓库谁能推。',
    how: '① 拉镜像看层；② 扫描基础镜像；③ 测 push 认证与签名；④ 修复按「多阶段+扫描+签名+强认证」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1406', summary: '镜像与制品仓库安全（成因：单阶段构建残留密钥/基础镜像 CVE/匿名 push/未签名；教训：多阶段+扫描+签名+强认证）', lesson: '多阶段+扫描+签名+强认证', source: 'CIS Docker Benchmark / SLSA 制品可信', credibility: '权威' },
  ],
};

const serverlessRisk: InteractiveEntry = {
  id: 'serverless-risk',
  kind: 'vuln',
  chapter: 14,
  title: 'Serverless 与 CI/CD',
  hazard: 4,
  difficulty: 'intermediate',
  scene: ['云'],
  aliases: ['Serverless 风险', '函数安全', '事件注入', 'CI 变量泄露'],
  oneLiner:
    'Serverless 把「服务器」藏起来了但没把「密钥」藏好——函数环境变量里放着密钥还打印到日志，事件参数直接拼进 shell/查询，CI 又把密钥暴露给 PR 构建，等于把钥匙挂在函数门口。',
  cause:
    '函数的配置与代码边界容易混：环境变量被当「配置」而不是「秘密」（还被打进日志）；事件参数被当「可信数据」（其实来自外部事件源）；CI 的 PR 构建被当「内部」（PR 来自任何贡献者）；构建缓存被当「无害」（可被投毒）。为什么事件注入等同注入：函数由事件触发（HTTP/对象存储/消息），事件内容就是用户输入——直接拼进 shell 命令或查询语句，和注入类主题的成因一模一样，只是入口换成了「事件」。',
  where: '函数/容器环境变量（密钥）；日志打印（密钥进日志，联动 13.3/8.9）；事件参数拼命令/查询；CI 的 PR 构建（密钥注入）；构建缓存。',
  kinds: [
    { name: '环境变量存密钥', plain: '配置里躺着密钥', signal: '环境变量含密钥且日志可见' },
    { name: '事件注入', plain: '事件参数当指令', signal: '事件字段拼进 shell/查询' },
    { name: 'CI 变量泄露', plain: 'PR 构建拿到密钥', signal: 'PR 工作流注入 secrets' },
    { name: '缓存投毒', plain: '缓存可被写', signal: '未隔离的共享缓存' },
  ],
  signals: ['函数环境变量存密钥且打日志', '事件字段直接拼命令', 'PR 构建能读到 CI 密钥', '构建缓存跨分支共享且未校验'],
  impact: '密钥泄露（云资源接管）；命令/查询注入（函数内执行）；供应链投毒（缓存/构建产物）；横向（函数角色权限过大，联动 14.2）。',
  verify: [
    '检查函数配置与日志（自有账号）（演示样例）。',
    '测事件参数是否被拼进命令/查询（自有函数）。',
    '查 CI 的 PR 构建权限与缓存隔离。',
  ],
  protect: {
    root: '密钥用托管密钥服务；函数最小权限角色；输入严格校验（事件参数当不可信）；CI 分级（PR 不注入密钥）。',
    harden: '日志脱敏（不打印密钥）；构建产物可复现与签名；缓存隔离与校验。',
    fallback: '异常函数调用告警；密钥访问审计。',
  },
  mistakes: [
    '把环境变量当「安全配置」（日志一打就泄露）。',
    '事件参数直接拼命令（和注入类主题同一个错，换了入口）。',
    'PR 构建给密钥（外部贡献者就能读到）。',
    '与 9.4 混（9.4 讲通用构建链原则，本条落到 Serverless 与 PR 具体形态）。',
  ],
  terms: ['serverless-risk', 'build-chain', 'iam-overprivilege'],
  relatedTerms: ['build-chain', 'iam-overprivilege', 'imds-abuse'],
  pinyin: { full: 'serverless yu ci cd', joined: 'serverlessyucicd', initial: 'slyc' },
  related: ['build-chain', 'imds-abuse', 'iam-overprivilege'],
  caseDemo: {
    material:
      '场景（演示样例，自有函数，授权测试）：\n函数处理对象存储事件（演示样例）：\n  def handler(event, context):\n      key = event["key"]                    ← 事件参数（来自外部）\n      os.system("convert /tmp/%s out.pdf" % key)   ← 直接拼进 shell\n  环境变量里放了 DB_PASSWORD，且日志打印了完整环境变量\n\n攻击步骤：\n1. 构造事件把 key 设为（演示样例，无害）：\n   "a.jpg; echo INJECTED > /tmp/pwned"\n2. 函数执行 os.system → 分号后的命令被 shell 执行（演示样例，只写标记文件）\n3. 日志里还能读到 DB_PASSWORD（演示样例，只读确认）\n4. 若：事件参数做白名单校验（只允许文件名正则）+ 密钥用托管服务 + 不打日志\n   → 第 2 步非法字符被拒、第 3 步读不到（修法三面各堵）\n\n逻辑链自查（硬标准：核到事件注入与配置边界机制结构层）：\n输入（事件 key 含 shell 元字符）\n→ 机制（事件参数来自外部事件源=不可信输入；直接拼进 os.system 则元字符被 shell 解释——数据变成了命令）\n→ 结果（注入的命令被执行）✔\n逐字符核对：拼接点 "convert /tmp/%s out.pdf" 的 %s 位置逐字符（参数落在引号外才会被 shell 解释；假设演示样例未加引号）✔\n   分号 ; 作为命令分隔符逐字符（正是它让注入成立）✔\n   前提核对（机制层）：事件参数未做白名单校验——若只允许 [A-Za-z0-9._-]+，第 1 步被拒（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，函数/参数为虚构，非现场运行、非真实系统（仅限自有函数/授权环境，只写无害标记）。修法对照：事件参数白名单（第 1 步被拒）+ 用参数化/不经 shell 的调用 + 密钥托管 + 日志脱敏 + CI 分级。',
    source: 'demo',
  },
  guide: {
    why: '盯「函数的输入来自哪、密钥放在哪」。Serverless 没有「服务器」可管，但事件就是用户输入、环境变量就是配置——两条边界一混，注入与泄露同时发生；CI 那边则是「谁能读到密钥」。',
    how: '① 查环境变量与日志；② 查事件参数是否拼命令/查询；③ 查 PR 构建与缓存隔离；④ 修复按「托管密钥+最小角色+输入校验+CI 分级」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1407', summary: 'Serverless 与 CI/CD 安全（成因：环境变量存密钥+事件注入+PR 构建变量泄露；教训：托管密钥+最小角色+输入校验+CI 分级）', lesson: '托管密钥+最小角色+输入校验+CI 分级', source: 'OWASP Serverless Top 10 / SLSA 供应链框架', credibility: '权威' },
  ],
};

export const ch14Entries: LearningEntry[] = [
  objectStorageMisconfig,
  iamOverprivilege,
  imdsAbuse,
  k8sMisconfig,
  containerEscape,
  imageRegistry,
  serverlessRisk,
];

export default ch14Entries;
