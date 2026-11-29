/**
 * API 与微服务 —— 8 条。内容取自 docs/24。
 * 中 7（bola/bfla/mass-assignment-api/websocket-flaw/grpc-exposure/rate-limit-missing/shadow-api）+ 高 1（graphql-flaw）。
 * templateId：TPL-AUTHZ×3（bola/bfla/graphql-flaw）+ TPL-INJECT×1（mass-assignment-api）+ TPL-CHAIN×4（websocket-flaw/grpc-exposure/rate-limit-missing/shadow-api）。
 * 所有示例均为「演示样例」，越权/批量/注入验证仅限自有系统或书面授权测试范围。
 *
 * 术语四档：bola→idor、bfla→vertical-escalation、mass-assignment-api→mass-assignment（条目 id ≠ 术语 id，三个术语均为复用、不新建）；
 * graphql-flaw/websocket-flaw/grpc-exposure/rate-limit-missing/shadow-api 为本条新增术语。
 * 复用批次：idor/vertical-escalation/mass-assignment/cors-misconfig = 访问控制与授权主题批次；
 * rate-limiting/brute-force = 认证与会话主题批次；sql-injection/redos = 注入类/服务端请求与数据解析主题批次；service-exposure/dos = 网络与传输主题批次。
 */

import type { LearningEntry, InteractiveEntry } from './types';

const bola: InteractiveEntry = {
  id: 'bola',
  kind: 'vuln',
  chapter: 15,
  title: 'BOLA（对象级授权缺失）',
  hazard: 5,
  difficulty: 'intermediate',
  scene: ['Web', 'API'],
  aliases: ['BOLA', '对象级授权缺失', 'API 越权', '对象级越权'],
  oneLiner: '接口按 ID 取对象时只查「这个对象存在吗」不查「这个对象是你的吗」——于是换个 ID 就能拿别人的东西，而 API 里换 ID 的位置有五个。',
  cause:
    '服务端用「对象标识」定位资源，但鉴权只做到「登录了吗」没做到「这对象归你吗」。为什么 API 比页面更容易出 BOLA：页面时代「我的订单」列表只显示自己的，攻击者看不到别人的 ID；API 时代 ID 就在请求里（路径/查询/体/节点 ID），改一个数字就行，而且批量接口能一次问 1000 个 ID。工具书原话「是 OWASP API 安全风险第一名」。',
  where: '五类参数位置——① 路径参数（/api/users/1002）；② 查询参数（?userId=1002）；③ 请求体（{"userId":1002}）；④ GraphQL 节点 ID（node(id:"...")）；⑤ 批量接口数组（ids:[1,2,3]）。',
  kinds: [
    { name: '路径参数', plain: '/users/{id} 里的 id', signal: '换 id 为他人 ID，看是否返回他人数据' },
    { name: '查询参数', plain: '?id=', signal: '同上，注意有些端点两种都收' },
    { name: '请求体', plain: '{"id":...}', signal: '改 body 里的 id（常被忽视）' },
    { name: 'GraphQL 节点 ID', plain: '全局 node id', signal: '换 node id 或直接查别的类型 ID' },
    { name: '批量数组', plain: 'ids:[...]', signal: '在数组里混入他人 ID，看是否逐个校验' },
  ],
  signals: ['同一端点换 ID 返回他人数据', '批量接口不逐个校验', 'GraphQL 能按任意 ID 查', '错误信息区分「不存在」与「无权」（可用于枚举）'],
  impact: '批量数据泄露（一次拖上千条）；越权修改/删除；横向（拿到他人身份信息后接认证攻击）；合规事故。',
  verify: [
    '准备两个测试账号（A/B），各建一个对象（演示样例，自有系统）。',
    '五个位置逐个测：路径/查询/体/节点 ID/批量数组——把 A 的标识换成 B 的。',
    '观察是否返回 B 的数据；注意错误信息是否泄露「存在但无权」。',
  ],
  protect: {
    root: '对象级鉴权——每次取对象都校验「归属」而非只校验「登录」；批量接口逐元素校验。',
    harden: '用不可枚举的 ID（UUID）降低猜测面（治标不治本，鉴权才是根治）；错误信息统一（不区分不存在/无权）。',
    fallback: '异常访问模式检测（同一账号短时间内访问大量不同对象 ID）。',
  },
  mistakes: [
    '只测路径参数不测请求体和批量数组（同一端点不同位置鉴权实现常不一致）。',
    '以为「用了 UUID 就安全」（UUID 防猜不防越权——拿到别人的 UUID 照样越）。',
    '把 BOLA 当 4.1 的重复（五个位置的测法 4.1 没讲）。',
    '批量接口只校验「有没有登录」（漏掉逐元素归属）。',
  ],
  terms: ['idor'],
  relatedTerms: ['idor'],
  pinyin: { full: 'dui xiang ji shou quan que shi', joined: 'duixiangjishouquanqueshi', initial: 'dxjsqqs' },
  related: ['idor', 'bfla', 'permission-model'],
  caseDemo: {
    material:
      '场景（演示样例，自有测试系统，两个账号 A/B）：\nA 的发票：GET /api/invoices/1001   （A 的 token）\nB 的发票：GET /api/invoices/1002   （B 的发票 ID）\n\n攻击步骤（五个位置逐个测）：\n1. 路径参数：A 的 token 请求 /api/invoices/1002\n   → 若返回 B 的发票 → BOLA（路径位置）\n2. 查询参数：A 的 token 请求 /api/invoices/download?invoiceId=1002\n   → 若返回 B 的发票文件 → BOLA（查询位置）\n3. 请求体：A 的 token POST /api/invoices/detail  body: {"invoiceId":1002}\n   → 若返回 B 的发票详情 → BOLA（请求体位置）\n4. 批量：A 的 token POST /api/invoices/batch  body: {"ids":[1001,1002]}\n   → 若返回两条（含 B 的）→ BOLA（批量未逐元素校验）\n5. GraphQL：A 的 token 查 { invoice(id:"1002"){ amount } }\n   → 若返回 B 的金额 → BOLA（节点位置）\n\n逻辑链自查（硬标准：核到对象鉴权机制结构层，参数位置/字段名逐字符）：\n输入（A 的有效 token + 改为 B 的对象标识 1002）\n→ 机制（服务端按「对象标识」定位资源；鉴权若只判「token 有效」而不判「对象归属 == token 主体」，则任何有效 token 都能取任意对象）\n→ 结果（A 拿到 B 的对象）✔\n逐字符核对：对象 ID 1002 与 B 的实际对象 ID 逐字符一致（ID 错则 404，无法证明越权）✔\n   参数名在五个位置各自逐字符：路径段 /invoices/1002、查询 invoiceId、请求体键 invoiceId、GraphQL 参数 id、批量数组 ids——五个名字不同，写错任一个则测不到该位置 ✔\n   主体核对：A 的 token 主体与对象 owner==B 逐字符比对（归属不同才叫越权）✔',
    language: 'plaintext',
    note: '材料为演示样例，接口/ID 为虚构，非现场运行、非真实系统（仅限自有系统或授权测试范围）。修法对照：每个位置都做对象归属校验（第 1~5 步均 403）+ 批量逐元素校验 + 错误信息统一。',
    source: 'demo',
  },
  guide: {
    why: '盯「取对象的代码有没有比对归属」。API 把 ID 摆在请求里，改一个数字就能问别人——五个位置要各测一遍，因为鉴权实现常常只在主路径做了、批量/详情/GraphQL 漏了。',
    how: '① 准备双账号；② 五位置逐个换标识；③ 看返回与错误信息；④ 修复按「对象级鉴权+批量逐元素+错误统一」三件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-AUTHZ',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1501', summary: 'API 对象级授权（BOLA）防护（成因：只判登录不判归属；教训：五位置逐一对象级鉴权+批量逐元素）', lesson: '五位置逐一对象级鉴权+批量逐元素', source: 'OWASP API Security Top 10（API1 BOLA）', credibility: '权威' },
  ],
};

const bfla: InteractiveEntry = {
  id: 'bfla',
  kind: 'vuln',
  chapter: 15,
  title: 'BFLA（功能级授权缺失）',
  hazard: 5,
  difficulty: 'intermediate',
  scene: ['Web', 'API'],
  aliases: ['BFLA', '功能级授权缺失', 'API 垂直越权', '管理接口越权'],
  oneLiner: '管理接口和普通接口走同一个网关、只在前端藏起按钮时——前端藏的是「看不见」，不是「调不通」，低权 token 直接调管理接口照样通。',
  cause:
    '鉴权只做在前端（菜单/按钮按角色显示），服务端接口不校验角色；或网关只做「认证」不做「授权」（登录了就能过网关，功能权限留给后端，而后端漏了）。为什么 API 时代端点更多：页面时代你只能点到页面上有的按钮；API 时代端点可可枚举的资产——前端 JS 里的调用、Swagger 文档、移动端包里的 URL、旧版本 /api/v1/，都是端点的来源。端点捡得越多，漏鉴权的概率越大。',
  where: '管理类端点（/api/admin/*）与业务端点同网关；前端 JS 里的接口清单；Swagger/OpenAPI 文档；移动端包内 URL；旧版本 API（联动 15.8）。',
  kinds: [
    { name: '前端 JS', plain: '代码里写着接口', signal: '搜 URL 与请求封装' },
    { name: 'Swagger/OpenAPI', plain: '文档列了全部端点', signal: '直接拿到端点清单与参数' },
    { name: '移动端包', plain: '包里是完整 API 客户端', signal: '反编译提取' },
    { name: '旧版本 API', plain: '/api/v1/ 还在跑', signal: '换版本号试' },
  ],
  signals: ['管理端点与业务端点同域/同网关', '前端 JS 出现未在界面上暴露的接口', 'Swagger 在生产可访问', '/api/v1/ 与 /api/v2/ 同时存活且鉴权不一致'],
  impact: '低权用户执行管理操作（改配置/删数据/发通知）；批量数据导出；配合 BOLA 扩大影响；从普通用户到管理员。',
  verify: [
    '用四类渠道收集端点清单（演示样例，自有系统）。',
    '用低权 token 逐个调用（只读端点优先，写操作只在测试数据上验证）。',
    '记录「低权能调通」的端点。',
  ],
  protect: {
    root: '功能级鉴权（每个端点声明所需角色/权限，服务端强制）；网关统一策略（不能只在前端区分）。',
    harden: '生产关 Swagger/OpenAPI 文档；旧版本及时下线（联动 15.8）。',
    fallback: '低权账号调管理端点的告警。',
  },
  mistakes: [
    '以为「前端藏了按钮就安全」（接口照样通）。',
    '网关只做认证不做授权（过了网关就自由）。',
    '生产留着 Swagger（等于把端点清单公开，联动信息泄露与配置主题）。',
    '只测 /api/v2/ 不测 /api/v1/（旧版本鉴权常更松）。',
  ],
  terms: ['vertical-escalation'],
  relatedTerms: ['vertical-escalation'],
  pinyin: { full: 'gong neng ji shou quan que shi', joined: 'gongnengjishouquanqueshi', initial: 'gnjsqqs' },
  related: ['vertical-escalation', 'bola', 'shadow-api'],
  caseDemo: {
    material:
      '场景（演示样例，自有测试系统）：\n普通用户 A 的 token（role=user，演示样例）\n管理端点：POST /api/admin/users/1002/disable（演示样例）\n前端界面对 role=user 隐藏该按钮，但接口本身只校验「登录」\n\n攻击步骤：\n1. 从 Swagger（或前端 JS）拿到管理端点清单（演示样例）\n2. 用 A 的 token 直接调：POST /api/admin/users/1002/disable\n3. 服务端只校验 token 有效 → 请求成功（低权执行了管理操作）\n   （演示样例：只对测试用户操作，不碰真实数据）\n4. 若服务端做功能级鉴权（该端点要求 role=admin）：第 2 步 403（修法即此）\n\n逻辑链自查（硬标准：核到功能级鉴权机制结构层，路径/方法逐字符）：\n输入（role=user 的 token + 管理端点请求）\n→ 机制（服务端若只做「认证」（token 有效）不做「授权」（角色够不够），则功能边界只存在于前端——前端隐藏是「看不见」，不是「调不通」）\n→ 结果（低权 token 调用管理端点成功）✔\n逐字符核对：端点路径 /api/admin/users/1002/disable 逐字符（路径错则 404，无法证明越权）✔\n   方法 POST 逐字符（GET 可能是另一个只读端点，不构成越权写）✔\n   token 角色声明 role=user 与端点要求的 role=admin 逐字符比对（不同才叫越权）✔',
    language: 'plaintext',
    note: '材料为演示样例，接口/用户为虚构，非现场运行、非真实系统（仅限自有系统或授权测试范围，只对测试数据操作）。修法对照：功能级鉴权（第 2 步 403）+ 生产关 Swagger + 旧版本下线 + 低权调管理端点告警。',
    source: 'demo',
  },
  guide: {
    why: '盯「端点的角色要求有没有在服务端判」。前端隐藏是 UI，服务端鉴权才是边界。API 的端点是「资产」——捡全了才知道哪条漏了。',
    how: '① 四渠道收集端点；② 低权 token 逐调；③ 记录调通的；④ 修复按「功能级鉴权+网关统一+关文档+下线旧版本」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-AUTHZ',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1502', summary: 'API 功能级授权（BFLA）防护（成因：只在前端区分角色/网关只做认证；教训：功能级鉴权+网关统一+关文档+下线旧版本）', lesson: '功能级鉴权+网关统一+关文档+下线旧版本', source: 'OWASP API Security Top 10（API5 BFLA）', credibility: '权威' },
  ],
};

const massAssignmentApi: InteractiveEntry = {
  id: 'mass-assignment-api',
  kind: 'vuln',
  chapter: 15,
  title: '批量赋值（Mass Assignment）',
  hazard: 4,
  difficulty: 'intermediate',
  scene: ['API'],
  aliases: ['批量赋值 API 形态', '请求体直绑', '字段白名单缺失'],
  oneLiner: '后端把请求体直接绑到数据模型时，攻击者能提交「表单里没有、但模型里有」的字段——role、isAdmin、balance、status 就是最值钱的四个。',
  cause:
    'Model(**request.json) 这类「整包绑定」写法把请求体的所有键都当模型属性；框架的自动绑定让「多传的字段」直接生效。为什么 API 更危险：API 的契约就是「请求体是一个对象」——客户端传什么服务端收什么；而 OpenAPI/Swagger 文档会把可提交字段列出来（等于把「能注入哪些字段」抄给攻击者）。表单时代攻击者要靠猜字段名，API 时代文档直接给。',
  where: 'POST/PUT/PATCH 的请求体直绑模型；注册/资料修改接口；订单/支付接口的金额与状态字段；批量更新接口；GraphQL 的 mutation 输入对象。',
  kinds: [
    { name: '提权字段', plain: '改 role/isAdmin', signal: '提交 role=admin 生效' },
    { name: '金额字段', plain: '改 balance/amount', signal: '余额/金额被改' },
    { name: '状态字段', plain: '改 status', signal: '订单状态被置为已完成' },
    { name: '归属字段', plain: '改 ownerId', signal: '对象归属被改到别人/自己' },
  ],
  signals: ['提交表单/界面外字段后数据变化', 'OpenAPI 文档列出敏感字段', '框架用整包绑定'],
  impact: '提权（role/isAdmin）；资金篡改（balance/amount）；流程绕过（status）；归属篡改（ownerId 生 BOLA）。',
  verify: [
    '从文档/代码找可提交字段清单（演示样例，自有系统）。',
    '正常提交 + 多塞一个敏感字段，看是否生效。',
    '只对测试数据验证（不碰真实账户）。',
  ],
  protect: {
    root: 'DTO + 字段白名单；禁止 Model(**request.json)；敏感字段显式排除。',
    harden: '写入前做权限校验（这个字段谁能改）；文档不暴露内部字段。',
    fallback: '敏感字段变更审计告警。',
  },
  mistakes: [
    '用整包绑定（多传的字段自动生效）。',
    '白名单写在前端/文档里（服务端才是边界）。',
    '以为「界面没这个输入框就提交不了」（接口可以直接调）。',
    '与 4.6 混（4.6 是一般形态，本条叠加文档交底与 API 契约）。',
  ],
  terms: ['mass-assignment'],
  relatedTerms: ['mass-assignment'],
  pinyin: { full: 'pi liang fu zhi', joined: 'piliangfuzhi', initial: 'plfz' },
  related: ['mass-assignment', 'bfla', 'bola'],
  caseDemo: {
    material:
      '场景（演示样例，自有测试系统）：\n注册接口 POST /api/users（演示样例）\n正常请求体（界面上只有这两项）：\n  {"username":"alice","password":"Passw0rd!"}\n服务端实现：User(**request.json).save()   ← 整包绑定\n\n攻击步骤：\n1. 正常注册 → 新用户 role=user（默认）\n2. 再注册一个，请求体多塞一个字段（演示样例）：\n   {"username":"mallory","password":"Passw0rd!","role":"admin"}\n3. 服务端整包绑定 → role 被设为 admin（提权成功）\n4. 若用 DTO 白名单（只接收 username/password）：第 3 步 role 被忽略（修法即此）\n\n逻辑链自查（硬标准：核到请求体绑定机制结构层，字段名逐字符）：\n输入（请求体多出的 role 字段）\n→ 机制（整包绑定把请求体每个键都当模型属性——界面上没有的字段，只要模型有这个属性，就被写入；于是「提交什么就存什么」）\n→ 结果（role 从默认 user 变成 admin）✔\n逐字符核对：字段名 role 与模型中角色属性逐字符一致（写成 roleName 则模型无此属性，或落到别处，构造不成立）✔\n   值 admin 与系统角色枚举逐字符一致（写成 administrator 可能不认）✔\n   前提核对（机制层）：服务端整包绑定——若 DTO 只声明 username/password，第 3 步 role 被丢弃（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，接口/字段为虚构，非现场运行、非真实系统（仅限自有系统或授权测试范围，只对测试数据验证）。修法对照：DTO 白名单（第 3 步 role 被忽略）+ 敏感字段显式排除 + 写入权限校验 + 变更审计。',
    source: 'demo',
  },
  guide: {
    why: '盯「请求体的字段是不是都被当成了可写属性」。整包绑定=「提交什么存什么」；而文档会把字段清单交底。判断法：正常请求体 + 多塞一个敏感字段，看数据变不变。',
    how: '① 找整包绑定写法；② 列可提交字段（文档/代码）；③ 塞敏感字段验证；④ 修复按「DTO 白名单+敏感字段排除+写入权限+审计」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-INJECT',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1503', summary: '批量赋值防护（成因：整包绑定模型/文档暴露字段；教训：DTO 白名单+敏感字段排除+写入权限）', lesson: 'DTO 白名单+敏感字段排除+写入权限', source: 'OWASP API Security Top 10（API3）', credibility: '权威' },
  ],
};

const graphqlFlaw: InteractiveEntry = {
  id: 'graphql-flaw',
  kind: 'vuln',
  chapter: 15,
  title: 'GraphQL 缺陷',
  hazard: 4,
  difficulty: 'advanced',
  scene: ['API'],
  aliases: ['GraphQL 缺陷', 'GraphQL 内省', '字段级授权缺失', 'GraphQL DoS'],
  oneLiner: 'GraphQL 把「取什么字段」的决定权交给客户端——内省一开就交出全部类型，字段级授权漏一个就能读到 passwordHash，别名和嵌套还能把限流与资源一起绕掉。',
  cause:
    'GraphQL 的设计是「客户端描述要什么，服务端照单返回」——这个便利带来三个面：内省（{__schema{types{name}}} 暴露全部类型与字段——信息泄露，但只是起点）；字段级授权缺失（能查 user(id:1){email, phone, passwordHash}——对象级鉴权做了，字段级没做）；查询放大（批量查 1000 个对象绕过限流、深度嵌套递归耗尽资源、同一字段用多个别名并发跑）。为什么会漏字段级：REST 时代一个接口返回固定字段，鉴权在接口层做一次就够；GraphQL 时代一个端点返回任意字段组合，鉴权必须下沉到每个字段——没下沉就漏。',
  where: '生产开启内省的 GraphQL 端点；resolver 未做字段级校验的敏感字段（passwordHash/email/phone）；未限深度/复杂度/别名的查询；批量节点查询；mutation 的输入对象（联动 15.3）。',
  kinds: [
    { name: '内省开启', plain: '能列出全部类型', signal: '__schema 查询成功' },
    { name: '字段级越权', plain: '能读敏感字段', signal: '查到 passwordHash 等' },
    { name: '批量查询', plain: '一请求查千条', signal: '数组参数一次取大量节点' },
    { name: '深度嵌套 DoS', plain: '递归耗尽资源', signal: '深层嵌套查询耗时暴涨' },
    { name: '别名滥用', plain: '多别名并发绕频控', signal: '同字段多别名一次发' },
  ],
  signals: ['__schema 可查', '敏感字段在响应里出现', '单请求返回大量对象', '深层查询响应极慢', '大量别名出现在一个请求里'],
  impact: '全量 schema 泄露（攻击面地图）；敏感字段泄露（口令哈希/手机号）；数据批量拖取（绕过限流）；拒绝服务（深度嵌套）。',
  verify: [
    '试内省查询（演示样例，自有系统）。',
    '按 schema 试敏感字段（只读，不修改）。',
    '测深度嵌套与别名并发的资源消耗（小规模，不压垮）。',
  ],
  protect: {
    root: '生产关闭内省；字段级授权（resolver 上按主体判字段）；查询深度/复杂度/别名数量限制。',
    harden: '持久化查询（白名单）；按操作计费式限流。',
    fallback: '异常查询模式告警（大量内省/超深嵌套）。',
  },
  mistakes: [
    '以为「GraphQL 有对象级鉴权就够了」（字段级是另一层）。',
    '生产留着内省（等于公开 schema）。',
    '只限 QPS 不限复杂度（一个深查询顶上千个普通查询）。',
    '忽略别名绕过（一个请求塞很多别名，频控按请求算就失效）。',
  ],
  terms: ['graphql-flaw', 'idor', 'mass-assignment'],
  relatedTerms: ['graphql-flaw', 'idor', 'mass-assignment', 'redos'],
  pinyin: { full: 'graphql que xian', joined: 'graphqlquexian', initial: 'gqx' },
  related: ['bola', 'mass-assignment-api', 'redos'],
  caseDemo: {
    material:
      '场景（演示样例，自有测试系统的 GraphQL 端点 /graphql）：\nA 已登录（普通用户），schema 里有 User 类型含 passwordHash 字段\nresolver 对 user(id) 做了对象级校验，但字段级未过滤\n\n攻击步骤：\n1. 内省（演示样例，只读）：\n   { __schema { types { name fields { name } } } }\n   → 拿到 User 类型的字段清单，看到 passwordHash\n2. 字段级越权（演示样例，只读，查的是测试用户）：\n   { user(id:"1002") { email phone passwordHash } }\n   → 返回 passwordHash（字段级授权缺失）\n3. 别名滥用（演示样例，小规模）：\n   { a1:user(id:"1"){id} a2:user(id:"2"){id} ... }\n   → 一个请求发多个别名的查询，按「请求数」计的限流失效\n4. 若：生产关内省 + 字段级鉴权（passwordHash 只对管理员返回）+ 限别名数量\n   → 第 2 步该字段被置空/拒绝（修法即此）\n\n逻辑链自查（硬标准：核到 GraphQL 字段授权机制结构层，字段名逐字符）：\n输入（内省拿 schema + 敏感字段查询）\n→ 机制（GraphQL 由客户端指定字段集；授权若只在对象/resolver 入口做一次，而没有对「每个字段」按主体判断，则客户端点名敏感字段就能拿到）\n→ 结果（读到 passwordHash 等敏感字段）✔\n逐字符核对：内省字段 __schema 逐字符（写成 _schema 则查询非法）✔\n   敏感字段名 passwordHash 与 schema 中逐字符一致（字段名错则查询报错）✔\n   节点 ID 1002 与目标对象 ID 逐字符一致 ✔\n   前提核对（机制层）：生产未关内省 + resolver 未做字段级过滤——两者任一修好，第 2 步即断（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，端点/schema 为虚构，非现场运行、非真实系统（仅限自有系统或授权测试范围，只读验证、小规模）。修法对照：关内省（第 1 步失败）+ 字段级授权（第 2 步 passwordHash 不返回）+ 限深度/别名（第 3 步受限）。',
    source: 'demo',
  },
  guide: {
    why: '盯「谁能决定返回哪些字段」。GraphQL 把字段决定权给了客户端——所以鉴权必须下沉到字段，服务端还得给「查询本身」设上限（深度/复杂度/别名）。三个面：内省、字段授权、查询放大。',
    how: '① 试内省；② 按 schema 试敏感字段；③ 测深度与别名；④ 修复按「关内省+字段级授权+限深度复杂度别名+持久化查询」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-AUTHZ',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1504', summary: 'GraphQL 安全防护（成因：内省开启/字段级授权缺失/查询放大；教训：关内省+字段级授权+限复杂度）', lesson: '关内省+字段级授权+限复杂度', source: 'OWASP GraphQL Cheat Sheet / GraphQL 官方安全指引', credibility: '权威' },
  ],
};

const websocketFlaw: InteractiveEntry = {
  id: 'websocket-flaw',
  kind: 'vuln',
  chapter: 15,
  title: 'WebSocket 缺陷',
  hazard: 3,
  difficulty: 'intermediate',
  scene: ['API'],
  aliases: ['WebSocket 缺陷', 'Origin 不校验', '长连接安全', 'wss 缺失'],
  oneLiner: 'WebSocket 握手时不看 Origin，任意站点都能连上来；连上后每条消息不再鉴权，等于一次握手换永久通行——和 CSRF 一个道理，只是换成了长连接。',
  cause:
    'WebSocket 的鉴权常只在握手做一次（甚至只靠 Cookie），之后每条消息不再校验；握手不校验 Origin 就等于允许任意站点发起连接（浏览器会带上 Cookie——CSRF 的同一机制）。为什么长连接更危险：HTTP 是「一请求一鉴权」，WebSocket 是一次握手、长期通行——握错一次，后面所有消息都在这个「已授权」通道里发；而且消息内容进了 SQL/命令就是注入（与注入类主题同源）。',
  where: '握手未校验 Origin 的 WebSocket 服务；只靠 Cookie 认证的长连接；消息处理器直接把内容拼 SQL/命令；用 ws:// 而非 wss:// 的部署。',
  kinds: [
    { name: 'Origin 不校验', plain: '任意站点可连', signal: '跨站握手成功' },
    { name: '消息无鉴权', plain: '连上就能发指令', signal: '连接后任意消息被接受' },
    { name: '消息注入', plain: '内容拼进查询/命令', signal: '消息体含 SQL/命令片段' },
    { name: '明文 ws', plain: '通道未加密', signal: '使用 ws://' },
  ],
  signals: ['握手响应不校验 Origin', '连接建立后任意消息被处理', '消息内容直接进查询', '部署用 ws://'],
  impact: '越权指令（借受害者连接发操作——CSRF 版）；数据泄露（订阅他人频道）；注入（消息内容进 SQL/命令）；中间人（明文 ws，联动 12.1）。',
  verify: [
    '用非同源页面发起握手（演示样例，自有系统），看是否成功。',
    '连接后发消息，看是否逐条鉴权。',
    '检查消息处理是否拼查询；检查是否 wss://。',
  ],
  protect: {
    root: '握手校验 Origin 与 token；每条消息做身份与权限校验。',
    harden: '消息 schema 校验与限流；使用 wss://。',
    fallback: '异常连接来源与异常消息模式告警。',
  },
  mistakes: [
    '只在握手鉴权（之后每条消息都信）。',
    '不校验 Origin（任意站点可连，等于 CSRF）。',
    '消息内容直接拼 SQL/命令（注入换了通道）。',
    '用 ws://（明文，链路可嗅探）。',
  ],
  terms: ['websocket-flaw', 'cors-misconfig'],
  relatedTerms: ['websocket-flaw', 'cors-misconfig', 'sql-injection'],
  pinyin: { full: 'websocket que xian', joined: 'websocketquexian', initial: 'wqx2' },
  related: ['cors-misconfig', 'sql-injection', 'graphql-flaw'],
  caseDemo: {
    material:
      '场景（演示样例，自有测试系统的 WebSocket 服务 ws://example.com/ws）：\n握手仅校验 Cookie（已登录即可），不校验 Origin\n连接建立后，消息 {"action":"delete","id":1002} 直接被执行\n\n攻击步骤：\n1. 攻击者在自己站点放脚本（演示样例，授权测试站）：\n   new WebSocket("ws://example.com/ws")   ← 浏览器会带上 example.com 的 Cookie\n2. 因服务端不校验 Origin → 握手成功（建立的连接带着受害者的登录态）\n3. 发消息 {"action":"delete","id":1002} → 服务端照样执行（消息不二次鉴权）\n4. 若：握手校验 Origin 白名单 + 每条消息校验主体权限 + wss://\n   → 第 2 步握手被拒（修法即此）\n\n逻辑链自查（硬标准：核到握手与消息鉴权机制结构层，字段逐字符）：\n输入（跨站发起的 WebSocket 握手 + 后续消息）\n→ 机制（WebSocket 握手是 HTTP Upgrade 请求，浏览器自动附带目标域 Cookie；若服务端不校验 Origin，则「谁发起的」不设限——任意站点借受害者登录态建立连接；连接一旦建立，后续消息不再经过握手级鉴权）\n→ 结果（攻击者借受害者连接执行删除指令）✔\n逐字符核对：握手 URL ws://example.com/ws 逐字符（路径错则 404 或无 Upgrade）✔\n   消息动作名 "delete" 与处理器支持的动作逐字符一致（写错则不执行）✔\n   对象 id 1002 与目标对象逐字符一致 ✔\n   前提核对（机制层）：握手未校验 Origin——若校验白名单，跨站握手被拒（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，域名/动作/ID 为虚构，非现场运行、非真实系统（仅限自有系统或授权测试范围）。修法对照：握手校验 Origin（第 2 步被拒）+ 每条消息鉴权（第 3 步拒绝）+ wss:// + 消息 schema 校验。',
    source: 'demo',
  },
  guide: {
    why: '盯「握手一次能管多久」。HTTP 一请求一鉴权，WebSocket 一次握手长期通行——握手的门槛（Origin/token）与消息的门槛（每条鉴权）都要有，缺一个就是 CSRF 版越权或注入通道。',
    how: '① 测跨站握手；② 测消息是否逐条鉴权；③ 查消息处理是否拼查询；④ 修复按「Origin+token+每条消息鉴权+wss+schema 校验」五件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1505', summary: 'WebSocket 安全防护（成因：Origin 不校验/消息无鉴权/消息注入/明文 ws；教训：Origin+token+逐条鉴权+wss）', lesson: 'Origin+token+逐条鉴权+wss', source: 'OWASP WebSocket 安全指引', credibility: '权威' },
  ],
};

const grpcExposure: InteractiveEntry = {
  id: 'grpc-exposure',
  kind: 'vuln',
  chapter: 15,
  title: 'gRPC / 内部接口暴露',
  hazard: 4,
  difficulty: 'intermediate',
  scene: ['API', '云'],
  aliases: ['gRPC 暴露', '内部接口暴露', 'gRPC 反射', '服务间无认证'],
  oneLiner: '内部服务默认「内网都是自己人」——gRPC 反射一开就把全部方法列出来，内部服务一出网就是零认证的裸接口，服务间调用也不验对方是谁。',
  cause:
    '微服务的信任假设是「内网可信」：gRPC 反射用于调试（生产开着等于公开方法清单）；内部服务图省事直接暴露公网且无认证；服务间调用只靠网络位置（在内网就放行）而非身份。为什么内部接口一破就全破：它们假设「攻击者进不来」，所以认证与限流往往没做——一旦边界被穿透（网段打通、容器逃逸、SSRF 打到内网），这些接口就是零防护。',
  where: '开启反射的 gRPC 服务；直接暴露公网的内部服务；服务间调用不做 mTLS/身份校验；管理面/调试面内部接口（联动 8.6）。',
  kinds: [
    { name: '反射开启', plain: '能列出全部方法', signal: '反射请求返回服务与方法清单' },
    { name: '内部服务出网', plain: '内网接口公网可达', signal: '内部服务端口在公网开放' },
    { name: '服务间无认证', plain: '内网就放行', signal: '不带凭证也能调' },
  ],
  signals: ['反射请求有响应（列出 service/method）', '内部服务端口公网可达', '服务间调用不带身份凭证'],
  impact: '内部能力被直接调用（绕过网关的业务校验）；内部数据泄露；作为横向跳板（联动 11.6）；调试/管理方法被利用。',
  verify: [
    '对自有 gRPC 端点发反射请求，看是否返回方法清单（演示样例，自有系统/授权环境）。',
    '检查内部服务是否出网（资产测绘）。',
    '检查服务间是否 mTLS/带身份。',
  ],
  protect: {
    root: '关闭反射；mTLS 或服务网格身份；网关统一鉴权。',
    harden: '内部服务不出网（网络策略）；服务间最小权限。',
    fallback: '内部接口调用审计与异常告警。',
  },
  mistakes: [
    '生产开反射「方便调试」（等于公开方法清单）。',
    '以为「内网就不用认证」（边界一破全裸）。',
    '服务间只靠网络位置鉴权（容器/网段打通即失效）。',
    '与 4.x 混（那是用户接口，本条是服务间）。',
  ],
  terms: ['grpc-exposure', 'service-exposure'],
  relatedTerms: ['grpc-exposure', 'service-exposure', 'vertical-escalation', 'k8s-misconfig'],
  pinyin: { full: 'grpc yu nei bu jie kou bao lu', joined: 'grpcyuneibujiekoubaolu', initial: 'gyncjkbl' },
  related: ['service-exposure', 'bfla', 'k8s-misconfig'],
  caseDemo: {
    material:
      '场景（演示样例，自有测试环境的 gRPC 服务，授权自查）：\n服务 internal.UserService 在 50051（演示样例）监听，开启了反射\n且该端口从测试网段可达（模拟「内部服务出网」）\n\n攻击步骤：\n1. 发反射请求（演示样例，只读）：\n   grpcurl -plaintext <自有主机>:50051 list\n   → 返回 internal.UserService（服务名被列出）\n2. 列方法：grpcurl -plaintext <自有主机>:50051 list internal.UserService\n   → 列出 GetUser/ListUsers/DeleteUser 等方法\n3. 直调（演示样例，只调只读方法）：\n   grpcurl -plaintext -d \'{"id":"1002"}\' <自有主机>:50051 internal.UserService/GetUser\n   → 返回数据（无需任何身份凭证）\n4. 若：关闭反射 + mTLS/网关鉴权 + 内部不出网\n   → 第 1 步无方法清单、第 3 步被拒（修法即此）\n\n逻辑链自查（硬标准：核到 gRPC 反射与服务身份机制结构层）：\n输入（可达的 gRPC 端口 + 开启反射 + 无认证）\n→ 机制（gRPC 反射是「自描述」服务——客户端可问出全部服务与方法名；若端口可达且无身份校验，则任何客户端都能按方法清单直接调用，不经过任何网关的业务校验）\n→ 结果（内部方法被直接调用）✔\n逐字符核对：端口 50051 与服务监听端口逐字符一致（端口错则连不上）✔\n   服务名 internal.UserService 与方法名 GetUser 逐字符（名字错则 gRPC 返回 UNIMPLEMENTED，无法证明可达）✔\n   前提核对（机制层）：反射开启 + 无 mTLS——若关反射，第 1 步无清单；若 mTLS，第 3 步握手失败（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，服务/端口/方法为虚构，非现场运行、非真实系统（仅限自有系统或授权环境，只调只读方法）。修法对照：关反射（第 1 步失败）+ mTLS/网关鉴权（第 3 步被拒）+ 内部服务不出网。',
    source: 'demo',
  },
  guide: {
    why: '盯「内部接口的信任假设」。微服务默认「内网可信」——所以认证、限流往往没做。判断法：能不能列出方法（反射）、能不能直连（出网）、调用要不要身份（mTLS）。',
    how: '① 测反射；② 资产测绘看内部服务出网；③ 查服务间身份；④ 修复按「关反射+mTLS+网关统一鉴权+不出网」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1506', summary: 'gRPC 与内部服务安全（成因：反射开启/内部服务出网/服务间无认证；教训：关反射+mTLS+不出网+网关鉴权）', lesson: '关反射+mTLS+不出网+网关鉴权', source: 'gRPC 官方安全指引 / OWASP 微服务安全', credibility: '权威' },
  ],
};

const rateLimitMissing: InteractiveEntry = {
  id: 'rate-limit-missing',
  kind: 'vuln',
  chapter: 15,
  title: '速率限制缺失',
  hazard: 3,
  difficulty: 'intermediate',
  scene: ['API'],
  aliases: ['速率限制缺失', '接口限流缺失', '短信轰炸', '批量拖数据'],
  oneLiner: '短信/邮件发送、登录、查询、导出这几个接口不限流时——短信被人拿去轰炸、登录被人拿去撞库、数据被人一页页拖走、导出配额被人刷爆。',
  cause:
    '接口「默认没有配额」：短信/邮件发送无限流（短信轰炸）；登录无限流（撞库，联动认证与会话主题 3.1）；查询接口可批量拖数据；导出接口无配额。为什么限流是独立防线：认证、权限、加密都管「能不能做」，限流管「能做多快」——很多攻击不违反前三条（都是合法用户、合法权限），只是做得太多：撞库是合法登录、拖数据是合法查询、短信轰炸是合法发送。限流是唯一能拦住「合法但过量」的那道。',
  where: '短信/邮件发送接口；登录/验证码校验接口；列表/搜索/导出接口；LLM 等按量计费的接口（联动 16.5）。',
  kinds: [
    { name: '短信/邮件轰炸', plain: '无限发', signal: '同号/异号高频发送成功' },
    { name: '登录撞库', plain: '无限试', signal: '无失败次数限制' },
    { name: '批量拖数据', plain: '一页页拉', signal: '翻页无上限/无配额' },
    { name: '导出无配额', plain: '反复导', signal: '导出接口无次数限制' },
  ],
  signals: ['同 IP/同账号高频调用成功', '登录失败无锁定', '翻页可无上限遍历', '导出可重复触发'],
  impact: '短信费用被打爆；账号被撞库（联动 3.1）；数据全量泄露（分页拖取）；导出表被反复拉；算力费用失控。',
  verify: [
    '对自有接口做小规模高频调用（演示样例，自有系统，控制量级）。',
    '看有无 429/锁定/验证码/配额提示。',
    '测翻页边界与导出次数。',
  ],
  protect: {
    root: '按用户 + IP + 设备 + 接口多维度限流；配额与告警。',
    harden: '验证码与图形挑战（高危动作）；异常行为检测。',
    fallback: '限流命中告警；费用预算告警。',
  },
  mistakes: [
    '只在网关按 IP 限流（换 IP 就绕，且不认识用户维度）。',
    '只限登录不限发送（短信费用不设防）。',
    '忘了导出与翻页（数据拖取走这两条）。',
    '与 7.6 混（业务限购 vs 接口频控）。',
  ],
  terms: ['rate-limit-missing', 'rate-limiting', 'brute-force'],
  relatedTerms: ['rate-limit-missing', 'rate-limiting', 'brute-force', 'dos'],
  pinyin: { full: 'su lv xian zhi que shi', joined: 'sulvxianzhiqueshi', initial: 'slxzqs' },
  related: ['rate-limiting', 'brute-force', 'dos'],
  caseDemo: {
    material:
      '场景（演示样例，自有测试系统）：\nPOST /api/sms/send  body: {"phone":"138****0001"}（演示样例，虚构号码）\n服务端无任何频率限制\n\n攻击步骤：\n1. 对同一手机号连续调用 50 次（演示样例，自有测试号，小量级验证）：\n   → 50 次全部返回 200（无限流）\n2. 换手机号继续（演示样例，仅自有测试号池）\n   → 证明既无「按号码」限流也无「按调用方」限流\n3. 若：同一号码 60 秒 1 次 + 同一调用方每小时 10 次\n   → 第 2 次起 429（修法即此）\n\n逻辑链自查（硬标准：核到限流机制结构层，字段与维度逐字符）：\n输入（高频调用发送接口）\n→ 机制（限流缺失 = 接口对「调用次数」无任何判定；合法请求（有权限、格式对）在数量上不受约束——成本与骚扰随调用次数线性放大）\n→ 结果（短信被批量发送、费用被打爆）✔\n逐字符核对：接口路径 /api/sms/send 逐字符（路径错则 404，无法证明）✔\n   请求体字段 phone 逐字符（字段名错则参数无效，不触发发送）✔\n   限流维度核对：按「号码」与按「调用方」是两个维度——只做前者可被换号绕、只做后者可被多号打（两维都要）✔\n   前提核对（机制层）：无 429/无锁定——若任一维度限流生效，第 2 步即被挡 ✔',
    language: 'plaintext',
    note: '材料为演示样例，接口/号码为虚构，非现场运行、非真实系统（仅限自有系统或授权测试范围，只用自有测试号、小量级）。修法对照：号码维度 + 调用方维度同时限流（第 2 步 429）+ 验证码挑战 + 费用预算告警。',
    source: 'demo',
  },
  guide: {
    why: '盯「合法请求能发多快」。限流是唯一能拦「合法但过量」的防线——认证/权限/加密都管「能不能」，限流管「多快」。维度要全：用户、IP、设备、接口。',
    how: '① 找无限流的接口（发送/登录/查询/导出）；② 小量级高频测试；③ 看 429/锁定/配额；④ 修复按「多维限流+验证码+行为检测+预算告警」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1507', summary: 'API 限流与配额防护（成因：发送/登录/查询/导出无限流；教训：多维限流+验证码+行为检测+预算告警）', lesson: '多维限流+验证码+行为检测+预算告警', source: 'OWASP API Security Top 10（API4 资源消耗）', credibility: '权威' },
  ],
};

const shadowApi: InteractiveEntry = {
  id: 'shadow-api',
  kind: 'vuln',
  chapter: 15,
  title: '影子 API 与版本管理',
  hazard: 4,
  difficulty: 'intermediate',
  scene: ['API'],
  aliases: ['影子 API', '旧版本 API', '废弃接口', 'API 版本管理'],
  oneLiner: '/api/v1/ 还在跑、测试环境接口连着生产数据、废弃接口没下线——这些「影子 API」是攻击者的侧门：新版本补了鉴权，旧版本没补。',
  cause:
    'API 版本演进留下「历史行李」：旧版本为了兼容不下线（但旧版本的鉴权往往是漏洞修复前的版本）；测试环境图方便连生产数据且公网可达；废弃接口没人认领、也没人删。为什么影子 API 危险：安全修复通常只落在新版本——攻击者降一个版本就绕过了；而且影子 API 常不在资产清单里（没人给它做监控、限流、鉴权）。',
  where: '/api/v1/、/api/v2/ 并存且鉴权不一致；测试/预发环境域名公网可达；文档里已删但服务还活着的端点；移动端老版本还在调的接口。',
  kinds: [
    { name: '旧版本存活', plain: '老接口还在跑', signal: '换版本号有响应' },
    { name: '测试环境暴露', plain: '测试连生产数据', signal: '测试域名可达且数据真实' },
    { name: '废弃未下线', plain: '没人管的老端点', signal: '文档已删但可调' },
  ],
  signals: ['/api/v1/ 可访问且行为与 v2 不同', '测试域名公网可达', '废弃端点仍返回数据'],
  impact: '绕过新版本鉴权（降版本打）；生产数据经测试环境泄露；影子端点无监控无限流（可拖数据）。',
  verify: [
    '枚举版本号（v1/v2/v0/内部版本）（演示样例，自有系统）。',
    '对比新旧版本同一端点的鉴权行为差异。',
    '测测试/预发域名是否可达、是否连真实数据。',
  ],
  protect: {
    root: 'API 资产清单（自动发现）；版本生命周期管理；下线旧版本。',
    harden: '网关统一策略（新老版本同策略）；测试环境不连生产数据、不公网可达。',
    fallback: '影子端点调用告警；资产清单与实测一致性巡检。',
  },
  mistakes: [
    '以为「文档删了就下线了」（服务还在跑）。',
    '只给新版本做鉴权修复（旧版本成侧门）。',
    '测试环境连生产数据且公网可达。',
    '没有资产清单（不知道有多少端点，就管不住）。',
  ],
  terms: ['shadow-api', 'vertical-escalation'],
  relatedTerms: ['shadow-api', 'vertical-escalation', 'service-exposure', 'grpc-exposure'],
  pinyin: { full: 'ying zi api', joined: 'yingziapi', initial: 'yzapi' },
  related: ['bfla', 'service-exposure', 'grpc-exposure'],
  caseDemo: {
    material:
      '场景（演示样例，自有测试系统）：\n新版本 GET /api/v2/invoices/1001 做了对象级鉴权（修复合规）\n旧版本 GET /api/v1/invoices/1001 仍在运行，且鉴权是修复前的（只校验登录）\n\n攻击步骤：\n1. 用 A 的 token 请求 v1 的他人发票（演示样例，只读）：\n   GET /api/v1/invoices/1002\n2. 返回 B 的发票（旧版本未做对象级鉴权——新版本已修的那类问题在旧版本复现）\n3. 若：v1 已下线或与 v2 同策略 → 第 1 步 404/403（修法即此）\n\n逻辑链自查（硬标准：核到版本路由与鉴权机制结构层，路径逐字符）：\n输入（同一 token 请求旧版本路径）\n→ 机制（版本路由把 /api/v1 与 /api/v2 分到不同实现；安全修复只落在新实现——旧实现还是老的鉴权逻辑，于是「换个版本号」就绕过了修复）\n→ 结果（旧版本上越权成功）✔\n逐字符核对：版本路径 /api/v1/invoices/1002 逐字符（v1 与 v2 是不同实现；写成 v3 若不存在则 404，无法证明）✔\n   对象 ID 1002 与 B 的对象逐字符一致 ✔\n   token 主体 A 与对象 owner B 逐字符比对（不同才叫越权）✔\n   前提核对（机制层）：旧版本仍存活且鉴权为修复前——若已下线或同策略，第 2 步即断（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，接口/ID 为虚构，非现场运行、非真实系统（仅限自有系统或授权测试范围，只读验证）。修法对照：下线 v1（第 1 步 404）+ 网关对新老版本统一鉴权策略 + 资产清单巡检 + 测试环境隔离。',
    source: 'demo',
  },
  guide: {
    why: '盯「还有多少没被管的端点」。影子 API 的特征是「不在清单里」——不在清单里就没有监控、没有限流、没有鉴权修复。判断法：换版本号、试测试域名、试文档里删掉的端点。',
    how: '① 枚举版本；② 对比新旧鉴权；③ 测测试环境；④ 修复按「资产清单+生命周期+下线旧版本+网关统一策略」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1508', summary: 'API 资产与版本管理（成因：旧版本存活/测试环境暴露/废弃未下线；教训：资产清单+生命周期+下线+网关统一）', lesson: '资产清单+生命周期+下线+网关统一', source: 'OWASP API Security Top 10（API9 资产管理）', credibility: '权威' },
  ],
};

export const ch15Entries: LearningEntry[] = [
  bola,
  bfla,
  massAssignmentApi,
  graphqlFlaw,
  websocketFlaw,
  grpcExposure,
  rateLimitMissing,
  shadowApi,
];

export default ch15Entries;
