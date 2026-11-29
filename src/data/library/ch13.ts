/**
 * 移动端与客户端应用 —— 7 条。内容取自 docs/22。
 * 低 1（hardening-bypass，方法清单 = CardEntry，hazard 不填、3 题自测，同 4.8/9.5）
 * + 中 5（android-component/client-insecure-storage/client-tls/app-secret-exposure/ios-desktop-client）
 * + 高 1（webview-flaw）。
 * templateId：TPL-CHAIN×6 + card×1（hardening-bypass 方法清单不挂）。
 * 所有示例均为「演示样例」，反编译/抓包/动态调试仅限自有 App 或书面授权范围。
 *
 * 术语四档标注：forced-browsing = 复用，访问控制与授权主题批次；xss/client-storage-leak = 复用，客户端攻击主题批次；
 * tls-misconfig = 复用，密码学与随机数主题批次；hardcoded-secret = 复用，信息泄露与配置主题批次；mitm = 复用，网络与传输主题批次。
 * 注意：13.4 条目 id 为 client-tls，但术语不新建，锚在已落库的 tls-misconfig 上。
 */

import type { LearningEntry, CardEntry, InteractiveEntry } from './types';

const androidComponent: InteractiveEntry = {
  id: 'android-component',
  kind: 'vuln',
  chapter: 13,
  title: 'Android 组件暴露',
  hazard: 4,
  difficulty: 'intermediate',
  scene: ['移动'],
  aliases: ['Android 组件暴露', '组件导出', 'exported 组件', 'ContentProvider 穿越'],
  oneLiner:
    'Activity/Service/Receiver/Provider 标了 exported="true" 时，任何 App 都能调它——本该内部用的页面、服务、数据接口，成了对全设备开放的门。',
  cause:
    'Android 组件默认的对外可见性由 exported 决定；配了 intent-filter 的组件在某些版本默认导出。为什么导出就等于对全设备开放：Android 的组件模型是「谁发 Intent 谁调用」，没有「调用方是哪个 App」的强制校验——只要导出了，恶意 App 就能用同样的 Intent 打进来。ContentProvider 更直接：路径没过白名单就路径穿越读任意文件；PendingIntent 可被恶意 App 劫持；深链接（Deep Link）参数不校验就能越权打开内部页面（联动强制浏览的思路——只是对象从 URL 变成了组件）。',
  where: 'AndroidManifest.xml 中 exported="true" 的组件；带 intent-filter 的 Activity/Service/Receiver；对外 ContentProvider 的 URI 路径；PendingIntent；App Links/Deep Link 入口。',
  kinds: [
    { name: '导出组件', plain: '任意 App 可调', signal: 'manifest 里 exported="true"' },
    { name: 'Provider 穿越', plain: '用 URI 路径读任意文件', signal: 'Provider 路径未白名单' },
    { name: 'PendingIntent 劫持', plain: '借别人的待办 Intent 干活', signal: 'PendingIntent 可变（非 IMMUTABLE）' },
    { name: '深链接越权', plain: '参数不校验打开内部页', signal: 'Deep Link 参数直通内部路由' },
  ],
  signals: ['manifest 里 exported="true" 且无调用方权限校验', 'Provider 接受含 ../ 的路径', 'PendingIntent 未用 FLAG_IMMUTABLE', '深链接参数可改'],
  impact: '越权访问内部页面/服务；任意文件读取（Provider 穿越）；以受害者 App 身份执行操作（PendingIntent）；敏感数据泄露。',
  verify: [
    '反编译（jadx/apktool）看 AndroidManifest.xml 的 exported 与 intent-filter（演示样例，仅限自有/授权 App）。',
    '用 adb shell am start 直接调导出组件，看是否绕过登录。',
    '构造恶意 App 调 ContentProvider（授权测试机），试 ../ 路径。',
  ],
  protect: {
    root: '不必要的组件 exported="false"；ContentProvider 校验调用方权限并限制路径；PendingIntent 用 FLAG_IMMUTABLE。',
    harden: '深链接参数严格校验；组件入口做鉴权；敏感操作用自定义权限保护。',
    fallback: '异常组件调用监控（自有崩溃/审计上报）。',
  },
  mistakes: [
    '以为「不写在桌面图标里就没人调」（导出与图标无关）。',
    'Provider 只校验了前缀没规范化路径（../ 绕）。',
    'PendingIntent 用可变标志（谁都能改里面的 Intent）。',
    '深链接当「营销入口」不做参数校验（越权进内部页）。',
  ],
  terms: ['android-component', 'forced-browsing'],
  relatedTerms: ['forced-browsing', 'webview-flaw', 'client-insecure-storage'],
  pinyin: { full: 'android zu jian bao lu', joined: 'androidzujianbaolu', initial: 'azjbl' },
  related: ['forced-browsing', 'webview-flaw', 'client-insecure-storage'],
  caseDemo: {
    material:
      '场景（演示样例，自有测试 App）：\nAndroidManifest.xml 中（演示样例，虚构包名）\n  <activity android:name=".AdminActivity" android:exported="true">\n    <intent-filter><action android:name="com.demo.OPEN_ADMIN"/></intent-filter>\n  </activity>\nAdminActivity 内部无登录校验（假设登录校验只在启动页）\n\n攻击步骤：\n1. 反编译看到 AdminActivity exported=true 且无权限声明\n2. adb shell am start -n com.demo/.AdminActivity（演示样例，授权测试机）\n3. 页面直接打开（跳过了正常登录流程）\n4. 若 exported="false" 或加了调用方权限：第 2 步报 Permission Denial（拒绝）\n\n逻辑链自查（硬标准：核到组件导出机制结构层）：\n输入（adb am start 指定组件名）\n→ 机制（Android 组件导出后，任何应用（含 adb shell）都能用显式 Intent 启动它；系统不校验「调用方是不是自己人」——导出就是公开）\n→ 结果（内部页面被直接打开，绕过登录）✔\n逐字符核对：组件名 com.demo/.AdminActivity 与 manifest 中 android:name 逐字符一致（包名或类名差一个字符即无法解析组件，第 2 步失败）✔\n   exported="true" 字面逐字符与 manifest 一致（为 false 则拒绝）✔\n   前提核对（机制层）：AdminActivity 自身不做登录校验——若组件入口自己也校验会话，第 3 步仍会被挡（修法之二）✔',
    language: 'plaintext',
    note: '材料为演示样例，包名/组件名为虚构，非现场运行、非真实系统（仅限自有或授权测试 App）。修法对照：exported="false"（第 2 步 Permission Denial）+ 组件入口鉴权 + Provider 路径白名单。',
    source: 'demo',
  },
  guide: {
    why: '盯「manifest 里哪些组件对全设备开放」。Android 的组件模型没有「调用方是谁」的默认校验——exported 就是那扇门的开关。判断路径：反编译 → 看 exported/intent-filter → adb 直调 → 看是否绕过校验。',
    how: '① 反编译列导出组件；② adb 直调测试；③ Provider 路径穿透测试；④ 修复按「exported=false + 调用方权限 + 路径白名单 + PendingIntent IMMUTABLE」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1301', summary: 'Android 组件安全指引（成因：exported 组件无调用方校验/Provider 路径穿越；教训：exported=false+权限校验+路径白名单）', lesson: 'exported=false+权限校验+路径白名单', source: 'OWASP MASVS / Android 官方安全文档', credibility: '权威' },
  ],
};

const webviewFlaw: InteractiveEntry = {
  id: 'webview-flaw',
  kind: 'vuln',
  chapter: 13,
  title: 'WebView 缺陷',
  hazard: 5,
  difficulty: 'advanced',
  scene: ['移动'],
  aliases: ['WebView 缺陷', 'JS 桥', 'addJavascriptInterface', 'WebView 漏洞'],
  oneLiner:
    'WebView 把网页脚本和原生代码连在一起——加载了不可信页面又暴露了 JS 接口时，网页脚本就能调原生能力，XSS 直接升级成原生层的操作。',
  cause:
    'addJavascriptInterface 把原生方法挂到网页的 window 上（网页 JS 可直接调）；加载不可信 URL 且开 JS；file:// 协议能访问本地文件（配合跨域绕过读私有文件）；shouldOverrideUrlLoading 不校验 scheme（intent://、tel:// 可被劫持）。为什么 JS 桥是放大器：普通 XSS 只能偷网页里的东西（Cookie/DOM），JS 桥把原生方法暴露给网页——恶意页面调一下就能读写本地文件、调系统能力。漏洞不在「有 WebView」，在「加载了谁的内容 + 暴露了谁的方法」。',
  where: '加载外部链接/用户内容的 WebView；addJavascriptInterface 暴露的方法；setAllowFileAccess(true) 的实例；shouldOverrideUrlLoading 未做 scheme 白名单；混合开发（H5+原生）的桥接层。',
  kinds: [
    { name: 'JS 桥暴露', plain: '网页能调原生方法', signal: 'addJavascriptInterface 挂了敏感方法' },
    { name: '加载不可信页面', plain: '页面来源不可控', signal: '加载用户输入 URL 且开 JS' },
    { name: 'file 协议访问', plain: '网页能读本地文件', signal: 'setAllowFileAccess(true)' },
    { name: 'scheme 劫持', plain: '跳转协议被利用', signal: 'intent://、tel:// 未校验' },
  ],
  signals: ['addJavascriptInterface 存在且方法敏感', 'WebView 加载外部 URL', 'setAllowFileAccess(true)', 'shouldOverrideUrlLoading 无白名单'],
  impact: '网页脚本读本地文件；调原生能力（发短信/读通讯录/执行命令——取决于暴露了什么）；配合深链接从外部触发；XSS 升级为原生层攻击。',
  verify: [
    '反编译找 addJavascriptInterface/setAllowFileAccess/shouldOverrideUrlLoading（演示样例，自有/授权 App）。',
    '在授权测试站构造页面调用暴露的 JS 方法（无害验证）。',
    '测 file:// 与自定义 scheme 跳转是否被拦。',
  ],
  protect: {
    root: '不加载不可信 URL；关闭不必要的 JS 与文件访问（setAllowFileAccess(false)）；@JavascriptInterface 只暴露必要且安全的方法。',
    harden: 'URL 白名单严格校验（含 scheme）；跳转协议白名单。',
    fallback: 'WebView 加载来源审计；异常 JS 调用告警。',
  },
  mistakes: [
    '以为「WebView 只是显示网页」（它是原生能力的入口）。',
    '为了方便把「读文件/执行命令」类方法挂到 JS 桥（暴露面失控）。',
    '白名单只校验域名前缀（evil-example.com 绕过 example.com 前缀匹配）。',
    '只防加载不防跳转（scheme 劫持仍在）。',
  ],
  terms: ['webview-flaw', 'xss'],
  relatedTerms: ['xss', 'android-component', 'client-tls'],
  pinyin: { full: 'webview que xian', joined: 'webviewquexian', initial: 'wqx' },
  related: ['xss', 'android-component', 'client-tls'],
  caseDemo: {
    material:
      '场景（演示样例，自有测试 App 的混合页面）：\n原生代码（演示样例）：\n  webView.addJavascriptInterface(new Bridge(), "appBridge");\n  Bridge 里有个方法 readFile(String path)\n  webView.setAllowFileAccess(true);\n  webView.loadUrl(userProvidedUrl);   ← 加载用户给的 URL\n\n攻击步骤：\n1. 攻击者让 App 加载自己的页面（演示样例，授权测试站）：\n   https://evil.example/hook.html\n2. 页面里的 JS 调：appBridge.readFile("/data/data/com.demo/files/token")\n   → 原生方法被调用，读到文件内容\n3. 页面把内容外发（演示样例，只发到本地测试端点）\n4. 若：URL 走白名单 + 不暴露 readFile + setAllowFileAccess(false)\n   → 第 1 步加载被拒 / 第 2 步方法不存在（修法三面各堵一面）\n\n逻辑链自查（硬标准：核到 JS 桥机制结构层）：\n输入（恶意页面 https://evil.example/hook.html）\n→ 机制（addJavascriptInterface 把原生方法挂成网页的 window.appBridge；网页 JS 与原生代码同进程调用，不需要任何授权——暴露即开放）\n→ 结果（网页脚本调到原生 readFile，读到私有文件）✔\n逐字符核对：JS 接口名 appBridge 与 addJavascriptInterface 第二个参数逐字符一致（名字不符则 window 上无此对象，第 2 步不成立）✔\n   文件路径 /data/data/com.demo/files/token 与 App 私有目录逐字符一致 ✔\n   前提核对（机制层）：loadUrl 的 URL 来自用户输入、且未做白名单——若 URL 白名单只允许自家域名，第 1 步不会加载外部页（修法之一）✔',
    language: 'plaintext',
    note: '材料为演示样例，包名/域名/路径为虚构，非现场运行、非真实系统（仅限自有或授权测试 App）。修法对照：URL 白名单（第 1 步被拒）+ 只暴露必要方法（第 2 步无 readFile）+ setAllowFileAccess(false)（读不到文件）。',
    source: 'demo',
  },
  guide: {
    why: '盯「WebView 加载了谁的内容、又给网页开了哪些原生方法」。WebView 本身不是洞——「不可信内容 + 暴露的桥」两个条件同时成立才是洞。',
    how: '① 找 JS 桥与文件访问开关；② 看 URL 来源是否可控；③ 授权环境构造页面验证；④ 修复按「白名单+最小暴露+关文件访问+scheme 白名单」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1302', summary: 'WebView 安全开发指引（成因：JS 桥暴露敏感方法 + 加载不可信页面；教训：URL 白名单+最小暴露+关文件访问）', lesson: 'URL 白名单+最小暴露+关文件访问', source: 'OWASP MASVS / Android WebView 安全文档', credibility: '权威' },
  ],
};

const clientInsecureStorage: InteractiveEntry = {
  id: 'client-insecure-storage',
  kind: 'vuln',
  chapter: 13,
  title: '不安全存储与日志',
  hazard: 3,
  difficulty: 'intermediate',
  scene: ['移动'],
  aliases: ['客户端不安全存储', '明文存储', '日志泄露', 'SharedPreferences 明文'],
  oneLiner:
    'Token、身份证、密码被明文写进 SharedPreferences、外部存储或日志时——设备上的任何应用（或拿到手机的人）都能读走。',
  cause:
    '图省事把敏感数据放在默认位置：Android 的 SharedPreferences（XML 明文）、SDCard/外部存储（其他应用可读）、logcat 日志（调试信息里有 Token）；iOS 用 NSUserDefaults 存敏感信息（明文 plist）。为什么日志也算存储：日志是磁盘上的文件——Release 包没关调试日志，logcat 就能读到 Token、手机号、请求体；这和「把密码写在文件里」是同一件事，只是写的人以为「日志没人看」。',
  where: 'SharedPreferences/NSUserDefaults；外部存储（SDCard/公共目录）；logcat/调试日志；备份文件（未排除敏感目录）；崩溃上报的上下文。',
  kinds: [
    { name: '偏好设置明文', plain: '键值里存着令牌', signal: 'SharedPreferences/NSUserDefaults 有 token/password 键' },
    { name: '外部存储', plain: '公共目录写敏感数据', signal: 'SDCard 有明文文件' },
    { name: '日志泄露', plain: '调试日志带凭证', signal: 'logcat 过滤出 token' },
    { name: '备份未排除', plain: '备份把私密数据带出', signal: '备份包含私有目录' },
  ],
  signals: ['shared_prefs 目录里 XML 含 token/password', '外部存储出现明文 json/txt', 'logcat 出现请求体或令牌', '备份包含敏感文件'],
  impact: '账号令牌泄露（直接接管）；身份证/手机号泄露（合规风险）；配合恶意 App 批量读取（同设备）；备份外泄。',
  verify: [
    'adb shell run-as <包名> 或 root 环境看 shared_prefs（演示样例，自有/授权 App 与测试机）。',
    'adb logcat | grep 关键字（token/password/手机号）。',
    '检查外部存储写入；检查备份配置（android:allowBackup）。',
  ],
  protect: {
    root: '敏感数据用 Keystore / Keychain；敏感数据加密；Release 包关闭调试日志。',
    harden: '禁止外部存储写敏感数据；备份排除敏感目录；日志脱敏（与信息泄露与配置主题的日志脱敏同理）。',
    fallback: '自有 App 隐私自检（发布前扫存储与日志）。',
  },
  mistakes: [
    '以为「存在 App 私有目录就安全」（root/备份/漏洞都能读到）。',
    '用 SharedPreferences 存 Token（明文 XML）。',
    'Release 忘关调试日志（logcat 里全是请求体）。',
    '与客户端攻击主题的 Web 存储混淆（Web 存储 vs 原生存储，两条路径不同）。',
  ],
  terms: ['client-insecure-storage', 'client-storage-leak'],
  relatedTerms: ['client-storage-leak', 'client-tls', 'app-secret-exposure'],
  pinyin: { full: 'bu an quan cun chu yu ri zhi', joined: 'buanquancunchuyurizhi', initial: 'baqccyrz' },
  related: ['client-storage-leak', 'client-tls', 'app-secret-exposure'],
  caseDemo: {
    material:
      '场景（演示样例，自有测试 App，授权测试机）：\n登录成功后代码把会话令牌写进 SharedPreferences（演示样例）：\n  prefs.edit().putString("auth_token", token).apply();\nXML 落盘位置：/data/data/com.demo/shared_prefs/prefs.xml（演示样例）\n\n攻击步骤：\n1. 在授权测试机上用 adb 读取（run-as 或 root）：\n   adb shell run-as com.demo cat shared_prefs/prefs.xml\n2. 输出里看到 <string name="auth_token">eyJhbGciOi...</string>（演示样例虚构令牌）\n3. 拿该 token 直接调接口（演示样例，只读验证）→ 身份成立\n4. 若改用 Keystore/Keychain 加密或不落地：第 2 步读不到明文（修法即此）\n\n逻辑链自查（硬标准：核到存储容器机制结构层）：\n输入（SharedPreferences XML 文件）\n→ 机制（SharedPreferences 是明文 XML，落盘在 App 私有目录；私有目录不是「安全目录」——同设备恶意 App 借漏洞/root、备份、调试都能读）\n→ 结果（明文令牌被读出，可直接使用）✔\n逐字符核对：键名 auth_token 与代码 putString 的键逐字符一致（键名不符则读不到目标值）✔\n   令牌值 eyJhbGciOi... 与登录返回逐字符一致（差一位即失效）✔\n   前提核对（机制层）：文件是明文 XML——若用 Keystore 加密后再存，第 2 步读到的是密文（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，包名/键名/令牌为虚构，非现场运行、非真实系统（仅限自有或授权 App 与测试机，只读验证）。修法对照：Keystore/Keychain（第 2 步密文）+ 不落地敏感数据 + Release 关调试日志 + 备份排除。',
    source: 'demo',
  },
  guide: {
    why: '盯「敏感数据在设备上以什么形态存在」。App 私有目录不等于安全目录——root、备份、同设备恶意 App 都能读。判断三问：存了没？明文吗？日志里有没有？',
    how: '① 列存储位置与内容；② adb/logcat 读取验证（自有 App）；③ 检查备份配置；④ 修复按「Keystore+加密+关调试日志+禁外存」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1303', summary: '移动端数据存储安全（成因：明文存 Token/外存/日志；教训：Keystore+加密+关调试日志+禁外存）', lesson: 'Keystore+加密+关调试日志+禁外存', source: 'OWASP MASVS-STORAGE', credibility: '权威' },
  ],
};

const clientTls: InteractiveEntry = {
  id: 'client-tls',
  kind: 'vuln',
  chapter: 13,
  title: '通信安全缺陷',
  hazard: 4,
  difficulty: 'intermediate',
  scene: ['移动'],
  aliases: ['客户端通信安全', '关闭证书校验', 'TrustAllCerts', '明文传输'],
  oneLiner:
    '客户端一句「不校验证书」（TrustAllCerts、onReceivedSslError 直接 proceed()、usesCleartextTraffic=true）时，服务端配得再好的 TLS 都形同虚设——中间人把假证书递过来，客户端照单全收。',
  cause:
    '开发期为了「联调方便」关掉证书校验，一路带进生产；或为兼容老设备放开明文 HTTP。为什么客户端关校验等于给中间人开门：TLS 的两道题里「对方是不是本人」这道题由客户端答——客户端把答题卡撕了（不校验），中间人拿自签证书就能冒充（联动 12.1）。为什么 pinning 也可能被绕：pinning 是把证书/公钥固定，但它在客户端里——Frida 挂掉校验函数、改包重签也能绕，所以它只是提高成本，真正的边界在服务端（联动 13.6）。',
  where: 'TrustAllCerts/自定义 X509TrustManager 全放行；onReceivedSslError 里直接 proceed()；usesCleartextTraffic=true/网络安全配置允许明文；pinning 实现写在 Java 层（易 hook）；WebView 的证书错误处理。',
  kinds: [
    { name: '全信任校验器', plain: '什么证书都收', signal: 'TrustAllCerts 空实现' },
    { name: '证书错误放过', plain: '弹窗点继续', signal: 'onReceivedSslError 直接 proceed()' },
    { name: '允许明文', plain: 'HTTP 也能连', signal: 'usesCleartextTraffic=true' },
    { name: 'pinning 可绕', plain: '固定了但能摘', signal: 'Java 层 pinning、无完整性校验' },
  ],
  signals: ['代码里存在全信任 TrustManager', 'onReceivedSslError 无判断直接 proceed()', 'manifest/网络安全配置允许明文', 'pinning 在 Java 层'],
  impact: '中间人截获（凭据/会话/业务数据）；降级到明文；pinning 失效后与「没做」等价；配合 12.1 的公共 WiFi 场景。',
  verify: [
    '反编译/审计搜 TrustAllCerts、onReceivedSslError、usesCleartextTraffic（演示样例，自有/授权 App）。',
    '自建代理 + 自签证书，看 App 是否接受（授权测试环境）。',
    '尝试 hook pinning（授权测试机），评估绕过成本。',
  ],
  protect: {
    root: '严格校验证书；强制 HTTPS + 网络安全配置（不允许明文）；关键业务做 pinning（并配合反调试/完整性校验）。',
    harden: '服务端同时对客户端做设备与请求签名校验——客户端可被绕过，服务端才是边界。',
    fallback: '异常证书/异常设备上报。',
  },
  mistakes: [
    '开发期关校验「图方便」带进生产（最常见）。',
    '以为「pinning 做了就安全」（客户端里的东西都能被绕，联动 13.6）。',
    '只做 pinning 不做服务端校验兜底（绕过后无第二道）。',
    '与 10.6 混为一谈（服务端配置 vs 客户端关校验）。',
  ],
  terms: ['tls-misconfig'],
  relatedTerms: ['tls-misconfig', 'mitm', 'webview-flaw', 'hardening-bypass'],
  pinyin: { full: 'ke hu duan tong xin an quan', joined: 'kehuduantongxinanquan', initial: 'kdtxaq' },
  related: ['tls-misconfig', 'webview-flaw', 'mitm'],
  caseDemo: {
    material:
      '场景（演示样例，自有测试 App，授权测试环境）：\n客户端代码（演示样例）：\n  TrustManager[] trustAll = { new X509TrustManager() { ... 全空实现 ... } };\n  // 即：任何证书都视为可信\n  或 onReceivedSslError(...) { handler.proceed(); }   ← 证书错误也继续\n\n攻击步骤：\n1. 攻击者在同一网络启用自建代理，对 api.example.com 出示自签证书（演示样例，授权测试环境）\n2. App 发起 HTTPS 请求 → 收到自签证书\n3. 因客户端「全信任」→ 握手成功（正常客户端此处会因证书不受信而失败）\n4. 代理解密请求 → 读到 Token/业务数据（演示样例，只观察）\n\n逻辑链自查（硬标准：核到 TLS 校验机制结构层）：\n输入（自签证书 + 客户端全信任校验器）\n→ 机制（TLS 的「对方是不是本人」由客户端校验证书链与主机名回答；全信任实现 = 这道题永远答「是」——中间人拿任何证书都能过）\n→ 结果（握手成功，流量被中间人解密）✔\n逐字符核对：目标主机名 api.example.com 与证书 CN/SAN 本应逐字符比对（全信任实现跳过了这一步——正是缺陷所在）✔\n   配置字面 usesCleartextTraffic / proceed() 逐字符与实际代码一致 ✔\n   前提核对（机制层）：若客户端严格校验证书链，第 3 步握手失败（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，域名/代码片段为虚构，非现场运行、非真实系统（仅限自有或授权 App 与测试环境）。修法对照：严格校验（第 3 步失败）+ 网络安全配置禁明文 + pinning + 服务端签名校验兜底。',
    source: 'demo',
  },
  guide: {
    why: '盯「客户端有没有替你把证书这道题答完」。服务端 TLS 配得再好，客户端一句「不校验」就全废——这道题在客户端手里。而客户端在攻击者手里，所以最终还要服务端兜底（13.6 的结论）。',
    how: '① 搜三类危险写法；② 自建代理验证；③ 评估 pinning 绕过成本；④ 修复按「严格校验+禁明文+pinning+服务端兜底」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1304', summary: '移动端通信安全（成因：客户端关校验/允许明文/pinning 可绕；教训：严格校验+禁明文+pinning+服务端兜底）', lesson: '严格校验+禁明文+pinning+服务端兜底', source: 'OWASP MASVS-NETWORK', credibility: '权威' },
  ],
};

const appSecretExposure: InteractiveEntry = {
  id: 'app-secret-exposure',
  kind: 'vuln',
  chapter: 13,
  title: '硬编码与接口暴露',
  hazard: 4,
  difficulty: 'intermediate',
  scene: ['移动'],
  aliases: ['App 硬编码', '接口签名逆出', '客户端密钥暴露', '内部接口暴露'],
  oneLiner:
    'App 包里硬编码了 AK/SK、加密密钥、内部测试接口——更糟的是接口签名算法也能被逆出来，攻击者不只知道门在哪，还能自己造门禁卡。',
  cause:
    '把服务端才该有的东西放进客户端：长期密钥、加密密钥、内部接口地址。为什么签名算法被逆出最致命：很多 App 用「客户端签名」防篡改——签名算法写在客户端里就必然可被逆向，攻击者能为任意请求生成合法签名，于是「防篡改」变成「自助签名机」；再加上硬编码密钥，等于把「钥匙 + 锁的图纸」一起交出去。客户端不持有长期密钥是本条的根本原则。',
  where: 'APK/IPA 里的字符串与资源；BuildConfig/常量类；签名密钥与算法实现；内部测试域名；本地加密的密钥。',
  kinds: [
    { name: '硬编码 AK/SK', plain: '云密钥在包里', signal: '字符串扫描命中密钥格式' },
    { name: '硬编码加密密钥', plain: '本地加密钥在代码里', signal: 'AES key 常量' },
    { name: '内部接口暴露', plain: '测试/内部域名可访问', signal: '包内出现内部域名且公网可达' },
    { name: '签名算法逆出', plain: '能自己造签名', signal: '签名逻辑在客户端 Java/JS 层' },
  ],
  signals: ['包内字符串出现密钥格式（云厂商前缀类）', '代码里有固定 AES key', '包内出现内部/测试域名且公网可访问', '签名函数逻辑可见'],
  impact: '云资源被接管（AK/SK）；本地加密数据可解（密钥在包里）；内部接口被直接打（绕过网关）；任意请求可伪造（签名算法逆出——最严重）。',
  verify: [
    '反编译 + 字符串扫描（演示样例，自有/授权 App）。',
    '定位签名函数，尝试在本地复现签名（授权环境）。',
    '内部域名可达性检查（自有资产）。',
  ],
  protect: {
    root: '客户端不持有长期密钥；签名密钥放服务端或使用动态下发；内部接口不暴露在公网。',
    harden: '接口做风控与设备绑定；请求时效与随机数（防重放）。',
    fallback: '异常请求特征（签名合法但行为异常）告警——因为签名客户端能做，只能靠行为兜底。',
  },
  mistakes: [
    '以为「客户端签名能防篡改」（算法在客户端=可逆）。',
    '把长期 AK/SK 放包里（等于公开发布）。',
    '内部测试接口顺手打包进生产包（还公网可达）。',
    '与 8.1 混淆（8.1 是「泄露了钥匙」，本条是「连规则都泄露」）。',
  ],
  terms: ['app-secret-exposure', 'hardcoded-secret'],
  relatedTerms: ['hardcoded-secret', 'client-insecure-storage', 'client-tls'],
  pinyin: { full: 'ying bian ma yu jie kou bao lu', joined: 'yingbianmayujiekoubaolu', initial: 'ybmyjkbl' },
  related: ['hardcoded-secret', 'client-insecure-storage', 'client-tls'],
  caseDemo: {
    material:
      '场景（演示样例，自有测试 App，授权分析）：\n客户端代码（演示样例，虚构）：\n  String SECRET = "demo-sign-secret-2024";       ← 硬编码签名密钥\n  String sign(String payload) {\n      return md5(payload + SECRET);              ← 签名算法在客户端\n  }\n  请求头：X-Sign: <sign(body)>\n\n攻击步骤：\n1. 反编译拿到 SECRET 与 sign() 逻辑（演示样例，授权分析）\n2. 本地复现：sign("amount=1") → 得到合法 X-Sign（演示样例，无害参数）\n3. 构造任意请求（如 amount=999）+ 合法签名 → 服务端验签通过\n   → 「防篡改」失效（签名本来就是攻击者自己算的）\n4. 若签名密钥在服务端（客户端只拿短期令牌）+ 服务端风控：第 3 步无法为任意请求生成合法签名（修法即此）\n\n逻辑链自查（硬标准：核到签名机制结构层）：\n输入（硬编码的 SECRET 与 sign() 实现）\n→ 机制（签名 = f(payload, SECRET)；SECRET 与 f 都在客户端 → 攻击者拥有生成签名的全部材料，可为任意 payload 算出合法签名）\n→ 结果（任意请求带合法签名，服务端验签通过）✔\n逐字符核对：SECRET 字符串逐字符（差一位则签名不同，服务端拒绝）✔\n   签名算法 md5(payload + SECRET) 的拼接顺序逐字符（顺序变了签名不同）✔\n   请求头名 X-Sign 与服务端读取的头名逐字符一致 ✔\n   前提核对（机制层）：SECRET 在客户端——若密钥在服务端，客户端拿不到 f 的输入，无法为任意 payload 造签名（修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，密钥/算法/头名为虚构，非现场运行、非真实系统（仅限自有或授权 App 的授权分析，无害参数）。修法对照：密钥在服务端/动态下发（第 2 步无法本地复现）+ 请求时效与随机数 + 服务端风控兜底。',
    source: 'demo',
  },
  guide: {
    why: '盯「包里有哪把钥匙、哪条规则」。硬编码密钥是「钥匙被拿走」，签名算法逆出是「规则被抄走」——后者更狠：攻击者能自己造合法请求，验签机制从防线变成摆设。',
    how: '① 反编译+字符串扫描；② 找签名/加密逻辑；③ 本地复现签名（授权）；④ 修复按「不持密钥+服务端签名+动态下发+风控设备绑定」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1305', summary: '客户端密钥与签名安全（成因：硬编码密钥+签名算法在客户端；教训：不持密钥+服务端签名+动态下发+风控）', lesson: '不持密钥+服务端签名+动态下发+风控', source: 'OWASP MASVS-CRYPTO / MASVS-RESILIENCE', credibility: '权威' },
  ],
};

const hardeningBypass: CardEntry = {
  id: 'hardening-bypass',
  kind: 'vuln',
  chapter: 13,
  title: '加固对抗（逆向视角）',
  difficulty: 'beginner',
  scene: ['移动'],
  aliases: ['加固对抗', '反调试绕过', 'Root 检测绕过', '逆向对抗'],
  oneLiner:
    'Root 检测、反调试、混淆加壳都只是提高成本——客户端的所有校验都可以被绕过，真正的安全边界必须在服务端。',
  cause:
    '加固手段都在攻击者可控的环境里运行：Root/越狱检测可被 Magisk Hide 类工具或 Frida 绕过；反调试（ptrace、TracerPid 检测）可被绕过；代码混淆与加壳提高逆向成本，但不改变安全模型。为什么绕得过：校验逻辑本身是客户端代码——攻击者能改代码、能 hook 函数，就能让校验函数「说通过」。这条不是漏洞，是「安全边界该放哪」的方法论：混淆/加固是给攻击者加摩擦，不是给资产上锁。',
  where: 'Root/越狱检测逻辑；反调试检测点；混淆与加壳方案；完整性校验（签名校验/文件校验）。',
  kinds: [
    { name: 'Root/越狱检测', plain: '检测设备是否被改', signal: '可被 Magisk Hide/Frida 绕过，不能作唯一防线' },
    { name: '反调试', plain: '检测是否被调试', signal: 'ptrace/TracerPid 检测可绕' },
    { name: '混淆加壳', plain: '让逆向变难', signal: '提高成本，不改变安全模型' },
    { name: '完整性校验', plain: '检测包是否被改', signal: '同样在客户端，可被改' },
  ],
  signals: ['加固方案只做「检测」不做服务端兜底', '安全相关判断依赖客户端返回值', 'pinning/签名校验全在客户端'],
  impact: '本身无直接危害——它是方法论：评估「客户端防护的实际价值」并用它反推「哪些必须放服务端」。错把它当安全边界，会让真正的边界（服务端校验）缺位。',
  verify: [
    '列出客户端的全部「安全校验」（root/调试/完整性/pinning/签名）。（自有/授权 App）',
    '逐个问「它在谁的环境里跑？谁能改它？」',
    '结论：能改的都不算边界——找服务端对应的兜底。',
  ],
  protect: {
    root: '把安全边界放服务端——所有关键判断由服务端做（权限、额度、签名、风控）。',
    harden: '混淆/加壳/pinning/反调试作为提高成本的手段（纵深，不是边界）。',
    fallback: '服务端行为风控（签名合法但行为异常也能拦）。',
  },
  mistakes: [
    '把 Root 检测当安全边界（绕过后全裸）。',
    '以为「加了壳就安全」（壳也在客户端）。',
    '客户端做权限判断（改个返回值就过）。',
    '只在客户端做签名校验（联动 13.5 的签名逆出）。',
  ],
  quiz: [
    {
      kind: 'identify',
      material: '某 App 的会员判断在客户端：if (localFlag == VIP) showVipContent()。',
      question: '这属于什么？',
      options: [
        { text: '客户端校验不可作为安全边界——本地标志改一下就过', correct: true, explain: '正确。判断在客户端=攻击者能改。' },
        { text: '这是加固不足', correct: false, explain: '错误。加固是提高成本，问题在「边界放错了」。' },
        { text: '这是 WebView 漏洞', correct: false, explain: '错误。与 WebView 无关。' },
        { text: '这是越权', correct: false, explain: '错误。越权是服务端授权缺失，本条是客户端做了不该做的判断。' },
      ],
    },
    {
      kind: 'protect',
      material: '四种改法：① 关键判断放服务端，客户端只做展示；② 加更强的壳；③ 把判断逻辑混淆；④ 加 Root 检测。',
      question: '哪个是根治？',
      options: [
        { text: '① 边界放服务端', correct: true, explain: '正确。客户端能改的一切都不算边界。' },
        { text: '② 加壳', correct: false, explain: '错误。壳也在客户端。' },
        { text: '③ 混淆', correct: false, explain: '错误。提高成本不改变模型。' },
        { text: '④ Root 检测', correct: false, explain: '错误。可绕过。' },
      ],
    },
    {
      kind: 'mistake',
      material: '开发说「我们做了 Root 检测 + 反调试 + 加壳，客户端已经安全了」。',
      question: '问题在哪？',
      options: [
        { text: '这些都是「提高成本」的纵深手段，绕过后无第二道——必须服务端兜底', correct: true, explain: '正确。混淆/加固不等于安全边界。' },
        { text: '壳不够强', correct: false, explain: '错误。再强也在客户端。' },
        { text: '应该再多加几种检测', correct: false, explain: '错误。同族手段不改变结论。' },
        { text: '应该关掉调试日志', correct: false, explain: '错误。那是 13.3 的问题，与本条无关。' },
      ],
    },
  ],
  terms: ['hardening-bypass'],
  relatedTerms: ['tls-misconfig', 'app-secret-exposure', 'webview-flaw'],
  pinyin: { full: 'jia gu dui kang', joined: 'jiaguduikang', initial: 'jgdk' },
  related: ['client-tls', 'app-secret-exposure', 'webview-flaw'],
  source: 'demo',
  format: 'card',
};

const iosDesktopClient: InteractiveEntry = {
  id: 'ios-desktop-client',
  kind: 'vuln',
  chapter: 13,
  title: 'iOS 与桌面客户端',
  hazard: 3,
  difficulty: 'intermediate',
  scene: ['移动'],
  aliases: ['iOS 客户端', '桌面客户端', 'Electron 安全', 'URL Scheme 劫持'],
  oneLiner:
    'iOS 的 URL Scheme 能被别的 App 抢、ATS 关掉就允许明文；桌面端（Electron）把 nodeIntegration 打开又加载远程内容时，网页就能在本机执行命令。',
  cause:
    'iOS 侧：Keychain 权限配置不当（共享组过宽）、URL Scheme 无校验（谁都能声明同名 scheme 抢先打开）、ATS 被关闭（允许明文，联动 13.4）；桌面端（Electron）：nodeIntegration: true + 加载远程内容 → 网页拿到 Node 能力（远程内容 = RCE）、自动更新未验签（更新包可被替换）、本地起 HTTP 服务无鉴权（网页可跨域调用）。为什么 Electron 这条最重：nodeIntegration 把 Node 的 require 交给页面脚本——页面能读文件、执行命令，等于把浏览器变成了「远程可控的 shell」。',
  where: 'iOS 的 Info.plist URL Schemes/ATS 配置；Keychain access group；Electron 的 webPreferences（nodeIntegration/contextIsolation）；自动更新器；本地 HTTP/WebSocket 服务。',
  kinds: [
    { name: 'URL Scheme 劫持', plain: '别的 App 抢同名 scheme', signal: '无校验的 scheme 注册' },
    { name: 'ATS 关闭', plain: '允许明文连接', signal: 'ATS 例外/关闭' },
    { name: 'Electron nodeIntegration', plain: '页面拿到 Node 能力', signal: 'nodeIntegration:true + 加载远程' },
    { name: '更新未验签', plain: '更新包可被替换', signal: '更新只校验版本号' },
    { name: '本地 HTTP 无鉴权', plain: '任意网页可调', signal: '本地端口无 token' },
  ],
  signals: ['注册了泛用 URL Scheme 且不校验来源', 'ATS 例外过多', 'nodeIntegration:true', '更新流程无签名校验', '本地服务无鉴权'],
  impact: '敏感信息被别的 App 截获（URL Scheme 回调带 token）；明文传输；桌面端 RCE（Electron 组合）；更新被劫持（植入恶意版本）。',
  verify: [
    '检查 iOS 配置（scheme/ATS/Keychain 组）（演示样例，自有/授权 App）。',
    '检查 Electron webPreferences 与加载来源。',
    '检查更新验签与本地服务鉴权。',
  ],
  protect: {
    root: 'iOS 开 ATS（强制 HTTPS）+ URL Scheme 校验来源/参数 + Keychain 最小共享；Electron 关 nodeIntegration、开 contextIsolation、不加载远程内容。',
    harden: '自动更新验签；本地服务加 token 鉴权；只监听回环地址且校验来源。',
    fallback: '异常 scheme 调用/更新失败告警。',
  },
  mistakes: [
    '以为「iOS 不用管明文」（ATS 关了就有明文）。',
    'URL Scheme 回调直接带 token 不校验来源（被别的 App 骗走）。',
    'Electron 图省事开 nodeIntegration（远程页面 = 本机命令执行）。',
    '自动更新只比版本号不验签（更新劫持）。',
  ],
  terms: ['ios-desktop-client', 'tls-misconfig', 'webview-flaw'],
  relatedTerms: ['webview-flaw', 'tls-misconfig', 'app-secret-exposure'],
  pinyin: { full: 'ios yu zhuo mian ke hu duan', joined: 'iosyuzhuomiankehuduan', initial: 'iyzmkhd' },
  related: ['webview-flaw', 'client-tls', 'app-secret-exposure'],
  caseDemo: {
    material:
      '场景（演示样例，自有 Electron 测试应用，授权测试环境）：\n主进程窗口配置（演示样例）：\n  webPreferences: { nodeIntegration: true, contextIsolation: false }\n  并加载远程页面 https://pages.example/app.html（演示样例）\n\n攻击步骤：\n1. 远程页面被替换/被投毒（演示样例，授权测试站）\n2. 页面脚本直接调用 Node 能力：\n   require(\'child_process\').exec(\'id\')\n   → 在用户本机执行命令（演示样例，只执行无害的 id）\n3. 若：nodeIntegration=false + contextIsolation=true + 只加载本地打包资源\n   → 页面拿不到 require，第 2 步报错（修法即此）\n\n逻辑链自查（硬标准：核到 Electron 进程模型结构层）：\n输入（远程页面 + nodeIntegration:true）\n→ 机制（nodeIntegration 把 Node 的 require 注入页面执行上下文——页面脚本与主进程享有同等能力：读文件、执行命令；而页面内容来自远程 → 远程内容即本机命令执行）\n→ 结果（页面脚本在本机执行命令）✔\n逐字符核对：配置项 nodeIntegration 逐字符（写错名字不会生效，构造不成立）✔\n   contextIsolation: false 逐字符（为 true 时隔离上下文，桥接需 preload 白名单）✔\n   加载 URL https://pages.example/app.html 与页面来源逐字符一致 ✔\n   前提核对（机制层）：页面必须是远程或可被篡改的——若只加载本地打包资源，第 1 步无远程注入点（修法之一）✔',
    language: 'plaintext',
    note: '材料为演示样例，应用/域名/命令为虚构，非现场运行、非真实系统（仅限自有或授权测试环境，只执行无害命令）。修法对照：nodeIntegration:false + contextIsolation:true（第 2 步拿不到 require）+ 只加载本地资源 + 更新验签。',
    source: 'demo',
  },
  guide: {
    why: '盯「桌面客户端把多少本机能力交给了页面」。Electron 的 nodeIntegration 是「浏览器与操作系统之间的闸门」——开了闸门又加载远程内容，等于把本机交给网页。iOS 侧则盯「scheme 与 ATS 两个开关」。',
    how: '① iOS：scheme/ATS/Keychain；② Electron：webPreferences+加载来源；③ 更新验签与本地服务鉴权；④ 修复按「关 nodeIntegration+contextIsolation+ATS+scheme 校验+更新验签」五件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1307', summary: 'Electron 与 iOS 客户端安全基线（成因：nodeIntegration+远程内容/未验签更新/ATS 关闭；教训：关 nodeIntegration+contextIsolation+验签+ATS）', lesson: '关 nodeIntegration+contextIsolation+验签+ATS', source: 'Electron 官方安全清单 / OWASP MASVS', credibility: '权威' },
  ],
};

export const ch13Entries: LearningEntry[] = [
  androidComponent,
  webviewFlaw,
  clientInsecureStorage,
  clientTls,
  appSecretExposure,
  hardeningBypass,
  iosDesktopClient,
];

export default ch13Entries;
