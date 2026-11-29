/**
 * 组件、依赖与供应链 —— 5 条。内容逐字取自 docs/18 v2。
 * 低 1 条（fingerprinting，方法清单）= 形态 A 知识卡 + 3 题 + hazard 不填（「方法清单」角标，同 4.8 先例）；
 * 中 3（vulnerable-component/dependency-confusion/third-party-script-risk）+ 高 1（build-chain）= 形态 B 案例演示 + 指导。
 * templateId：TPL-CHAIN×3 + 不挂×1（vulnerable-component，附理由）+ card×1（fingerprinting，方法清单不挂）。
 * 所有示例材料均为「演示样例」，非现场运行、非真实系统。
 *
 * 术语四档标注（复用引用批次）：cve/cvss = 复用，分类概览批次（批 3，全书通用概念）；
 * rce / waf / rasp = 复用，注入类主题批次；hardcoded-secret / error-disclosure / debug-endpoint = 复用，信息泄露与配置主题批次；
 * supply-chain / third-party-script / sri / csp / frontend-supply-chain = 复用，客户端攻击主题批次。
 */

import type { LearningEntry, CardEntry, InteractiveEntry } from './types';

const vulnerableComponent: InteractiveEntry = {
  id: 'vulnerable-component',
  kind: 'vuln',
  chapter: 9,
  title: '已知 CVE 组件漏洞',
  hazard: 5,
  difficulty: 'intermediate',
  scene: ['Web', '系统'],
  aliases: ['组件已知漏洞', '已知漏洞组件', 'CVE 组件漏洞'],
  oneLiner:
    '第三方组件带着已知公开漏洞被引入项目时——洞不是你写的，但被你引进来了，用户受到的伤害算在你的产品头上。',
  cause:
    '项目依赖的框架/库有公开 CVE（组件名+受影响版本区间可查），引入时没人扫、升级时没人管。为什么别人写的洞算到你头上：用户通过你的产品受到伤害——责任在引入方。洞在组件里，钥匙在你手里（引不引、升不升级由你决定）。还有一条暗线：传递依赖（你没直接引入、而是你的依赖引来的依赖）最容易被忽略——lockfile 里能看到全部。',
  where:
    'pom.xml/package-lock.json 等依赖清单里的直接与传递依赖；框架（Struts2/Spring）、日志组件（Log4j2）、JSON 库（Fastjson）、认证组件（Shiro）、中间件（WebLogic/JBoss/Tomcat）、边界设备（Citrix/Fortinet/Exchange）。',
  kinds: [
    { name: '注入类组件', plain: '日志/模板被输入触发', signal: 'Log4Shell：日志打印用户输入触发 JNDI 查找' },
    { name: '反序列化组件', plain: '字段被当对象还原', signal: 'Fastjson @type、Shiro rememberMe 触发还原' },
    { name: '表达式类组件', plain: '表达式被求值', signal: 'Struts2 OGNL、Spring 表达式注入' },
    { name: '中间件/边界设备', plain: '管理面自身带洞', signal: 'WebLogic 反序列化、边界设备 RCE' },
  ],
  signals: [
    '指纹识别：响应头、Cookie 名、报错页、静态资源路径、favicon 哈希、默认文件暴露组件身份。',
    '版本判定：组件版本落在某 CVE 的受影响区间（不要只看版本号就下结论——可能已打补丁但未改版本号，要做无害验证）。',
    '传递依赖：pom.xml/package-lock.json 里的间接依赖带已知 CVE。',
  ],
  impact:
    'Log4Shell 类直接 RCE（复用 rce）；Fastjson/Shiro 类反序列化 RCE（联动服务端请求与数据解析主题）；边界设备漏洞是实战中极高价值目标；批量组件带洞=批量失守。',
  verify: [
    '指纹识别：响应头、Cookie 名、报错页、静态资源路径、favicon 哈希、默认文件。',
    '版本判定：确认版本落在受影响区间；不只看版本号，做无害验证。',
    '查 CVE：组件名 + 版本查询公开漏洞库，优先验证「无需认证 + 可 RCE」的。',
    '注意间接依赖：传递依赖才最容易被忽略。',
  ],
  protect: {
    root: '建立 SBOM（软件物料清单）；SCA（软件成分分析）工具持续扫描；有补丁及时升级。',
    harden: '无法升级的做虚拟补丁（WAF/RASP，复用，更早主题——注入类主题批次）；下线不再维护的组件。',
    fallback: '依赖变更告警；新 CVE 应急响应流程。',
  },
  mistakes: [
    '只看版本号就下结论（可能已打补丁未改版本号——必须无害验证）。',
    '只扫直接依赖不扫传递依赖。',
    '「不影响就先放着」——漏洞修复窗口期就是攻击窗口期。',
    '升级只升主版本不管小版本区间。',
  ],
  terms: ['vulnerable-component', 'sbom', 'sca', 'transitive-dependency', 'cve', 'cvss', 'rce'],
  relatedTerms: ['fingerprinting', 'sbom', 'sca', 'transitive-dependency', 'waf', 'rasp'],
  pinyin: { full: 'zu jian yi zhi lou dong', joined: 'zujianyizhiloudong', initial: 'zjyzld' },
  related: ['dependency-confusion', 'build-chain', 'fingerprinting'],
  caseDemo: {
    material:
      '场景（演示样例，站点 example.com 的 Java 应用，依赖清单含 Log4j2）：\n1. 指纹识别：报错页格式与依赖清单暴露组件 Log4j2（演示样例）\n2. 版本判定：清单显示版本 2.14.1\n3. 查 CVE：CVE-2021-44228（Log4Shell）的受影响区间为 2.0-beta9 ~ 2.14.1\n4. 判定：2.14.1 落在受影响区间内 → 该组件带已知漏洞\n   （无害验证：向日志入口发送含 ${jndi: 前缀的测试标记观察带外请求——具体载荷不展开，仅无害验证）\n\n逻辑链自查（硬标准：版本号/区间端点/CVE 编号逐字符对上）：\n输入（组件版本 2.14.1）\n→ 机制（该版本落入 CVE-2021-44228 受影响区间）\n→ 结果（判定组件带已知漏洞，需升级）✔\n逐字符核对：版本号 2.14.1 与受影响区间端点 2.14.1 逐字符一致（区间闭端点含 2.14.1，差一个字符如 2.14.11 则判定不同）✔\n           CVE 编号 CVE-2021-44228 与公开记录逐字符一致（格式 CVE-YYYY-NNNNN）✔\n           无害验证仅观察「触发面是否存在」，不展开利用载荷 ✔',
    language: 'plaintext',
    note: '材料为演示样例，版本与编号为公开事实、站点为虚构，非现场运行、非真实系统。修法对照：SCA 扫描发现（第 2 步即告警）+ 升级到区间外版本（2.17.0 类修复版），第 4 步判定不再成立。',
    source: 'demo',
  },
  guide: {
    why: '盯「项目借了什么、借的东西有没有已知洞」。自己写的代码有审查，借来的组件往往直接进生产——引入面就是供应链入口。判断路径固定四步：指纹→版本→查库→无害验证；传递依赖是盲区。',
    how: '① 指纹识别组件（响应头/Cookie/报错页/静态路径）；② 版本判定落区间（不只看版本号）；③ 查 CVE 优先「免认证+RCE」；④ 修复按「SBOM+SCA 持续扫描+及时升级+虚拟补丁兜底」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-901', summary: 'Log4Shell（CVE-2021-44228）公开记录（成因：日志组件处理用户输入触发 JNDI 查找，组件带已知洞被广泛引入；教训：SCA 扫描 + 及时升级）', lesson: 'SCA 扫描 + 及时升级', source: 'NVD / CVE 公开记录', credibility: '权威' },
  ],
};

const dependencyConfusion: InteractiveEntry = {
  id: 'dependency-confusion',
  kind: 'vuln',
  chapter: 9,
  title: '依赖混淆与投毒',
  hazard: 4,
  difficulty: 'intermediate',
  scene: ['Web', '系统'],
  aliases: ['依赖混淆', '包名混淆', 'Dependency Confusion'],
  oneLiner:
    '内部包名与公共仓库同名且内部源优先级低时，构建会拉到公共仓库的同名包；恶意包被发布到公共仓库，装依赖就是装攻击者的代码。',
  cause:
    '包管理器按包名找包、按源优先级取包——不认「这是谁家的」。两条路中招：① 依赖混淆——内部包无作用域前缀（如 utils）且公共源优先级高，攻击者在公共仓库发同名包更高版本，构建时被拉走；② 依赖投毒——恶意代码藏进公共仓库的正常包名里（仿名包、被劫持的维护者账号），谁装谁中招。为什么同名包会被拉走：像同名快递送错家——收件人只看名字不核对来路，名字对上就签收了。',
  where: '无作用域前缀的内部包名；构建配置里的源优先级；无 lockfile/lockfile 不校验哈希的项目；postinstall 类安装脚本（拉包即执行）。',
  kinds: [
    { name: '依赖混淆', plain: '同名包被公共源截胡', signal: '内部包名可在公共仓库被注册' },
    { name: '依赖投毒', plain: '公共包里藏恶意代码', signal: '仿名包（lodashs 冒充 lodash）、维护者账号被劫持' },
    { name: '安装脚本执行', plain: '拉包即执行代码', signal: '包的 postinstall 脚本带外联行为' },
    { name: 'lockfile 缺失', plain: '版本被解析时抬高', signal: '无 lockfile/哈希锁，构建时拉到别的版本' },
  ],
  signals: [
    '内部包名可在公共仓库检索到同名包。',
    '构建日志显示依赖从公共源拉取（应从私有源）。',
    'lockfile 与实际拉取的包哈希不一致；安装阶段出现意外网络请求。',
  ],
  impact: '构建时即执行攻击者代码（密钥全在场——联动 9.4）；成品被植入后门（下游用户全中招——供应链放大）；凭证泄露（复用 hardcoded-secret 的危害面）。',
  verify: [
    '列出全部内部包名，在公共仓库检索同名包（演示样例，自有资产）。',
    '检查构建配置的源优先级与作用域映射；检查 lockfile 是否存在且校验哈希。',
    '检查依赖的安装脚本（postinstall 类）；核对 lockfile 与实际拉取哈希。',
  ],
  protect: {
    root: '内部包使用作用域前缀（@company/）；配置私有源优先且按作用域映射。',
    harden: '锁定版本与哈希（lockfile）；构建时校验完整性；安装脚本审阅/禁用。',
    fallback: '依赖变更告警；构建产物出站流量审计。',
  },
  mistakes: [
    '以为「包名没人用过」（公共仓库谁先注册谁拥有）。',
    'lockfile 提交了但构建时不校验哈希（锁了版本没锁内容）。',
    '只防混淆不防投毒（作用域前缀防不住仿名包与账号劫持）。',
    '私有源配了但优先级低于公共源（配置顺序就是信任顺序）。',
  ],
  terms: ['dependency-confusion', 'dependency-poisoning', 'supply-chain'],
  relatedTerms: ['dependency-poisoning', 'supply-chain', 'hardcoded-secret'],
  pinyin: { full: 'yi yi hun xiao', joined: 'yiyihunxiao', initial: 'yyhx' },
  related: ['dependency-poisoning', 'build-chain', 'vulnerable-component'],
  caseDemo: {
    material:
      '场景（演示样例，公司构建系统依赖清单含内部包 utils（无作用域前缀））：\n服务端逻辑（演示样例）：包管理器按名字解析，公共源优先级高于私有源\n\n攻击步骤：\n1. 攻击者在公共仓库发布同名包 utils@9.9.9（演示样例，虚构包名与版本）\n2. 构建时解析依赖 utils：公共源优先 → 拉取 utils@9.9.9（公共仓库的攻击者包）\n3. 该包的安装脚本在构建环境执行 → 攻击者代码进入构建（凭证在场，联动 9.4）\n\n逻辑链自查（硬标准：包名/版本/源优先级逐字符对上）：\n输入（构建依赖声明 utils，无作用域前缀）\n→ 机制（包管理器按包名解析、按源优先级取——公共源高时取到同名公共包）\n→ 结果（构建拉取并执行攻击者代码）✔\n逐字符核对：包名 utils 与公共仓库同名包逐字符一致（大小写/拼写全同才算同名）✔\n           版本 9.9.9 与拉取结果逐字符一致 ✔\n           （若内部包名为 @company/utils，公共仓库无法注册同名——第 2 步不成立）✔',
    language: 'plaintext',
    note: '材料为演示样例，包名与版本为虚构，非现场运行、非真实系统。修法对照：作用域前缀（公共仓库无同名可注册）+ 私有源优先（第 2 步拉私有源）+ lockfile 哈希锁（版本与内容钉死）。',
    source: 'demo',
  },
  guide: {
    why: '盯「包从哪来、名字认不认家」。包管理器只认名字不认来路——名字对上就签收（同名快递送错家）。两条防线缺一不可：作用域前缀防混淆、lockfile+完整性校验防投毒。',
    how: '① 内部包名公共检索（同名即风险）；② 源优先级与作用域映射核查；③ lockfile 与哈希校验、安装脚本审阅；④ 修复按「作用域前缀+私有源优先+lockfile+完整性校验」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-902', summary: '依赖混淆（Dependency Confusion）公开研究（成因：内部包名与公共仓库同名且源优先级不当；教训：作用域前缀 + 私有源优先 + lockfile 哈希锁）', lesson: '作用域前缀 + 私有源优先 + lockfile 哈希锁', source: '公开安全研究', credibility: '社区' },
  ],
};

const thirdPartyScriptRisk: InteractiveEntry = {
  id: 'third-party-script-risk',
  kind: 'vuln',
  chapter: 9,
  title: '第三方脚本与 CDN 风险',
  hazard: 4,
  difficulty: 'intermediate',
  scene: ['Web'],
  aliases: ['第三方脚本风险', 'CDN 风险', '脚本交付劫持', 'JSONP 劫持'],
  oneLiner:
    '页面引入无完整性校验的第三方脚本或用公共 CDN 加载库时，脚本交付链一被劫持，所有访客都执行攻击者的代码。',
  cause:
    '统计、客服、广告、公共库都用「外链 script」加载——每个页面都从同一个地方拿代码，但拿的时候没人核对「这份代码是不是原件」（无 SRI）。CDN/脚本源一旦被劫持或被篡改，坏代码随正常页面分发到每个用户浏览器。JSONP 接口是另一个口：callback 包一层就输出数据，任意网页都能调，数据被别的网站偷偷带走。为什么 CDN 被换全站都中招：脚本源是公共取货点——一份坏货，全站分发；不是某个页面的问题，是取货渠道的问题。',
  where: '无 integrity 属性的第三方 <script>（统计/客服/广告）；公共 CDN 加载的库（cdn.example.com/lib.js）；JSONP 接口（?callback=）；前端构建产物里的外链资源。',
  kinds: [
    { name: '无 SRI 引入', plain: '拿脚本不验货', signal: '<script src> 无 integrity 属性' },
    { name: '公共 CDN 依赖', plain: '库从公共渠道拿', signal: '关键库从公共 CDN 加载' },
    { name: 'JSONP 劫持', plain: '数据被任意网页调走', signal: '?callback= 接口无来源校验' },
    { name: '交付链劫持', plain: '源头被换', signal: 'CDN/脚本源被篡改后所有页面带毒' },
  ],
  signals: [
    '页面引入无 SRI 的第三方 JS（统计、客服、广告）。',
    '使用公共 CDN 加载关键库。',
    'JSONP 接口可被任意站点调用（数据泄露）。',
  ],
  impact: '全站用户执行恶意脚本（等于给每个访客注入恶意代码——联动客户端攻击主题 XSS 的危害面）；用户数据经 JSONP 外带；页面被挂马/挖矿/钓鱼。',
  verify: [
    '清点全部第三方脚本引入（演示样例，自有资产），检查有无 integrity 属性。',
    '测 JSONP：任意站点发起 ?callback= 调用，看是否返回用户数据。',
    '评估脚本源集中度（一个 CDN 服务多少页面）。',
  ],
  protect: {
    root: 'SRI 校验（integrity 属性——内容一变浏览器即拒执行）；关键库自托管。',
    harden: 'CSP 限制脚本源（复用，更早主题——客户端攻击主题批次）；JSONP 改 CORS + 鉴权。',
    fallback: '脚本内容变更监控；第三方源安全评估。',
  },
  mistakes: [
    '以为「大厂 CDN 就安全」（投毒/劫持的目标恰恰是高价值公共源——联动 2.10 前端供应链的教训）。',
    'SRI 只加不定期更新（内容一更新 integrity 就失效，要有更新流程）。',
    'JSONP「内部接口没事」（任意网页都能调，不分内外）。',
    '治了 XSS 却留着脚本口子（输出编码管不了「合法引入的恶意脚本」）。',
  ],
  terms: ['json-hijacking', 'third-party-script', 'sri', 'supply-chain', 'csp'],
  relatedTerms: ['sri', 'json-hijacking', 'supply-chain'],
  pinyin: { full: 'di san fang jiao ben yu cdn feng xian', joined: 'disanfangjiaobenyucdnfengxian', initial: 'dsfjbycdfx' },
  related: ['dependency-poisoning', 'json-hijacking', 'frontend-supply-chain'],
  caseDemo: {
    material:
      '场景（演示样例，站点 example.com 的页面引入第三方库）：\n页面引用（演示样例）：\n  <script src="https://cdn.example.com/lib.js"></script>\n  ——无 integrity 属性（不验货）\n\n攻击步骤：\n1. CDN 交付链被劫持/库文件被替换（演示样例：该文件被换成带恶意脚本的版本）\n2. 用户访问页面 → 浏览器从 cdn.example.com 拉取 lib.js → 恶意脚本随页面执行\n3. 所有引入该库的页面、所有访客均受影响（一次劫持、全站分发）\n\n逻辑链自查（硬标准：script 标签属性与目标 URL 逐字符对上）：\n输入（页面引入无 integrity 的第三方脚本）\n→ 机制（浏览器无完整性校验依据，源上的内容是什么就执行什么）\n→ 结果（被替换的脚本在全站用户浏览器执行）✔\n逐字符核对：src 属性值 https://cdn.example.com/lib.js 与实际请求 URL 逐字符一致 ✔\n           integrity 属性缺失确认（若加了 integrity，内容一变第 2 步即被浏览器拒执行）✔\n           JSONP 变体：?callback= 参数名逐字符——任意来源可携带该参数调用 ✔',
    language: 'plaintext',
    note: '材料为演示样例，站点与脚本为虚构，非现场运行、非真实系统。修法对照：SRI（integrity 属性，第 2 步浏览器校验失败拒执行）+ 关键库自托管（不依赖公共源）+ CSP 限源（第 2 步非白名单源被拒）。',
    source: 'demo',
  },
  guide: {
    why: '盯「脚本从哪来、拿的时候验不验货」。脚本源是公共取货渠道——渠道一坏，全站带毒。SRI 是验货单：内容对不上就不执行。与 2.10 分工：2.10 讲装进项目的组件被投毒（装的时候），本条讲运行时拉取的脚本被换（拿的时候）。',
    how: '① 清点第三方脚本与 SRI 覆盖；② JSONP 任意来源调用测试；③ 评估源集中度；④ 修复按「SRI+自托管+CSP 限源+JSONP 改 CORS」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-903', summary: 'Subresource Integrity 规范（成因：外链脚本无完整性校验；教训：SRI + 自托管 + CSP 限源）', lesson: 'SRI + 自托管 + CSP 限源', source: 'W3C Subresource Integrity 规范', credibility: '权威' },
  ],
};

const buildChain: InteractiveEntry = {
  id: 'build-chain',
  kind: 'vuln',
  chapter: 9,
  title: 'CI/CD 与构建链安全',
  hazard: 5,
  difficulty: 'advanced',
  scene: ['系统', 'Web'],
  aliases: ['构建链安全', 'CI/CD 安全', '供应链投毒', '构建安全'],
  oneLiner:
    'CI 变量里存着长期云凭证、构建脚本执行着来自 PR 的代码时——攻击者动一根手指头（提个 PR），密钥和成品都到了他手里。',
  cause:
    '构建链是「代码→拉依赖→编译→测试→打包→发布」的流水线，每一环都带着信任：构建环境有密钥（CI 变量）、构建执行代码（PR 的脚本）、成品被所有人信任（部署即上线）。三个口子：① 凭证面——CI 变量存长期云凭证（密钥在场）；② 执行面——构建脚本执行来自 PR 的代码（如 pull_request_target 事件以仓库权限运行外来代码）；③ 制品面——制品仓库可匿名上传、镜像未签名（成品可被掉包）。为什么构建环境是黄金目标：在流水线上动手脚，比在成品上动手脚划算——密钥全在场、产物全被信任，一处投毒、下游全中。',
  where: 'CI 变量/密钥管理；workflow 触发配置（pull_request_target 滥用）；制品仓库权限；镜像签名与校验；构建脚本（执行外来代码）。',
  kinds: [
    { name: '长期凭证暴露', plain: 'CI 里存永久密钥', signal: 'CI 变量存云 AK/SK 等长期凭证' },
    { name: 'PR 构建注入', plain: '外来代码跑在有密钥的环境', signal: 'pull_request_target 执行 PR 里的脚本' },
    { name: '制品仓库暴露', plain: '谁都能传制品', signal: '制品仓库可匿名上传/覆盖' },
    { name: '镜像未签名', plain: '成品可被掉包', signal: '部署的镜像无签名校验' },
  ],
  signals: [
    'CI 变量中存长期云凭证。',
    '构建脚本执行来自 PR 的代码（pull_request_target 滥用）。',
    '制品仓库可匿名上传；镜像未签名。',
  ],
  impact: '构建密钥泄露（云资源接管——联动 8.1 硬编码密钥的危害面）；成品被植入后门（供应链放大——所有下游用户全中招）；攻击者持久化在构建环境。',
  verify: [
    '审查 CI 配置（演示样例，自有资产）：变量里有无长期凭证；PR 构建用什么事件触发、是否隔离。',
    '测试制品仓库匿名上传/覆盖；检查镜像签名校验是否开启。',
    '评估构建环境的出站限制与权限边界（最小权限）。',
  ],
  protect: {
    root: 'CI 使用短期凭证（OIDC 联邦）+ 最小权限；PR 构建隔离且不注入密钥。',
    harden: '制品签名与校验；构建环境最小化（无多余工具/网络）。',
    fallback: '构建产物出站流量审计；制品仓库权限定期复核。',
  },
  mistakes: [
    '密钥图省事放 CI 变量长期存（应短期联邦换取）。',
    '以为「PR 构建是隔离的」（pull_request_target 以仓库权限运行——事件模型要逐个核对）。',
    '制品签了名但部署时不校验（签了白签）。',
    '只防代码仓库不防构建环境（构建环境是第二代码库）。',
  ],
  terms: ['build-chain', 'dependency-poisoning', 'hardcoded-secret', 'waf'],
  relatedTerms: ['dependency-poisoning', 'hardcoded-secret', 'supply-chain', 'waf', 'rasp'],
  pinyin: { full: 'gou jian lian an quan', joined: 'goujianlianquan', initial: 'gjlaq' },
  related: ['dependency-confusion', 'vulnerable-component', 'hardcoded-secret'],
  caseDemo: {
    material:
      '场景（演示样例，代码托管平台的 CI workflow 配置）：\nworkflow 逻辑（演示样例）：\n  on: pull_request_target     ← 以仓库权限运行（不是隔离的 pull_request）\n  steps:\n    - checkout PR 代码\n    - run: ./build.sh         ← 执行 PR 里的构建脚本\n    - env: CLOUD_KEY=${{ secrets.CLOUD_KEY }}   ← 长期云凭证注入环境\n\n攻击步骤：\n1. 攻击者提交恶意 PR：build.sh 里读取 CLOUD_KEY 外传（演示样例，虚构）\n2. workflow 以仓库权限运行该脚本 → 凭证从构建环境外传\n3. 攻击者用凭证接管云资源（供应链入口→实际损害）\n\n逻辑链自查（硬标准：事件名/变量名/引用逐字符对上）：\n输入（恶意 PR 的构建脚本，跑在注入了凭证的构建环境）\n→ 机制（pull_request_target 触发的构建执行了 PR 代码且环境有长期凭证——信任传递断裂）\n→ 结果（凭证外传，云资源失守）✔\n逐字符核对：事件名 pull_request_target 逐字符（与 pull_request 是不同事件——写成 pull_request 则第 2 步权限模型不同，构造不成立）✔\n           变量名 CLOUD_KEY 的引用与定义逐字符一致 ✔\n           （修法对照：改 pull_request 事件+不注入 secrets，第 2 步无凭证可外传）✔',
    language: 'plaintext',
    note: '材料为演示样例，workflow 与凭证为虚构，非现场运行、非真实系统。修法对照：OIDC 短期凭证（环境无长期密钥）+ PR 构建隔离且不注入密钥（第 2 步拿不到东西）+ 制品签名（成品被换可发现）。',
    source: 'demo',
  },
  guide: {
    why: '盯「构建环境里有什么、外来代码能不能碰到」。构建链是信任传递：代码带进来、密钥在场、成品出去——任何一环断裂都是供应链事故。判断方法就是查三个面：凭证面（长期凭证？）、执行面（外来代码跑在什么权限下？）、制品面（成品签不签名？）。',
    how: '① 审查 CI 变量与触发事件模型（pull_request_target vs pull_request）；② 测制品仓库匿名上传；③ 查镜像签名校验；④ 修复按「短期凭证+最小权限+PR 隔离+制品签名」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-904', summary: 'CI/CD 供应链安全指南（成因：长期凭证 + PR 构建不隔离 + 制品无签名；教训：短期凭证 + 最小权限 + PR 隔离 + 制品签名）', lesson: '短期凭证 + 最小权限 + PR 隔离 + 制品签名', source: 'OWASP CI/CD 安全风险指南', credibility: '权威' },
  ],
};

const fingerprinting: CardEntry = {
  id: 'fingerprinting',
  kind: 'vuln',
  chapter: 9,
  title: '版本识别与指纹方法论',
  difficulty: 'beginner',
  scene: ['Web', '系统'],
  aliases: ['版本识别', '指纹识别', 'Fingerprinting', '版本指纹'],
  oneLiner:
    '用响应头、Cookie 名、路径行为这些特征认出目标用了什么组件和版本——先识别再验证，不盲目打载荷。',
  cause:
    '每个组件都留下可辨认的痕迹（指纹）——响应头（Server、X-Powered-By）、Cookie 名（JSESSIONID、PHPSESSID）、默认页面、报错格式、静态文件哈希。为什么先识别再验证：盲目打利用载荷可能触发告警甚至打断业务——先认出「这是谁、什么版本」，再决定「试什么」，是省力又安全的顺序。识别本身不是漏洞，是方法（06 方法论卡 M03）；但识别出的版本信息若被系统主动暴露（响应头/报错页），那属于信息泄露与配置主题的版本泄露面。',
  where: '被动面——响应头、Cookie 名、默认页面、报错格式、静态文件哈希；主动面——特定路径（/actuator、/wp-login.php）、特定参数行为、TLS 指纹（JA3）、HTTP/2 行为差异。',
  kinds: [
    { name: '被动指纹', plain: '看响应留下的痕迹', signal: 'Server/X-Powered-By 头、Cookie 名、报错格式' },
    { name: '主动指纹', plain: '探测路径与行为', signal: '特定路径可达性、参数行为差异、TLS/HTTP2 特征' },
    { name: '版本判定', plain: '从痕迹推版本', signal: '静态文件哈希、默认页面版本串' },
    { name: '识别原则', plain: '顺序纪律', signal: '先识别再验证，不盲目打 payload' },
  ],
  signals: ['响应头暴露组件与版本', 'Cookie 名暴露技术栈', '特定路径探测出管理端点/默认页面', 'TLS/HTTP 行为差异可区分实现'],
  impact: '识别本身是方法不直接危害——但它是 9.1（查 CVE 的前提）与 8.x（版本泄露被利用）之间的桥梁；识别结果喂给后续验证（有目的的测试，而不是盲目扫描）。',
  verify: [
    '被动收集：响应头、Cookie 名、默认页面、报错格式、静态文件哈希（演示样例，自有资产）。',
    '主动探测：特定路径、参数行为、TLS 指纹（授权环境）。',
    '先识别再验证：识别出组件/版本后再查 CVE、做无害验证——不盲目打 payload。',
  ],
  protect: {
    root: '收敛指纹面（隐藏 Server/X-Powered-By、自定义错误页、改默认 Cookie 名）——这正是信息泄露与配置主题的修法，两面同治。',
    harden: '版本信息不进前端产物；默认页面下线。',
    fallback: '主动扫描行为监测（探测频率告警）。',
  },
  mistakes: [
    '盲目打载荷（先识别再验证是纪律——错误的利用请求可能触发告警或造成业务中断）。',
    '看到版本号就断定有漏洞（可能已打补丁未改版本号——联动 9.1 的无害验证原则）。',
    '只做被动识别不做主动验证（指纹可能误导——报错格式可能被中间件改写）。',
    '混淆「识别方法」与「泄露面」（9.5 是探测方法论，8.x 是系统自己亮版本——修法不同）。',
  ],
  quiz: [
    {
      kind: 'identify',
      material: '响应头含 Server: Apache/2.4.49。',
      question: '这暴露了什么？',
      options: [
        { text: '版本指纹——组件与版本可被识别', correct: true, explain: '正确。响应头是被动指纹面，识别出版本后可查已知漏洞。' },
        { text: '这就是漏洞本身', correct: false, explain: '错误。识别是方法，不是漏洞；版本带洞才是 9.1。' },
        { text: '这是注入', correct: false, explain: '错误。没有数据被当指令。' },
        { text: '这是越权', correct: false, explain: '错误。不涉及权限。' },
      ],
    },
    {
      kind: 'protect',
      material: '四种改法：① 隐藏 Server 头 + 自定义错误页（收敛指纹面）；② 只把版本号改小；③ 加 WAF；④ 不管它。',
      question: '哪个是根治方向？',
      options: [
        { text: '① 收敛指纹面（与信息泄露主题的版本泄露同治）', correct: true, explain: '正确。不留痕迹就无从识别——两面（泄露/探测）同治才闭环。' },
        { text: '② 改小版本号', correct: false, explain: '错误。伪造版本号误导防御方，真版本仍可被行为识别。' },
        { text: '③ 加 WAF', correct: false, explain: '错误。WAF 不管响应头暴露。' },
        { text: '④ 不管', correct: false, explain: '错误。识别是攻击链第一步。' },
      ],
    },
    {
      kind: 'mistake',
      material: '测试同学「识别出组件版本了，直接上公开的利用 payload」。',
      question: '为什么不行？',
      options: [
        { text: '先识别再验证——盲目打载荷可能触发告警或造成业务中断，应先做无害验证', correct: true, explain: '正确。这是方法论纪律（M03 的核心原则）。' },
        { text: 'payload 无效就行', correct: false, explain: '错误。无效 payload 也可能触发防御告警。' },
        { text: '只要授权了就行', correct: false, explain: '错误。授权环境也讲方法，盲打会中断业务。' },
        { text: '版本识别就够了不用验证', correct: false, explain: '错误。可能已打补丁未改版本号（9.1 教训）。' },
      ],
    },
  ],
  terms: ['fingerprinting', 'cve'],
  relatedTerms: ['cve', 'vulnerable-component', 'error-disclosure', 'debug-endpoint'],
  pinyin: { full: 'zhi wen shi bie', joined: 'zhiwenshibie', initial: 'zwsb' },
  related: ['vulnerable-component', 'error-disclosure', 'debug-endpoint'],
  source: 'demo',
  format: 'card',
};

export const ch9Entries: LearningEntry[] = [
  vulnerableComponent,
  dependencyConfusion,
  thirdPartyScriptRisk,
  buildChain,
  fingerprinting,
];

export default ch9Entries;
