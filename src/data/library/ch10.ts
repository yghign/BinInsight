/**
 * 密码学与随机数 —— 7 条。内容逐字取自 docs/19 v2。
 * 7 条全为形态 B 知识卡 + 案例演示 + 指导（本主题无低档条目，故无 3 题自测）：
 * 中 6（weak-crypto/key-management/weak-random/password-storage/tls-misconfig/crypto-misuse）+ 高 1（padding-oracle）。
 * templateId：TPL-CHAIN×1（padding-oracle）+ 不挂×6（各附理由）。
 * 所有示例材料均为「演示样例」，非现场运行、非真实系统。
 *
 * 术语四档标注（复用引用批次）：signature / password-policy / reset-token / session = 复用，认证与会话主题批次；
 * hardcoded-secret = 复用，信息泄露与配置主题批次；allowlist = 复用，注入类主题批次。
 * cipher-mode 本条新增（10.1）/本章前条（10.4）；tls-misconfig 本条新增（10.6）/本章前条（10.7）。
 */

import type { LearningEntry, InteractiveEntry } from './types';

const weakCrypto: InteractiveEntry = {
  id: 'weak-crypto',
  kind: 'vuln',
  chapter: 10,
  title: '弱算法与弱模式',
  hazard: 4,
  difficulty: 'intermediate',
  scene: ['Web', '系统'],
  aliases: ['弱算法', '弱模式', '弱哈希', 'Weak Crypto'],
  oneLiner:
    '用可碰撞、可看穿、可重放的算法或模式（MD5/SHA1/ECB/固定 IV）时，加密只是看起来在工作——攻击者有路可走。',
  cause:
    '图省事用「常见」算法（MD5 管口令、ECB 加密数据、Base64 当加密）、固定 IV 图方便、自研算法图「独创」。为什么 ECB 能看出数据模式：ECB 把每个明文块独立加密——相同的明文块产生相同的密文块，重复结构会从密文里透出来（一张图加密后轮廓还在）。为什么 Base64 不是加密：它是可逆编码，谁都能一行命令换回来——等于明文换了件衣服。为什么要随机 IV：IV 让相同明文每次产生不同密文；固定 IV 则相同明文永远同密文，模式照样泄露（联动 10.7 确定性加密）。',
  where:
    '口令哈希（MD5/SHA1）、数据加密模式（ECB/固定 IV）、签名算法（SHA1）、编码当加密（Base64/ROT13）、自研「XX 加密」、哈希比较（== 时序泄露）。',
  kinds: [
    { name: '弱哈希', plain: '口令/签名用可碰撞哈希', signal: 'MD5/SHA1 用于口令或签名' },
    { name: '弱模式', plain: '加密模式泄露结构', signal: 'ECB（同明文同密文）、固定/硬编码 IV' },
    { name: '编码当加密', plain: '可逆编码被当保护', signal: 'Base64/ROT13 后直接存储或传输' },
    { name: '自研算法', plain: '自己发明「加密」', signal: '「XX 加密」类自创算法' },
    { name: '比较泄时', plain: '哈希比较用 ==', signal: '逐字节比较耗时可测差异' },
  ],
  signals: [
    '使用 MD5 / SHA1 做口令哈希或签名（可碰撞、可彩虹表）。',
    'AES-ECB 模式（相同明文块产生相同密文块，可看出数据模式、可块替换）。',
    '固定 IV / 固定盐 / 硬编码 IV；自研加密算法；Base64 当加密；== 比较哈希（时序攻击）。',
  ],
  impact:
    '口令哈希被碰撞/彩虹表击穿（联动 10.5）；密文模式泄露（结构被看穿）；块替换攻击（ECB 下密文块可挪位置）；时序侧信道逐字节猜出哈希；自研算法被学术级分析击穿。',
  verify: [
    '识别算法与模式：代码/配置里的哈希函数、加密模式、IV 来源（演示样例，自有资产）。',
    '构造验证：同明文块加密两次比对密文块（ECB 判定）；两次加密同明文比对密文（IV 重用判定）；Base64 解码看原文。',
    '比较方式检查：哈希是否常量时间比较。',
  ],
  protect: {
    root: '口令用 Argon2id / bcrypt / scrypt（带盐、慢哈希，联动 10.5）；数据加密用 AEAD（AES-GCM 或 ChaCha20-Poly1305）；随机 IV 且随密文传输。',
    harden: '比较用常量时间函数；不自研算法（「用错了比不用更危险」的根因）。',
    fallback: '密码学选型清单化（算法白名单，复用 allowlist 思路）；CI 扫描弱算法。',
  },
  mistakes: [
    'MD5/SHA1 管口令（碰撞+彩虹表双杀）。',
    'ECB 加密任何有结构的数据（模式泄露）。',
    '固定 IV 图省事（同明文同密文）。',
    'Base64/自研算法当加密（虚假安全感——本主题共同本质的典型）。',
    '哈希 == 比较（时序攻击逐字节猜）。',
  ],
  terms: ['weak-crypto', 'cipher-mode', 'password-storage', 'allowlist'],
  relatedTerms: ['cipher-mode', 'password-storage'],
  pinyin: { full: 'ruo suan fa yu ruo mo shi', joined: 'ruosuanfayuruomoshi', initial: 'rsfyrms' },
  related: ['cipher-mode', 'password-storage', 'crypto-misuse'],
  caseDemo: {
    material:
      '场景（演示样例，站点 example.com 的数据加密）：\n服务端逻辑（演示样例）：\n  cipher = AES-ECB(key, plaintext)   ← 用 ECB 模式\n  明文分块（每块 16 字节）：\n    block1 = "USER=alice;ROLE="   block2 = "USER=alice;ROLE="   ← 两块内容逐字符相同（每块恰 16 字节）\n\n攻击步骤：\n1. 同一把钥匙加密该明文 → 密文输出两个密文块 C1、C2\n2. 比对 C1 与 C2：两块密文逐字符相同（ECB 把每块独立加密）\n3. 结论：重复结构从密文里透出（攻击者知道「有两块一样的内容」，可做块替换——把 C1 挪到别处拼接）\n\n逻辑链自查（硬标准：明文块与密文块的对应关系逐字符对上）：\n输入（两块逐字符相同的明文块）\n→ 机制（ECB 独立加密每个块——相同输入产生相同输出）\n→ 结果（C1 与 C2 逐字符相同，模式泄露）✔\n逐字符核对：block1 与 block2 的 16 字节逐字符一致（"USER=alice;ROLE=" 恰 16 字节；差一个字符则 C1≠C2，构造不成立）✔\n           C1 与 C2 逐字符一致即 ECB 判定成立 ✔\n           （CBC+随机 IV 对照：同明文块也会产生不同密文块——修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，密钥与明文为虚构，非现场运行、非真实系统。修法对照：换 AEAD（AES-GCM，同明文不同密文）+ 随机 IV（第 2 步 C1≠C2）+ 不自研不 Base64。',
    source: 'demo',
  },
  guide: {
    why: '盯「算法与模式的选型清单」。弱算法不是「没加密」，是加密得不够却以为够了——虚假的安全感比明文更危险，因为没人再防它。判断三看：哈希可碰撞吗（MD5/SHA1）？模式泄结构吗（ECB/固定 IV）？「加密」可逆吗（Base64/自研）？',
    how: '① 识别算法/模式/IV 来源；② 构造验证（同块比对、同文比对、编码解码）；③ 修复按「慢哈希+AEAD+随机 IV+常量时间比较」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1001', summary: '弱哈希弃用指引（MD5/SHA1 可碰撞，不得用于口令与签名）', lesson: '弃用 MD5/SHA1，口令用慢哈希、签名用 SHA-256+', source: 'NIST SP 800-131A 弃用指引', credibility: '权威' },
  ],
};

const keyManagement: InteractiveEntry = {
  id: 'key-management',
  kind: 'vuln',
  chapter: 10,
  title: '密钥管理缺陷',
  hazard: 5,
  difficulty: 'intermediate',
  scene: ['Web', '系统'],
  aliases: ['密钥管理', '密钥生命周期管理', '密钥轮换', 'Key Management'],
  oneLiner:
    '密钥的生成、存储、使用、轮换任一环失守时——密码学的全部承诺随之失效，加密与签名形同虚设。',
  cause:
    '密钥是密码学的「命门」，但生命周期四环常各失一处：生成（时间戳种子/短密钥，联动 10.3）；存储（硬编码进代码/配置/前端，联动 8.1）；使用（同一密钥既加密又签名）；轮换（无轮换、泄露后不吊销、测试密钥进生产）。为什么同钥多用危险：一把钥匙既当保险柜锁又当签名印章，丢一次两样全失——加密密钥泄露意味着攻击者不仅能解密，还能伪造你的签名。用途分离让一份泄露只伤一面。',
  where:
    '源码/配置/前端 bundle（硬编码密钥，8.1 的暴露面）；加密与签名共用密钥处；CI/CD 变量（长期密钥，联动 9.4）；测试/生产环境密钥混用；无轮换流程的长期密钥。',
  kinds: [
    { name: '硬编码密钥', plain: '密钥写进代码/前端', signal: 'bundle/源码里有密钥字面' },
    { name: '同钥多用', plain: '一把钥匙开两把锁', signal: '同一密钥既加密又签名' },
    { name: '无轮换', plain: '一把钥匙用到底', signal: '无轮换流程、泄露后不吊销' },
    { name: '测试密钥进生产', plain: '假钥匙开真门', signal: '生产环境用测试密钥' },
  ],
  signals: ['密钥硬编码在源码/配置/前端', '同一密钥用于加密与签名', '密钥随代码进 Git', '密钥无轮换', '测试密钥用在生产'],
  impact:
    '全部密文可解（机密性清零）；签名可伪造（不可抵赖性清零——认证与会话主题 JWT/令牌的根基被拔）；泄露一次长期有效（无轮换）；横向扩散（同钥多用一损俱损）。',
  verify: [
    '密钥清点：生成方式、存储位置、用途分配、轮换策略（演示样例，自有资产）。',
    '检查同钥多用（加密/签名是否分离）；检查测试与生产密钥是否隔离。',
    '联动 8.1：产物/Git 历史里的密钥扫描。',
  ],
  protect: {
    root: 'KMS / Vault 管理密钥；按用途分离（加密钥与签名钥分开）。',
    harden: '定期轮换；密钥不落代码库（CI 扫描，复用 8.1 的 CI 扫描思路）；测试/生产密钥隔离。',
    fallback: '泄露后立即吊销并轮换（不只是删除代码——8.1「删代码≠止血」教训）。',
  },
  mistakes: [
    '密钥硬编码（8.1 的教训换个马甲出现）。',
    '一把密钥通吃加密+签名（一损俱损）。',
    '无轮换（泄露一次永久失守）。',
    '测试密钥进生产（假钥匙开真门）。',
    '泄露后只删代码不吊销轮换。',
  ],
  terms: ['key-management', 'hardcoded-secret', 'signature', 'reset-token'],
  relatedTerms: ['hardcoded-secret', 'signature', 'reset-token'],
  pinyin: { full: 'mi yao guan li que xian', joined: 'miyaoguanliquexian', initial: 'myglqx' },
  related: ['hardcoded-secret', 'crypto-misuse', 'signature'],
  caseDemo: {
    material:
      '场景（演示样例，站点 example.com 的密钥使用）：\n服务端逻辑（演示样例）：\n  KEY = "k-20240101-demo"          ← 硬编码在源码（演示样例，虚构）\n  cookie = AES_encrypt(KEY, data)   ← 用 KEY 加密 cookie\n  token  = HMAC_sign(KEY, payload)  ← 同一个 KEY 做签名\n\n攻击步骤：\n1. 前端 bundle/Git 历史里翻出 KEY（联动 8.1 的暴露面）\n2. 用 KEY 解密任意用户 cookie → 看到会话内容（机密性失守）\n3. 用 KEY 伪造 HMAC 签名 → 发行任意 token（不可抵赖性失守）\n——一份泄露、两样全失（同钥多用）\n\n逻辑链自查（硬标准：密钥字面与两处使用逐字符对上）：\n输入（泄露的密钥 KEY = "k-20240101-demo"）\n→ 机制（同一密钥既加密又签名——用途未分离）\n→ 结果（②解密 ③伪造签名，两面全失）✔\n逐字符核对：KEY 字面 "k-20240101-demo" 与加密处、签名处的密钥变量逐字符一致 ✔\n           （若加密与签名用两把钥匙，第 3 步伪造签名不成立——修法即用途分离）✔\n           （若密钥在 KMS 且定期轮换，第 1 步泄露面消失 + 泄露影响有界）✔',
    language: 'plaintext',
    note: '材料为演示样例，密钥与站点为虚构，非现场运行、非真实系统。修法对照：KMS 管理（不落代码）+ 用途分离（加密钥/签名钥分开，一损只伤一面）+ 定期轮换 + 泄露即吊销。',
    source: 'demo',
  },
  guide: {
    why: '盯「密钥的一生」——怎么生成、放哪里、干什么用、多久换、泄了怎么办。密码学的承诺全部押在密钥上：算法再强，密钥一泄全盘皆输。与 8.1 分工：8.1 讲「泄露面」（东西不该在那），本条讲「管理面」（一生怎么管）。',
    how: '① 生命周期四环逐查（生成/存储/使用/轮换）；② 同钥多用测试（解密+伪造两步）；③ 测试生产密钥隔离检查；④ 修复按「KMS+用途分离+轮换+吊销」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1002', summary: '密钥管理生命周期指引（生成/存储/分离/轮换/吊销）', lesson: 'KMS + 用途分离 + 定期轮换 + 泄露即吊销', source: 'NIST SP 800-57 密钥管理建议', credibility: '权威' },
  ],
};

const weakRandom: InteractiveEntry = {
  id: 'weak-random',
  kind: 'vuln',
  chapter: 10,
  title: '可预测随机数',
  hazard: 4,
  difficulty: 'intermediate',
  scene: ['Web', '系统'],
  aliases: ['可预测随机数', '伪随机误用', '弱随机', 'Weak Randomness'],
  oneLiner:
    '用时间戳做种子、用普通随机函数生成令牌时，攻击者能算出下一个令牌——验证码、重置链接、会话 ID 全都成了可猜的数字。',
  cause:
    '安全场景用了「普通随机」（为性能/方便）：srand(time())、Math.random()、rand() 生成 Token/验证码/重置链接；UUID v1 含时间与 MAC；自增 ID 当令牌。为什么时间戳种子可预测：普通随机生成器是确定性算法——种子决定整串输出；时间戳是公开信息，攻击者拿它当种子把整串随机数重算出来（起点泄露等于全串泄露）。为什么 CSPRNG 不一样：密码学安全随机数（secrets/SecureRandom/crypto.randomBytes）从系统熵池取种子，输出不可预测——即使看到前面的输出也算不出后面的。',
  where:
    'Token/验证码/密码重置链接生成（联动认证与会话主题 reset-token）；会话 ID 生成（联动 session）；抽奖/排序/业务随机；UUID v1 使用处；任何 Math.random()/rand()/srand(time()) 出现在安全场景。',
  kinds: [
    { name: '时间戳种子', plain: '起点是公开时间', signal: 'srand(time())、时间戳做种子' },
    { name: '普通随机函数', plain: '用「看着随机」的函数', signal: 'Math.random()/rand() 生成安全令牌' },
    { name: 'UUID v1', plain: '版本选错', signal: 'UUID v1（含时间与 MAC）当令牌' },
    { name: '自增 ID 当令牌', plain: '可枚举的号码', signal: '自增主键/顺序号当凭证' },
  ],
  signals: ['用时间戳做种子（srand(time())）', '用 Math.random() / rand() 生成 Token、验证码、密码重置链接', 'UUID v1（含时间与 MAC）', '自增 ID 当令牌'],
  impact: '令牌可预测→会话固定/接管（认证与会话主题的根基被拔）；密码重置链接可算出→账号接管；验证码可预测→绕过验证；抽奖/业务随机被操纵。',
  verify: [
    '找出所有安全令牌生成代码（Token/验证码/重置链接），看随机源（演示样例，自有资产）。',
    '采样验证：收集多个连续令牌，测可预测性（时间相关性/线性同余结构）。',
    '检查 UUID 版本（v1 可测出时间/MAC）；检查自增 ID 是否当凭证用。',
  ],
  protect: {
    root: '安全场景一律用密码学安全随机数（secrets、SecureRandom、crypto.randomBytes、/dev/urandom）。',
    harden: '令牌长度足够（≥128 位熵）；UUID 用 v4（随机型）；不用自增 ID 当凭证。',
    fallback: '令牌可预测性测试入回归；异常生成速率告警。',
  },
  mistakes: [
    'Math.random()/rand() 生成安全令牌（性能舒服了，安全没了）。',
    '时间戳做种子（起点公开=全串公开）。',
    'UUID v1 当令牌（时间/MAC 信息泄露，联动信息泄露与配置主题）。',
    '自增 ID 当凭证（可枚举）。',
    '「测试环境随便用」——同一套代码进生产。',
  ],
  terms: ['weak-random', 'reset-token', 'session'],
  relatedTerms: ['reset-token', 'session'],
  pinyin: { full: 'ke yu ce sui ji shu', joined: 'keyucesuijishu', initial: 'kycsjs' },
  related: ['reset-token', 'key-management', 'session'],
  caseDemo: {
    material:
      '场景（演示样例，站点 example.com 的验证码生成）：\n服务端逻辑（演示样例）：\n  srand(1700000000)            ← 用时间戳做种子（演示样例，1700000000 = 2023-11-14 的 Unix 时间）\n  code = rand() % 1000000      ← 生成 6 位验证码\n\n攻击步骤：\n1. 注册触发验证码，收到 code（演示样例：424242）\n2. 攻击者知道种子是「请求时刻的时间戳」（±几秒窗口）\n3. 用同样的种子重算 srand(1700000000); rand() % 1000000 → 算出同一串输出\n   → 下一次验证码直接预测出来\n\n逻辑链自查（硬标准：种子值与生成序列逐字符对上）：\n输入（种子 1700000000）\n→ 机制（普通随机是确定性算法——种子决定整串输出；时间戳是公开信息）\n→ 结果（后续验证码可重算预测）✔\n逐字符核对：种子 1700000000 与请求时刻的时间戳逐字符一致（±窗口内重试即命中）✔\n           重算序列的第一个输出与收到的 code 424242 逐字符一致（对不上则预测路径不成立）✔\n           （CSPRNG 对照：secrets.randbelow 无法从时间重算——修法即换随机源）✔',
    language: 'plaintext',
    note: '材料为演示样例，验证码与站点为虚构，非现场运行、非真实系统。修法对照：换 CSPRNG（secrets/SecureRandom——不可从时间/已知输出预测）+ 令牌足够熵长 + UUID v4。',
    source: 'demo',
  },
  guide: {
    why: '盯「安全令牌的随机源」。普通随机是看着随机（人眼分不出），CSPRNG 是猜不出（知道前 N 个也算不出第 N+1 个）——安全令牌要的是后者。时间戳种子等于把「抽签筒的摆放顺序」公开。',
    how: '① 定位全部安全令牌生成点；② 看随机源类型（普通 vs CSPRNG）；③ 采样测可预测性；④ 修复按「CSPRNG+足够熵长+UUID v4+禁自增 ID」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1003', summary: '可预测随机数致令牌失守案例（时间戳种子/普通随机生成安全令牌；教训：密码学安全随机数）', lesson: '密码学安全随机数（CSPRNG）', source: '公开安全研究（Android SecureRandom 缺陷类案例）', credibility: '社区' },
  ],
};

const paddingOracle: InteractiveEntry = {
  id: 'padding-oracle',
  kind: 'vuln',
  chapter: 10,
  title: '填充预言（Padding Oracle）',
  hazard: 4,
  difficulty: 'advanced',
  scene: ['Web', '系统'],
  aliases: ['填充预言', 'Padding Oracle', '填充攻击', 'CBC 填充攻击'],
  oneLiner:
    '应用对「填充错误」和「其他错误」给出不同响应时，攻击者把校验差异当解密钥匙，逐字节问出明文甚至伪造密文。',
  cause:
    'CBC 模式解密后要检查填充（数据长度对齐的补位）是否合法；应用对「填充错误」与「其他错误」返回不同响应（不同错误码/提示/耗时）。为什么错误差异能当解密钥匙：攻击者改前一个密文块的对应字节（首块改 IV——因 P2 = D(C2) XOR C1，改 C1 的字节 i 只翻转 P2 的字节 i；改 C2 反而让 D(C2) 雪崩整体剧变，无法定向），看响应是「填充错」还是「别的错」——这是一道是非题；每道是非题排除一半可能，几百道题就能把一个字节的明文猜出来（像猜数字游戏——每次试探都有人喊「大了/小了」，答案逐渐收窄）。猜完一块，往前推下一块，密文逐块解光；反过来还能伪造密文。',
  where: 'CBC 模式加密的 Cookie/Token/数据字段；解密后做填充校验且错误反馈有差异的接口；Java/C#/PHP 默认加密用法（历史上的高发区）。',
  kinds: [
    { name: '填充错误泄露', plain: '「填充错」和「别的错」响应不同', signal: '改密文末字节 → 错误码在 500/200 间切换' },
    { name: '耗时差异', plain: '两类错误耗时不同', signal: '填充错更快/更慢' },
    { name: '提示文本差异', plain: '错误消息不同', signal: '两种错误提示文案不同' },
  ],
  signals: [
    '修改密文最后一个字节，响应在两种错误间切换（500/200、不同提示、不同耗时）。',
    'CBC 模式 + 解密后填充校验 + 错误反馈可区分。',
  ],
  impact: '密文被完整解密（机密性清零——Cookie/Token/敏感字段全裸）；密文可被伪造（攻击者构造任意明文的合法密文——数据完整性清零）；历史上的 ASP.NET 全站密钥泄露事件即此类。',
  verify: [
    '找 CBC 加密的字段（Cookie/Token），改密文末字节发回（演示样例，自有资产）。',
    '观察响应差异（错误码/文案/耗时）——差异存在即预言机成立。',
    '逐字节交互验证（授权环境、限速下）确认可解密。',
  ],
  protect: {
    root: '使用 AEAD（GCM 等——认证加密一体，填充校验不存在）；先校验完整性再解密（Encrypt-then-MAC）。',
    harden: '统一错误响应与耗时（填充错与其他错完全一致——消灭预言机的信息源）。',
    fallback: '解密失败告警；限速与请求审计。',
  },
  mistakes: [
    '以为「加密了就看不到了」——校验差异还是漏了信息（加密≠完整性，联动 10.7）。',
    '只统一错误码没统一耗时（时间侧信道照样当预言机）。',
    '修了 CBC 的错误反馈却还在用 CBC+可篡改密文（位翻转仍在，联动 10.7）。',
    '以为「内部字段不用防」（Cookie/Token 就是攻击面）。',
  ],
  terms: ['padding-oracle', 'cipher-mode', 'weak-crypto', 'crypto-misuse'],
  relatedTerms: ['cipher-mode', 'weak-crypto', 'crypto-misuse'],
  pinyin: { full: 'tian chong yu yan', joined: 'tianchongyuyan', initial: 'tcyy' },
  related: ['cipher-mode', 'weak-crypto', 'crypto-misuse'],
  caseDemo: {
    material:
      '场景（演示样例，站点 example.com 的加密 Cookie）：\n服务端逻辑（演示样例）：\n  cookie = AES-CBC-Encrypt(key, data)          ← CBC 模式加密\n  解密时：填充不合法 → 500 Internal Error\n         其他错误  → 200 业务提示\n  （两类错误响应不同——预言机成立）\n\n攻击步骤：\n1. 取受害者的加密 Cookie（密文 C，分块 C1|C2）\n2. 逐字节试探：构造变体密文 C\' = C1\'|C2——改前一块 C1 的最后一个字节（首块则改 IV）\n   → 发回 → 看响应\n   - 返回「填充错」→ 该字节组合在填充合法区内\n   - 返回「别的错」→ 不在\n   ——一道是非题（像猜数字的「大了/小了」）\n3. 用是非题答案逐步收窄，猜出 P2 的每个字节（几百次试探/字节）；\n   再往前推 P1 时同样改更前一块（C0/IV）——逐块推进\n4. 反向同理：可伪造任意明文的合法密文\n\n逻辑链自查（硬标准：密文块/字节位置/错误响应逐字符对上——机制核到密码学结构层）：\n输入（变体密文 C\' = C1\'|C2，改的是前一块 C1 的末字节）\n→ 机制（P2 = D(C2) XOR C1——C1 直接 XOR 进 P2，改 C1 的字节 i 只翻转 P2 的字节 i；\n   注意不是改 C2：改 C2 会让 D(C2) 雪崩整体剧变，无法定向到单字节）\n→ 结果（填充合法与否随 P2 末字节可控变化 → 是非题预言机成立 → 逐字节解密/反向伪造）✔\n逐字符核对：修改的字节位置（C1 末字节）与受影响的明文位置（P2 末字节）逐字符对应——\n   由 P2 = D(C2) XOR C1 的异或结构决定（改 C1 不影响 D(C2)，只翻转 P2 对应位）✔\n   「填充错」与「别的错」的响应字面（500 vs 200）逐字符不同——预言机的信息源 ✔\n   推进方向核对：猜 P2 用 C1，猜 P1 用 C0/IV——「改前一块」规律逐块一致 ✔\n   （AEAD 对照：GCM 无填充校验，第 2 步无「填充错」可区分——修法即此）✔',
    language: 'plaintext',
    note: '材料为演示样例，Cookie 与密文为虚构，非现场运行、非真实系统。修法对照：AEAD（无填充校验可利用）+ 先验完整性再解密 + 统一错误响应与耗时（第 2 步无差异可观察）。',
    source: 'demo',
  },
  guide: {
    why: '盯「解密失败时服务端说了什么」。错误反馈的每一点差异（码/文案/耗时）都是一道是非题——是非题攒够了就是解密钥匙。预言机的本质：把「校验对错」变成了回答攻击者提问的机器。修法两头堵：用 AEAD（没有填充校验）+ 统一反馈（没有差异）。',
    how: '① 找 CBC 加密字段；② 改末字节测响应差异（码/文案/耗时三面）；③ 差异存在即风险；④ 修复按「AEAD+先完整性后解密+统一反馈」三件套。',
  },
  guideDefaultOn: true,
  stages: [],
  templateId: 'TPL-CHAIN',
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1004', summary: 'Padding Oracle 攻击公开事件（CVE-2010-3332，ASP.NET；成因：CBC 解密填充校验差异反馈；教训：AEAD + 统一错误响应）', lesson: 'AEAD + 统一错误响应', source: 'NVD / CVE 公开记录', credibility: '权威' },
  ],
};

const passwordStorage: InteractiveEntry = {
  id: 'password-storage',
  kind: 'vuln',
  chapter: 10,
  title: '口令存储缺陷',
  hazard: 5,
  difficulty: 'intermediate',
  scene: ['Web', '系统'],
  aliases: ['口令存储', '口令哈希缺陷', '明文存口令', 'Password Storage'],
  oneLiner: '口令明文或无盐弱哈希存储时，一次泄露即全部口令失守——存储方式让口令强度归零。',
  cause:
    '口令存成明文、无盐 MD5、全站同一盐、或可逆加密（能还原出明文=等于加密存，密钥一泄全裸）。为什么要加盐：不加盐，同一口令在任何站点的哈希都一样——攻击者拿一张彩虹表（预先算好的「哈希→口令」对照表）批量命中全站；每个用户加独立随机盐，同口令产生不同哈希，彩虹表一次性失效（得逐个暴力算）。为什么要慢哈希：MD5 每秒能试百亿次，Argon2id/bcrypt 把每次尝试变贵（毫秒级）——攻击者的试错速度被拉慢几个数量级。',
  where: '用户口令表、API 密钥/令牌存储（同理）、备份与日志里的口令、可逆加密的「加密存储」实现。',
  kinds: [
    { name: '明文存储', plain: '口令原样躺着', signal: '数据库字段是口令原文' },
    { name: '无盐弱哈希', plain: '一张表批量破', signal: 'MD5/SHA1 直接哈希，无盐' },
    { name: '全站同盐', plain: '盐是摆设', signal: '所有用户共用一个盐' },
    { name: '可逆加密', plain: '能还原=没防', signal: '「加密」存储但密钥同处可解' },
  ],
  signals: ['明文存储口令', '无盐 MD5', '全站同一盐', '可逆加密存储（说明能还原出明文）'],
  impact: '一次数据库泄露即全部口令明文（撞库弹药——联动 3.1）；内部人员可读全部口令；可逆加密在密钥泄露时形同明文（联动 10.2）。',
  verify: [
    '看口令存储格式（演示样例，自有资产）：明文/MD5/带盐慢哈希？盐是否每用户独立？',
    '彩虹表/字典比对验证（授权环境）：无盐 MD5 可批量命中。',
    '检查「加密存储」是否可逆（同密钥处）。',
  ],
  protect: {
    root: 'Argon2id / bcrypt（cost 足够）慢哈希；每用户独立盐（联动 salt）；不可逆（哈希不是加密）。',
    harden: '限制登录尝试（联动 3.1 的防撞库）；泄露检测（口令库异常访问告警）。',
    fallback: '口令哈希参数定期评估（算力涨了就调 cost）。',
  },
  mistakes: [
    '明文存口令（一次泄露全完）。',
    '无盐 MD5（彩虹表批量命中）。',
    '全站同一盐（盐白加了）。',
    '可逆加密当哈希用（能还原=没防）。',
    '「内部系统不用强存储」（泄露不分内外，联动 8.5 教训）。',
  ],
  terms: ['password-storage', 'salt', 'weak-crypto', 'password-policy'],
  relatedTerms: ['salt', 'weak-crypto', 'crypto-misuse', 'password-policy'],
  pinyin: { full: 'kou ling cun chu que xian', joined: 'koulincunchuquexian', initial: 'klccqx' },
  related: ['salt', 'weak-crypto', 'password-policy'],
  caseDemo: {
    material:
      '场景（演示样例，站点 example.com 的口令表）：\n服务端逻辑（演示样例）：\n  users 表（演示样例，两行）：\n    alice | e10adc3949ba59abbe56e057f20f883e   ← MD5("123456")，无盐\n    bob   | e10adc3949ba59abbe56e057f20f883e   ← 同口令同哈希\n\n攻击步骤：\n1. 数据库泄露，拿到两行哈希\n2. 攻击者拿彩虹表（预计算的哈希→口令表）比对\n   e10adc3949ba59abbe56e057f20f883e → 命中 "123456"（MD5 无盐，一次命中）\n3. alice 与 bob 的口令相同（同哈希暴露「口令相同」这一事实）\n   → 一个口令破两个账号\n\n逻辑链自查（硬标准：哈希值与已知彩虹表条目逐字符对上）：\n输入（哈希 e10adc3949ba59abbe56e057f20f883e）\n→ 机制（无盐 MD5 可被预计算表批量命中；同口令产生同哈希）\n→ 结果（明文口令 123456 被还原；两账号口令相同被识别）✔\n逐字符核对：哈希串 e10adc3949ba59abbe56e057f20f883e 与 MD5("123456") 的标准值逐字符一致（差一位则不命中）✔\n           alice 与 bob 的哈希逐字符相同（无盐暴露口令相同性）✔\n           （带盐对照：同口令加不同盐 → 哈希不同 → 彩虹表失效、口令相同性不泄露）✔',
    language: 'plaintext',
    note: '材料为演示样例，哈希值为公开常识（MD5(123456)）演示无盐命中机制，非现场运行、非真实系统。修法对照：Argon2id/bcrypt+每用户独立盐（第 2 步彩虹表失效）+ 不可逆（无法还原出原文）。',
    source: 'demo',
  },
  guide: {
    why: '盯「口令在库里长什么样」。口令强度（3.1）管用户设得好不好，存储强度（本条）管存得牢不牢——两面缺一：存得再好，口令是 123456 照样被猜；口令再强，明文存着一次泄露全完。盐是「让每个用户的指纹都不一样」，慢哈希是「让每次试错都变贵」。',
    how: '① 看存储格式（明文/弱哈希/带盐慢哈希）；② 盐独立性检查；③ 可逆性检查；④ 修复按「Argon2id+独立盐+不可逆+限尝试」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1005', summary: '口令存储防护指引（慢哈希+独立盐+不可逆）', lesson: 'Argon2id/bcrypt + 每用户独立盐 + 不可逆', source: 'OWASP Password Storage Cheat Sheet', credibility: '权威' },
  ],
};

const tlsMisconfig: InteractiveEntry = {
  id: 'tls-misconfig',
  kind: 'vuln',
  chapter: 10,
  title: 'TLS / 证书校验缺陷',
  hazard: 4,
  difficulty: 'intermediate',
  scene: ['Web', '系统'],
  aliases: ['TLS 配置缺陷', '证书校验缺陷', '中间人风险', 'TLS Misconfiguration'],
  oneLiner:
    '客户端关闭证书校验、或接受过期/自签/域名不符的证书时，中间人可以冒充任何服务器——加密的通道通向了错误的对面。',
  cause:
    'TLS 不只是「加密通道」，还要确认对面是谁（证书链/主机名校验）；校验被关（trustAllCerts、verify=False）或只做一半（不验主机名），加密就只是「和冒充者保密通话」。为什么要校验证书：加密解决了「别人看不懂」，验证书解决「对方是不是本人」——两个问题都要答；只答第一个，攻击者搭一条加密隧道冒充服务器，受害者毫无察觉地把密码交给冒充者。HSTS 缺失则允许 SSL 剥离（把 HTTPS 降回 HTTP 再拦）。',
  where: 'App/桌面客户端/服务间调用的证书校验（trustAllCerts/verify=False）；协议与套件配置（SSLv3/TLS1.0/RC4/3DES）；证书过期/域名不匹配/自签被接受处；缺 HSTS 的站点；pinning 实现不当的移动端。',
  kinds: [
    { name: '关闭校验', plain: '「验不验都行」', signal: 'trustAllCerts、verify=False' },
    { name: '弱协议/套件', plain: '老门锁还在用', signal: 'SSLv3/TLS1.0、RC4/3DES' },
    { name: '证书问题被接受', plain: '坏证书照样过', signal: '过期/域名不符/自签被接受' },
    { name: '缺 HSTS', plain: '可被降回明文', signal: '无 HSTS 头（SSL 剥离面）' },
    { name: 'pinning 绕过', plain: '固定证书没锁死', signal: 'pinning 实现不当可摘除' },
  ],
  signals: ['客户端关闭证书校验（trustAllCerts、verify=False）', '支持 SSLv3 / TLS1.0 / 弱套件（RC4、3DES）', '证书过期、域名不匹配、自签名被接受', '缺少 HSTS（可被 SSL 剥离）', '证书固定（pinning）实现不当可被绕过'],
  impact: '中间人冒充服务器（凭证/会话被截获——认证与会话主题的传输层失守）；SSL 剥离降级（HTTPS 被降回 HTTP）；弱套件被解密（历史流量解密）；服务间调用被劫持（内网横向）。',
  verify: [
    '检查客户端校验配置（演示样例，自有资产）：verify=False/trustAllCerts 存在与否。',
    '构造验证：自签/域名不符证书测试（授权环境、自建测试端点）；降级请求测试（HSTS 缺失判定）。',
    '协议与套件扫描（TLS 配置扫描器）；pinning 摘除测试（移动端）。',
  ],
  protect: {
    root: 'TLS 1.2+（优先 1.3）+ 强套件；客户端严格校验证书链与主机名（绝不关闭校验）；强制 HTTPS + HSTS。',
    harden: '移动端考虑 pinning（正确实现）；内部服务也要 TLS（不因「内网」放松）。',
    fallback: '证书过期监控；TLS 配置定期扫描。',
  },
  mistakes: [
    '开发期关校验「图方便」一路带进生产。',
    '只验证书签名不验主机名（证书是真的但不是给你的）。',
    '以为「HTTPS 就够了」——没 HSTS 可被 SSL 剥离降级。',
    '内部服务不加密（内网失陷即裸奔，联动 8.5「内网也要认证」教训）。',
    'pinning 了但实现可被摘除/绕过（防了又没防住）。',
  ],
  terms: ['tls-misconfig', 'weak-crypto', 'session'],
  relatedTerms: ['weak-crypto', 'crypto-misuse', 'session'],
  pinyin: { full: 'tls zheng shu jiao yan que xian', joined: 'tlszhengshujiaoyanquexian', initial: 'tzsjyqx' },
  related: ['crypto-misuse', 'weak-crypto', 'session'],
  caseDemo: {
    material:
      '场景（演示样例，移动 App 调用 example.com 接口）：\n客户端逻辑（演示样例）：\n  http_client.verify = False    ← 关闭证书校验（演示样例配置字面）\n\n攻击步骤：\n1. 攻击者在同一网络做中间人（演示样例，自建测试环境）\n2. 拦截 App 对 api.example.com 的请求，出示自签证书\n   （证书 CN=api.example.com，但签名是攻击者的假 CA）\n3. App 因 verify=False 直接接受 → 攻击者读到请求里的凭证\n   （若校验开启：假 CA 不受信，握手失败，第 3 步不成立）\n\n逻辑链自查（硬标准：配置字面与校验行为逐字符对上）：\n输入（攻击者出示的自签证书 CN=api.example.com）\n→ 机制（客户端 verify=False 跳过证书链与主机名校验——「对面是谁」没被确认）\n→ 结果（中间人成功冒充，凭证被截获）✔\n逐字符核对：配置字面 verify=False 与客户端校验开关逐字符一致（verify=True 时第 3 步不成立）✔\n           证书 CN=api.example.com 与请求主机名逐字符一致（主机名校验对 CN——但假 CA 本应被拒）✔\n           （HSTS 对照：有 HSTS 则 SSL 剥离降级面被堵——修法三件套之一）✔',
    language: 'plaintext',
    note: '材料为演示样例，App 与证书为虚构，非现场运行、非真实系统（中间人演示仅限授权测试环境）。修法对照：严格校验（第 3 步握手失败）+ TLS1.3 强套件 + HSTS（防剥离降级）。',
    source: 'demo',
  },
  guide: {
    why: '盯「通道对面是不是本人」。TLS 答两道题：① 别人看不懂（加密）② 对方是本人（验证书）——只答①不答②等于和冒充者保密通话。判断三面：校验开没开、证书验不验全（链+主机名）、协议套件老不老。',
    how: '① 配置检查（verify 开关）；② 构造验证（假证书/降级）；③ 协议扫描；④ 修复按「严格校验+TLS1.2++HSTS+强套件」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1006', summary: 'TLS/证书校验防护指引（严格校验+强协议+HSTS）', lesson: '严格校验证书链+主机名 + TLS1.2+ + HSTS', source: 'OWASP TLS Cheat Sheet / NIST SP 800-52', credibility: '权威' },
  ],
};

const cryptoMisuse: InteractiveEntry = {
  id: 'crypto-misuse',
  kind: 'vuln',
  chapter: 10,
  title: '加密误用场景',
  hazard: 3,
  difficulty: 'intermediate',
  scene: ['Web', '系统'],
  aliases: ['加密误用', '加密误用场景', '加密不等于完整性', 'Crypto Misuse'],
  oneLiner:
    '只加密不签名、密钥与密文同放、前端加密、确定性加密——用了加密但没用对，攻击者照样能篡改、能还原、能猜出规律。',
  cause:
    '对「加密解决什么」理解不全——加密只保证看不懂（机密性），不保证没被改过（完整性）、不保证来自谁（认证）。为什么加密不等于完整性：加密是把内容打乱，打乱的内容还能被改——CBC 位翻转让攻击者在看不到明文的情况下定向翻转解密结果的某些位（改密文某位→明文对应位翻转），「看不懂」但「能改坏」。为什么前端加密没用：密钥在前端 JS 里，攻击者拿浏览器就能看——等于把钥匙和锁一起交给对方，只防「肉眼」不防任何自动化攻击。',
  where: '加密传输/存储但不签名处（Cookie/数据字段）；配置文件里密文与密钥同处；前端 JS 加密口令后传输；确定性加密字段（同一明文同密文——可频率分析/等值查询）。',
  kinds: [
    { name: '加密不签名', plain: '能改不能验', signal: '只加密不签名，密文可篡改（位翻转）' },
    { name: '密钥同处', plain: '锁和钥匙放一起', signal: '配置文件同时有密文与密钥' },
    { name: '前端加密', plain: '密钥在前端', signal: 'JS 加密口令传输（密钥在 bundle）' },
    { name: '确定性加密', plain: '同文同密可推规律', signal: '同一明文产生同一密文（频率分析/等值查询）' },
  ],
  signals: [
    '加密字段无签名/MAC（改密文解密结果跟着变）。',
    '配置文件里密文与密钥在一起。',
    '前端 JS 加密口令后传输（bundle 里有密钥）。',
    '确定性加密字段可做频率分析与等值查询侧信道。',
  ],
  impact: '密文被定向篡改（完整性清零——权限/金额字段被翻转）；密钥同处=密文可解（机密性清零）；前端加密=口令裸奔（拦截即得）；确定性加密暴露规律（「这个用户付了多少次」被推断）。',
  verify: [
    '盘点加密使用点（演示样例，自有资产）：加密了签名没有？密钥在哪？前端还是后端？确定性吗？',
    '构造验证：位翻转测试（改密文一位看解密结果）；等值查询测试（同值同密文判定）。',
    '前端 bundle 检查（联动 8.1）。',
  ],
  protect: {
    root: '明确威胁模型（要机密？要完整？要认证？——按需配齐）；AEAD 同时保证机密性与完整性（联动 10.4 的修法同源）。',
    harden: '密钥与密文分离（不同存储/不同服务）；传输安全靠 TLS 而不是自定义前端加密（联动 10.6）。',
    fallback: '加密使用审计（每处加密点问「签了吗/密钥在哪/确定性吗」）。',
  },
  mistakes: [
    '加密当签名用（「看不懂」≠「没被改」）。',
    '密钥和密文放一起（白加密）。',
    '前端加密当传输安全（防肉眼不防工具）。',
    '确定性加密当普通加密用（频率/等值侧信道）。',
    '「加密了就安全了」的万能错觉——本主题共同本质「虚假的安全感」的集大成。',
  ],
  terms: ['crypto-misuse', 'cipher-mode', 'tls-misconfig'],
  relatedTerms: ['cipher-mode', 'password-storage', 'tls-misconfig', 'padding-oracle'],
  pinyin: { full: 'jia mi wu yong chang jing', joined: 'jiamiwuyongchangjing', initial: 'jmwycj' },
  related: ['cipher-mode', 'password-storage', 'tls-misconfig'],
  caseDemo: {
    material:
      '场景（演示样例，站点 example.com 的加密 Cookie 字段）：\n服务端逻辑（演示样例）：\n  cookie = AES-CBC-Encrypt(key, "role=user;amount=100")   ← 只加密，不签名\n\n攻击步骤：\n1. 取自己的加密 Cookie（密文 C = C1|C2）\n2. 位翻转：改 C1 的某个字节（演示样例，翻转对应「user→admin」中目标字符的位）\n3. 发回篡改后的 Cookie → 服务端解密（无完整性校验，照常接受）\n   → 解密结果的对应位被翻转（如 user 的某位变 admin 的对应位）\n——「看不懂」但「能改坏」（加密≠完整性）\n\n逻辑链自查（硬标准：密文块/修改字节位置/受影响明文位逐字符对上）：\n输入（变体密文 C1\' = C1 改某字节）\n→ 机制（CBC 异或结构：改 C1 的字节 i 只翻转 P2 的字节 i；无签名/无完整性校验则篡改不被发现）\n→ 结果（解密结果对应位被定向翻转，篡改生效）✔\n逐字符核对：修改的 C1 字节位置与受影响的 P2 字节位置逐字符对应（CBC 结构决定，位置错则翻转不到目标）✔\n           无签名校验确认（若有 AEAD 签名，第 3 步解密失败被拒——修法即此）✔\n           （前端加密变体：bundle 里密钥字面与加密函数逐字符对应，拦截即解）✔',
    language: 'plaintext',
    note: '材料为演示样例，Cookie 与内容为虚构，非现场运行、非真实系统。修法对照：AEAD（加密+完整性一体，第 3 步篡改被拒）+ 密钥密文分离 + 传输走 TLS 不走前端加密。',
    source: 'demo',
  },
  guide: {
    why: '盯每处加密问三句——签了吗（完整性）？密钥在哪（分离吗）？确定性吗（同文同密）？加密答的是「看不懂」，不是「没被改」「来自谁」「没规律」——一个工具只答一道题，想答几道就配几个工具（AEAD 一次答两道）。',
    how: '① 盘点加密使用点；② 三问（签名/密钥位置/确定性）；③ 位翻转/等值查询构造验证；④ 修复按「AEAD+密钥分离+TLS 传输+非确定性」四件套。',
  },
  guideDefaultOn: true,
  stages: [],
  source: 'demo',
  format: 'interactive',
  realCases: [
    { refId: 'RC-1007', summary: '加密误用防护指引（加密≠完整性、密钥分离、传输靠 TLS）', lesson: 'AEAD + 密钥密文分离 + 传输靠 TLS', source: 'OWASP Cryptographic Failures 防护说明（A02:2021）', credibility: '权威' },
  ],
};

export const ch10Entries: LearningEntry[] = [
  weakCrypto,
  keyManagement,
  weakRandom,
  paddingOracle,
  passwordStorage,
  tlsMisconfig,
  cryptoMisuse,
];

export default ch10Entries;
