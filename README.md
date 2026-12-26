# VeneraX 漫画源增强库

为 [VeneraX](https://github.com/Kyosee/VeneraX) 和 [Venera](https://github.com/venera-app/venera) 提供社区维护的漫画源脚本，基于 [venera-configs](https://github.com/venera-app/venera-configs) 持续适配站点变化。仓库分发脚本，漫画内容由客户端从第三方站点加载。

**选源以免费阅读为主。** 部分平台只有指定章节免费，登录要求也各不相同。想先试读，可以从 [CCC 追漫台的公开章节](#official) 开始。喜欢按榜单挑漫画，可以看[首页与分类](#browse)。

[添加源库](#subscribe) · [更新已安装的源](#update) · [全部漫画源](#catalog) · [排查问题](#help) · [更新日志](CHANGELOG.md)

<a id="subscribe"></a>

## 添加源库

在 VeneraX 中打开 **主页 → 漫画源 → 添加漫画源**。把下面的地址粘贴到「漫画源或来源库地址」，点击右侧的 **✓**。出现添加成功的提示后，打开「来源库」，选择 `Souitou-iop/venerax-configs-enhanced`，再安装你要用的源。

**首选地址（jsDelivr）**

```text
https://cdn.jsdelivr.net/gh/Souitou-iop/venerax-configs-enhanced@main/index.json
```

**备用地址（GitHub Raw）**

```text
https://raw.githubusercontent.com/Souitou-iop/venerax-configs-enhanced/main/index.json
```

两个地址对应同一份[源目录](index.json)，任选一个即可。不同客户端的菜单名称可能不同，找不到输入框时，可在漫画源管理页的「来源库」或「漫画源库」里添加。添加源库不会一次安装全部脚本。

> **能看到目录，安装却失败？** 备用地址只改变目录的获取方式。当前索引里的脚本仍从 jsDelivr 下载。可以点下方表格中的源名查看脚本，再对照 `index.json` 里的 `url` 检查下载地址是否可访问。

<a id="update"></a>

## 更新已安装的源

1. 在「漫画源」页点 **检查更新**，更新后核对脚本版本。下表的版本号指源脚本，和客户端版本分开计算。
2. 如果同名源来自多个库，先看已安装条目下方的来源。新版 VeneraX 优先从原来源库检查更新。若要切换到本库，选择从其他来源库更新，或先备份源设置再重新导入。
3. 旧版 `jm`、`nhentai`、`hitomi` 和 `wnacg` 曾使用其他仓库的更新地址。若一直收不到本库更新，优先核对这四个源的来源。Komiic 的索引下载地址固定到对应版本标签，属于预期行为。

**已下架的源**：51漫画和布卡漫画已于 2026-12-25 从本库下架。若本地仍显示这些源，先备份收藏和阅读进度，再决定是否移除。详见[下架记录](CHANGELOG.md)。

<a id="catalog"></a>

## 漫画源概览 (46 个正式维护源)

[综合与多语言](#general) · [官方连载与社区](#official) · [中文搜索](#search) · [首页与分类](#browse) · [画廊与专题](#gallery)

**免登录**指公开内容可尝试直接阅读，不保证全站免费或每章都能打开。**可选登录**指部分功能需要账号。下表保留长期使用提示，近期实测请看[最近一次正文验收](https://github.com/Souitou-iop/venerax-configs-enhanced/actions/workflows/source-assurance.yml)，按需验收只列出本轮检查的源。


<a id="general"></a>

### 综合与多语言

| 漫画源 | 版本 | 登录要求 | 使用提示 |
|---|---|---|---|
| [拷贝漫画](copy_manga.js)<br>`copy_manga` | `v1.6.5` | 可选登录 | 匿名搜索和详情断连时可换线。部分作品可能返回客户端升级或访问限制提示。 |
| [Komiic](komiic.js)<br>`Komiic` | `v1.1.7` | 可选登录 | 可在源设置的「访问域名」中切换 komiic.cc 和 komiic.com。 |
| [MangaDex](manga_dex.js)<br>`manga_dex` | `v1.2.3` | 论坛登录可选 | 支持按语言筛选章节。API 可能返回浏览器验证页，登录论坛不代表 API 可用。 |
| [再漫画](zaimanhua.js)<br>`zaimanhua` | `v1.0.3` | 可选登录 | 支持搜索和分类。每日签到需要登录并开启相应设置。 |
| [包子漫画](baozi.js)<br>`baozi` | `v1.1.9` | 免登录 | 支持选择站点和图片线路。部分入口可能要求验证，详情页也可能因改版解析失败。 |
| [漫画人](manhuaren.js)<br>`manhuaren` | `v2.0.1` | 免登录 | 支持移动站搜索、分类和榜单。 |
| [爱看漫](ikmmh.js)<br>`ikmmh` | `v1.0.9` | 免登录 | 新版章节分批加载图片。不同地区可能返回 403，建议先试直连。 |
| [漫画柜](manhuagui.js)<br>`ManHuaGui` | `v2.0.1` | 免登录 | 支持分组章节。搜索等待上限为 30 秒，站点无响应时会提示重试。 |
| [comick](comick.js)<br>`comick` | `v1.2.3` | 免登录 | 支持多语言作品。单字符搜索可能返回 422，建议输入完整标题。 |
| [Rawkuma](rawkuma.js)<br>`rawkuma` | `v1.0.0` | 免登录 | 日文原版，部分网络访问受限。 |
| [如漫画](rumanhua.js)<br>`rumanhua` | `v2.0.0` | 免登录 | 已迁移到 rumanhua2.com。封面和正文使用不同的请求来源。 |
| [GoDa漫画](goda.js)<br>`goda` | `v1.2.1` | 免登录 | 目录和图片分开加载。部分网络可能在搜索阶段受限。 |

<a id="official"></a>

### 官方连载与社区

| 漫画源 | 版本 | 登录要求 | 使用提示 |
|---|---|---|---|
| [CCC追漫台](ccc.js)<br>`ccc` | `v1.1.1` | 免费章节免登录 | 目录会标出官网限定章节，脚本只读取公开且在开放期内的免费章节。 |
| [少年ジャンプ＋](shonen_jump_plus.js)<br>`shonen_jump_plus` | `v1.1.4` | 免登录 | 日文连载，部分作品限时免费。 |
| [カドコミ](comic_walker.js)<br>`comic_walker` | `v1.1.1` | 免登录 | 日文连载。部分环境能打开作品页，但阅读器未返回正文。 |
| [漫客栈](mkzhan.js)<br>`mkzhan` | `v1.0.1` | 免费章节免登录 | 支持热门列表和搜索。仅验证过免费章节，未验证会员阅读。 |
| [百合会](baihehui.js)<br>`baihehui` | `v1.0.1` | 搜索需登录 | 可直接浏览公开帖子。站内搜索需要账号。 |

<a id="search"></a>

### 中文搜索

| 漫画源 | 版本 | 登录要求 | 使用提示 |
|---|---|---|---|
| [动漫啦](dongmanla.js)<br>`dongmanla` | `v1.0.2` | 免登录 | 支持搜索和分类，章节从作品详情页进入。 |
| [Mangabz](mangabz.js)<br>`mangabz` | `v1.0.0` | 免登录 | 支持搜索和列表。章节图片由阅读页单独请求。 |
| [热辣漫画](hot_manga.js)<br>`hot_manga` | `v1.0.2` | 免登录 | 支持搜索、探索和章节阅读，账号功能未验证。 |
| [漫蛙漫画](manwaba.js)<br>`manwaba` | `v2.0.5` | 免登录 | 支持列表和搜索。与名称相近的其他站点请按标识符区分。 |
| [漫小肆](mxs.js)<br>`mxs` | `v1.0.2` | 免登录 | 源设置提供多个站点域名。 |
| [X漫画](xmanhua.js)<br>`xmanhua` | `v1.0.0` | 免登录 | 支持搜索和列表，图片加载依赖章节接口。 |
| [思思漫画](sisimanhua.js)<br>`sisimanhua` | `v1.0.3` | 免登录 | 探索只展示首页，搜索可翻页。长目录截断会重试，部分章节图片地址残缺。 |
| [嬉皮漫画](hipmh.js)<br>`hipmh` | `v1.0.1` | 免登录 | 使用独立接口获取章节和图片。 |
| [W漫画](wmanhua.js)<br>`wmanhua` | `v1.0.5` | 免登录 | 支持标题搜索和首页浏览。 |
| [神奇漫画](shenqimanhua.js)<br>`shenqimanhua` | `v1.1.1` | 免登录 | 支持从搜索或探索页进入作品。 |
| [漫本](manben.js)<br>`manben` | `v1.0.1` | 免登录 | 搜索结果和首页列表都可进入详情，图片由阅读页另行加载。 |
| [漫画看](mhkan.js)<br>`mhkan` | `v1.0.2` | 免登录 | 阅读页会跳转，章节链接可从页面原文补取。 |
| [动漫屋](dm5.js)<br>`dm5` | `v1.0.0` | 免登录 | 使用动漫屋移动站，图片域可能限制部分网络。 |
| [极速漫画](jisu.js)<br>`jisu` | `v1.0.0` | 免登录 | 支持搜索和排行，章节图片链接可能过期。 |
| [优酷漫画](ykmh.js)<br>`ykmh` | `v1.0.3` | 免登录 | 网关错误会重试一次。持续出现 HTTP 520 时请稍后再试。 |
| [次元漫画](cycomic.js)<br>`cycomic` | `v1.0.1` | 免登录 | 实时搜索不分页。目录能打开时，正文图床仍可能返回 403。 |

<a id="browse"></a>

### 适合从首页或分类进入的源

| 漫画源 | 版本 | 登录要求 | 使用提示 |
|---|---|---|---|
| [看漫画](kanman.js)<br>`kanman` | `v1.0.0` | 免登录 | 搜索会使用排行榜条目做匹配，可能找不到站内其他作品。 |
| [热门漫画](remenmanhua.js)<br>`remenmanhua` | `v1.0.0` | 免登录 | 优先从首页进入，站内搜索不稳定。 |
| [漫画皮](manhuapi.js)<br>`manhuapi` | `v1.0.0` | 免登录 | 搜索无结果时会回退到列表，请核对作品标题。 |
| [知音漫客](zymk.js)<br>`zymk` | `v1.0.0` | 免登录 | 优先按列表排序浏览，关键词搜索可能返回空结果。 |

<a id="gallery"></a>

### 画廊与专题

| 漫画源 | 版本 | 登录要求 | 使用提示 |
|---|---|---|---|
| [禁漫天堂](jm.js)<br>`jm` | `v1.4.6` | 可选登录 | 公开章节返回空列表时会尝试其他线路。登录和限流响应不会触发这项重试。 |
| [Picacg / 哔咔](picacg.js)<br>`picacg` | `v1.0.10` | 必须登录 | 搜索和阅读需要账号。自动验收未覆盖登录后的正文。 |
| [E-Hentai](ehentai.js)<br>`ehentai` | `v1.2.6` | 可选登录 | 部分内容需要登录。支持标签翻译，部分画廊可能没有返回图片。 |
| [nhentai](nhentai.js)<br>`nhentai` | `v2.0.1` | 免登录 | 可选 API Key。请勿在反馈中公开密钥。 |
| [hitomi.la](hitomi.js)<br>`hitomi` | `v2.0.2` | 免登录 | 部分图片使用 AVIF。设备能否显示还取决于解码支持。 |
| [紳士漫畫](wnacg.js)<br>`wnacg` | `v2.0.3` | 免登录 | 支持移动版列表和排行。登录可能需要站点验证。 |
| [H-Comic](hcomic.js)<br>`hcomic` | `v1.0.0` | 免登录 | 支持搜索和画廊列表。 |
| [JComic](jcomic.js)<br>`jcomic` | `v1.1.1` | 免登录 | 图片地址有效期较短，旧章节加载失败时可重新打开。 |
| [肉漫屋](roum27.js)<br>`roum27` | `v1.1.1` | 免登录 | 可配置访问域名。部分网络会返回缺少正文的页面。 |

<a id="help"></a>

## 遇到问题时

先用同一部作品依次测试搜索、详情、章节目录和正文图片。记录最早失败的一步，便于判断是搜索接口、作品目录还是图片服务器出了问题。

| 现象 | 先做什么 |
|---|---|
| 找不到作品 | 换用完整标题或从首页、分类进入。部分源只搜索榜单或只返回一页。 |
| 目录为空或章节明显缺失 | 刷新详情，对照原站同一作品。若是免费或限时开放的章节，确认仍在开放期内。 |
| 能看目录，正文空白 | 重新打开章节，再对比另一章。只有某一章失败时，反馈时请写清章名。 |
| 提示 401、403、429 或浏览器验证 | 检查登录状态和站点提示。遇到限流先暂停，避免连续刷新。 |
| 连接超时或返回 520 | 在同一网络打开原站作对照。原站也打不开时，先查看近期巡检和已有反馈。 |

仍可复现时，请先[搜索已有问题](https://github.com/Souitou-iop/venerax-configs-enhanced/issues)，再[提交反馈](https://github.com/Souitou-iop/venerax-configs-enhanced/issues/new)。可复制下面的模板。

```text
漫画源名称、标识符和脚本版本：
客户端、版本和系统：
网络环境（直连或代理、大致地区）：
作品名、章名或搜索词：
复现步骤和报错原文：
同一网络下原站能否打开：
```

截图和日志请先遮住账号、Cookie、令牌、密钥及带签名的完整图片链接。不要上传整份客户端数据。

## 怎么看巡检结果

网站首页能打开，阅读页的图片仍可能加载失败。下列时间均为北京时间，实际运行可能延迟。

| 你想确认什么 | 去哪里看 |
|---|---|
| 网站入口是否连通 | [网站巡检](https://github.com/Souitou-iop/venerax-configs-enhanced/actions/workflows/health-check.yml)每天计划在08:15、20:15 运行。大陆节点缺项表示未测。 |
| 脚本能否读到正文 | [VSA 正文验收](https://github.com/Souitou-iop/venerax-configs-enhanced/actions/workflows/source-assurance.yml)每天 11:30 选源，周日全量，其他日子按变化和异常复查。手动运行也会全量检查。 |
| 社区有哪些变化 | [社区追踪报告](https://github.com/Souitou-iop/venerax-configs-enhanced/issues/1)归并同站候选，只在结果变化时更新。不会自动安装外部脚本。 |

进入一次运行的 **Summary** 查看逐源结果。某次运行失败，可能只有个别源出错。按需运行未列出的源，需回看最近一次全量报告。

- **网站巡检**的 `OK_CONN` 只表示入口连通，`OK_DATA` 表示数据接口可解析，`OK_CONTENT` 表示取到了符合图片格式的字节。
- **正文验收**的 `PASS` 表示实际运行源脚本并取得样本图片。详情中 `runtime_image_bytes` 只确认字节，`runtime_image_decoded` 表示样本已解码。抽样通过不保证所有作品都能读。
- `FAIL` 表示某一步失败，`ERROR` 表示执行器或验收环境异常。访问受限（`BLOCKED`）、豁免（`SKIP`）和证据不足（`UNVERIFIED`）都不计为通过。

维护者可查看[验收与配置说明](docs/vsa.md)、[历史诊断说明](docs/vsa-diagnose.md)和[完整更新日志](CHANGELOG.md)。提交脚本变更时请同步更新 [index.json](index.json) 和上表的版本号。

## 使用边界

本项目不托管漫画内容，也不提供会员权益。请遵守所在地法律及第三方平台的使用条款和年龄限制，只访问自己有权阅读的内容。第三方站点的开放范围、登录要求和可用性可能随时变化。
