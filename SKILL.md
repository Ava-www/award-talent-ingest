---
name: award-talent-ingest
description: 系统采集获奖人才（诺贝尔奖、菲尔兹奖、图灵奖及其他科学奖项）全字段档案资料并生成带逐字段来源证据的Excel、Markdown和JSON。支持两种输入：(1) 输入一个或多个人名（如“查某人全部资料/深度补全某得主档案”）；(2) 输入奖项和年份或届次（如“2024诺贝尔物理学奖得主”“近十年图灵奖名单及档案”），先核官方完整名单再逐个采集。覆盖网站全部14个分组96个字段：基本信息、家庭背景与父母具体单位、国内外与地方多语种新闻、本硕博学习经历与博士导师论文、职业履历、代表作DOI与被引核验、ORCID防同名核验、机构与平台、工作地与方向经纬度、学术影响力与合作网络、科研项目与社会影响。带字段质检和原文引句真实性核验，支持头像下载、跨平台安装分享；在本机数据库环境下支持安全写底表热重载入库。Use when asked to collect, build, enrich or verify full biographical, educational, family, career and research profiles of prize laureates into verifiable spreadsheet profiles.
---

# 拔尖创新人才全字段采集与档案生成

本 Skill 让任何安装了它的 AI 智能体（豆包 Agent、Codex、支持 Agent Skills 的沙箱等）把“采集一个人/一批得主的全部资料”做成一套固定、可核验、可交付的系统工程，而不是只凭记忆填表。

## 先读原则（不可妥协）

1. **认人先于填数**：每条事实至少核对一个身份锚点（英文原名、出生年/地、母校或导师、官方个人页 URL）。同名陌生人坚决不合并。
2. **查不到留空 `''`**：字段 `v[i]` 严禁写“没有查到/未查到/未找到/暂无/待补”等占位词；把查过哪些渠道、为什么留空写进记录顶层 `notes`。绝不推断或编造学历、年份、单位、经费、ORCID 或指标。
3. **证据可追溯（正式交付默认严格门禁）**：每个非空检索事实字段在 `profile.json` 的 `field_evidence` 中绑定 `{url, quote}`（来源 URL + 该网页正文里的**逐字原句**），且该 URL 的正文必须已存入 `sources.json` 供脚本逐字核对。`audit_fields.py` 与 `build_deliverables.py` **默认开启严格模式**：缺证据、缺正文缓存、引句不在正文、学历/亲属/年份与引句语义不对应，一律判为 **error 并拦截正式导出**（缺依据的字段宁可留空）。
   - **`kind="api"` 仅限 11 个硬指标列白名单** `{51, 53, 56, 65, 71, 72, 73, 77, 78, 79, 80}`，其他列（如父母最高学历 12/13）只要出现 `kind="api"` 直接报 `api_evidence_on_non_api_field` 并继续按正文核验。白名单内的 API 证据**也必须能在 `api_cache/` 找到对应 URL 的真实接口 JSON 响应并核对具体数值/身份/署名/分页链复算值**（如 `72` 对照缓存作者 JSON 的 `works_count`、`77–80` 按游标链从第一页读到底重算），仅有 `kind="api"` 标签或自写引句一律不算数。
   - **锚定列 `{0,1,2,17,18,20}` 不再免检**：必须用 `profile.url`（官方得主页）在 `--sources` 缓存正文里核对英文姓氏+完整首名、获奖年份、奖项族（图灵/菲尔兹/诺贝尔）与学科线索（找不到官方页匹配时可用对应锚定列单独绑定的合规网页证据补齐），且 `v[0]` 必须符合 `年份-学科-中文姓名` 规则。因此**官方页正文务必写进 `sources.json`**。
4. **硬指标交给脚本算**：ORCID、论文数、被引、代表作、合作网络指标、经纬度一律通过 `scripts/verify_metrics.py` 核验接口，不手编。

## 两种运行模式（自动判断，不强迫依赖本地网站）

- **独立交付模式（默认，适配他人电脑 / Codex / ChatGPT 技能环境）**：不依赖任何本地网站。最终产出：
  - `拔尖创新人才档案_汇总.xlsx`（与网站一致的分组表头与可见 95 列，默认隐藏代表作DOI列 56；含「拔尖创新人才档案」「字段来源与证据」「采集质检与说明」「人物去重索引」四个工作表）；
  - 每人一份按 14 组排版的 Markdown 深度档案（带证据链接）与标准 `json` 文件；可选打包 zip 供下载。
- **数据库联动模式（仅在作者本机或确实有本地数据库时启用）**：当以下两个条件**同时满足**时，在通用交付物之外再执行入库与同步：
  1. 当前 Skill 目录下存在 `scripts/upsert_base.py`（作者私有维护版才有此脚本，公开分享版不含）；
  2. 自动检测到本机项目目录（含 `人才采集助手/网站`）或本地 `http://127.0.0.1:18769` 服务可访问。
  - 他人电脑或 ChatGPT 云端沙箱即使出现同名文件也**不要**尝试连 SSH、改数据库或访问本机 IP，直接走独立交付模式输出 Excel/Markdown/zip。

把下面路径记清（首次使用前替换为本机真实路径）：
- `SKILL_DIR` = 当前这份 `SKILL.md` 所在的目录（内含 `scripts/` 与 `references/`）。
- 所有脚本都自带纯标准库依赖（`verify_metrics.py` 内部调用同目录 `metrics_core.py`）。只有 `build_deliverables.py` 生成 `.xlsx` 需要 `openpyxl`（若沙箱没装，可先尝试安装；装不上时脚本自动降级输出 UTF-8 CSV，不会报错中断）。
- 若环境配置了 `OPENALEX_API_KEY` 环境变量（或运行 `verify_metrics.py` 传 `--api-key`），OpenAlex 调用会带 Key。**安全设计：Key 只在 Python 发起 HTTP 请求的瞬间临时附加到请求地址；缓存哈希、缓存文件名、`missing_urls.txt`、报错消息和 `notes` 一律使用去掉 Key 的 URL，不会把 Key 写进任何落盘文件或错误信息**。**实测 OpenAlex 按信用预算限流：不配 Key 时同一 IP 共享每天约 1000 积分的匿名小预算（搜索一次约 10 积分），共享网络/云端 IP 经常耗尽报 429；带个人免费注册的 Key 每天有约 10000 积分**。没配 Key 时脚本也能跑，但**批量多人采集强烈建议先让用户配一个自己在 openalex.org 免费注册的 API Key**；若结果里 `missing_urls_count > 0`，按输出的 `how_to_fill_missing` 提示补 Key 重跑或用网页工具把缺失 JSON 补进缓存后重跑（用网页工具抓 `missing_urls.txt` 里的无 Key 地址即可，切勿自行拼接 `api_key`）。

开始前按需读取以下参考（全部位于 `references/` 一级目录，不要在 references 里互相嵌套依赖）：
- `references/fields.json`：96 列精确字段名、14 个分组起点、字段性质分类、格式规则（**组装 `v` 前必读**）。
- `references/field-research-matrix.md`：**全字段检索矩阵**，14 个分组每一列的来源、检索词模板、格式与防错规则（**逐项采集前必读**）。
- `references/qa-and-evidence-rules.md`：`profile.json` / `field_evidence` / `sources.json` 格式、quote 原句规则、按奖项找全得主的核验方法、质量门禁、禁联网沙箱兜底法。
- `references/deep-research-guide.md`：父母具体单位/职业、国内外地方新闻与多语种（法/德/日/俄/西等）深挖矩阵、网页抓取工具死路与微信/JS 页面处理技巧（**查家庭与成长背景前读**）。

## 输入入口 A：按人名采集（支持一个人或一批人名）

1. 解析用户给的姓名（中文名、英文名或两者）。若缺英文原名，先搜索该人（加上奖项或单位关键词消歧）确认其官方英文全名与身份。
2. 若用户没给奖项，先确认此人获得的对应奖项、学科与年份，据实填写 `v[17]`、`v[18]`、`v[20]`；若同名者较多（普通学者而非公众熟知得主），先用“出生年份 + 机构 + 领域”确认目标对象，必要时向用户确认是哪位。
3. 进入下面的「七阶段系统流程」。名单里有多人时，为每人独立建 `profile.json`，全部跑完后一起生成汇总 Excel。

## 输入入口 B：按奖项/届次采集（先找全官方名单，再逐个走流程）

1. 从用户描述中解析 `奖项 + 年份`（或年份区间，如“近十年图灵奖”）。时间窗口含糊时明确你采用的起止年份（例如以当前年份计最近十届）。
2. 按 `references/qa-and-evidence-rules.md` 第 4 节从官方名单页核对**该届全部得主名单与人数**（注意并列获奖：图灵奖常 1–3 人、菲尔兹奖一届多人、诺奖单项最多 3 人；注意 50 年提名保密、跨年颁奖等细节），至少用第二个可靠来源交叉核对人数与英文拼写。
3. 把确认后的名单写成 `roster.json`（每项含 `cn, en, year, discipline, prize, official_url`）。若用户没有明确说“先给我看看名单再做”，在核对无误后直接对名单里**每一个人**逐个执行七阶段系统流程，不漏并列得主；若一届人数很多（超过 8 人）且用户未指定全部年份，先告知人数并按届分批推进。

## 七阶段系统流程（对名单中的每一位执行第 1–5 步，再统一做第 6–7 步）

先在工作目录下建立工作文件夹（如当前目录 `award_talent_work/`），为每人建子目录 `award_talent_work/persons/<编号>/`。

### 第 1 步：编号、字段底版与查重
- 确定 `cn`（中文姓名）、`en`（拉丁原文全名）、`year`（4 位字符串）、`disc`（学科简称：图灵奖=`计算机科学`、菲尔兹奖=`数学`、诺奖按学科写`物理`/`化学`/`生理学或医学`/`经济学`，如库内已有同类记录则与库内写法一致）。
- 生成 `v`（96 个空字符串）与 `id = f"{year}-{disc}-{cn}"`（这是网站既定的“获奖事件编号”规则）。底版可先填 `v[0]=id, v[1]=cn, v[2]=en, v[17]=奖项名, v[18]=year, v[20]=disc`。
- **同一人多次获奖、稳定 `person_id` 与重复编号处理**：若同一人获得两个不同奖项/年份（如辛顿的诺奖与图灵奖），在库内按各自的 `年份-学科-姓名` 建两条独立记录并在 `notes` 中互相注明；但**同一批次中绝不允许出现两个相同的 `id`/`v[0]`**，审计脚本一旦检出重复 `id` 会报 `duplicate_id` 错误并拦截正式导出（`upsert_base.py` 也会直接拒绝同批重复 id）。
  - **跨奖项统计人数请用 `person_id`，不要直接数事件行**：为关联同一人的多次获奖事件，每份档案另有稳定人物标识 `person_id`（存放在 `profile.json` 顶层、导出 JSON 顶层、Markdown 头部、`person_index.json` 与 Excel「人物去重索引」工作表；**绝不插入 `v` 的 96 列**，网站底表列结构不变）。`person_id` 默认优先生成自核名 ORCID（`ORCID:0000-...`），无 ORCID 时退化为 `NAME:<规范化英文全名>:B<出生年>`（缺出生年时尾标 `:B?`，跨批关联前建议补 `person_id` 或核名 ORCID）；也可在输入或 `profile.json` 显式传同一个 `person_id` 把同人记录绑在一起。`audit_report.json` 的 `person_index` 自动汇总 `unique_person_count_by_person_id` 与 `multi_award_persons` 多次获奖人清单。
- 若走数据库联动模式，先拉 `http://127.0.0.1:18769/data` 按中文名或英文原名查重：已存在则本次为“补全/更新模式”（之后用 `upsert_base.py` 的 `updates` 增量格式，不改 `0, 2, 18, 20` 锁定列）。

### 第 2 步：全分组正文检索与留档
按 `references/field-research-matrix.md` 的 **14 个分组依次过一遍**，不要只盯家庭和教育就收尾：
1. 读奖项官方页（`facts` 拿获奖时国籍 `19`、获奖机构 `21`、官方贡献说明 `22`、奖金份额 `25`、共同获奖人名单写 `83`；`biographical` 自传与 `interview` 访谈拿出生年月日 `7`、成长地 `11`、父母 `12–16`、求学经历；图灵奖 `amturing.acm.org` 与 ACM 官方新闻稿；菲尔兹奖 IMU 官网与颁奖报告）。
2. 读本人个人主页、CV PDF、维基百科正文（中/英/出生地母语）及其外链里的大学官方 bio，覆盖教育 26–45、博后与任职 46–50、机构与实验室 58–61、迁移 63–70。
3. 按 `deep-research-guide.md` 做**父母具体单位与地方新闻多语种深挖**（县镇、中学、地方党报/融媒、外语亲属称谓与职业词组合），补 `12/13/14/15/16/11/16`。
4. 查专门来源补影响力/网络/社会面：`mathgenealogy.org` 补博士导师 `44`、论文题目 `45`、博士生数 `82`（注明统计出处）；官方榜单查 `75`；官方 CV 与资助数据库查项目角色 `87`；权威媒体与官方资料写同行评价 `76`、社会贡献定性描述 `95`。C 类难统计数字无权威出处坚决留空。
5. 每读一篇正文，把 `{"url": 实际URL, "label": 简短标题, "status": 200, "text": 正文文本}` 追加保存到公共的 `award_talent_work/sources.json`（多人共用同一个数组文件）。挑到确认是本人的官方肖像 URL 后记入该人 `profile.img`（若下载受限可先存图片文件路径）。

### 第 3 步：运行硬指标核验脚本
为每个人写 `input.json`（包含 `cn, en, prize, year, discipline, birth_place, birth_country, org` 以及已经查到的 `work_place`（城市英文名）、`work_country`、已核实的 ORCID 或 `oa_id`（若有），以及当前已填好的部分 `v`）。运行：

```bash
python3 "<SKILL_DIR>/scripts/verify_metrics.py" \
  --input "<person_dir>/input.json" \
  --sources "award_talent_work/sources.json" \
  --output "<person_dir>/metrics_result.json"
```

- **OpenAlex 本人身份严格确认（防同名串号）**：脚本不再靠“名字+国家+发文量”打分自动选人（`works_count` 绝不作为自动确认依据），姓名与机构核对均按严格规则执行：
  1. **ORCID 完整姓名核名**：通过 ORCID 官方 `personal-details` 提取嵌套 `family-name.value` 与 `given-names.value`——姓氏须与目标英文姓一致，**首个完整名（长度≥2）必须与目标首个完整名一致**（`Robert Robson` 对 `Richard Robson` 直接拒绝；`G. Brassard` 或 `R. Robson` 这类**只有首字母缩写的来源名/署名一律返回 `initial_or_incomplete` 转人工待核，绝不自动通过**）。若本人确有昵称/中间名署名差异（如 `Bill` 对应 `William`），须在有来源支撑时通过 `--name-variants` 或输入 JSON 的 `name_variants` 数组显式声明**完整变体全名**（仍不接受纯首字母变体）。
  2. **两条自动确认 OpenAlex 节点的路径**（满足其一且唯一才自动合并指标）：
     - 路径 A：已核名 ORCID 精确匹配 OpenAlex 节点，且该节点 `display_name` 也满足完整姓名核对、ORCID 无冲突；
     - 路径 B：**已知代表作 DOI**（显式传 `--known-dois` / 输入 JSON `known_dois` 数组，或取自 `v[56]`）逐篇查 OpenAlex 单篇署名作者（`given_ok` 完整姓名核对），并满足以下交叉条件之一：该节点 ORCID 官方完整核名一致；**或机构身份完整匹配**——按单个机构计算剔除纯结构通用词后的关键词 **Jaccard ≥ 0.6**（或 raw 署名串完整包含目标机构规范串 / Jaccard ≥ 0.75），**共享单个地域泛词不能确认**（如 `University of California, Berkeley` 与 `University of California, San Diego` 只共享 `California` 重合度约 0.25，拒绝；`Columbia` 与 `British Columbia` 0.5 也拒绝）。脚本会扫描最多 6 个候选 DOI 的所有署名作者：**恰好 1 个不同 OpenAlex 节点**符合才自动确认；出现 **≥2 个不同候选节点**时判「作者身份待核（多候选歧义）」，**拒绝遇到第一个匹配者就返回**。
  - 若以上都不满足：脚本输出 `作者身份待核`（附近似候选供人工参考），**论文数 72、被引 73、代表作 51/53/56、合作网络 77–80 一律不自动填写**。手动给的 `oa_id`（`oa_id_hint`）同样必须通过完整姓名+完整机构/ORCID 交叉核验。
  - **ORCID 扫描归属（防从多人共用资料抢编号）**：从 `research_sources` 正文自动扫描 ORCID 时，只接受 ORCID 前方 120 字符局部窗口内同时出现目标姓氏与完整首名的候选，再过官方完整核名；若不同来源验证出 **≥2 个不同 ORCID** 都通过核名，判多人资料歧义，**一个都不自动采纳**并在 `notes` 说明，请人工核实唯一编号后显式填 `v[71]`（预填的 `v[71]` 同样过 MOD 11-2 与官方完整核名，核名通过后自动生成缓存证据）。
- 联网正常且身份确认后，脚本会产出 ORCID 71、代表作 51/53/56、论文数 72、总被引 73、城市方向经纬度 65 以及合作指标 77–80（`--no-network` 可关掉网络指标省请求）。所有 API 接口原始 JSON 响应缓存在 **`api_cache/` 目录**（默认 `<metrics_result.json所在目录>/api_cache`，可用 `--cache-dir` 指定；**缓存文件名是去掉 `api_key` 后完整 URL 的 sha256 前 32 位**）。后续审计/导出请把 `--api-cache` 指向该目录（若与 `profile.json`/`sources.json` 同级会自动探测）：
  - **77 累计合作者人数（全生涯口径）**：分页拉取该作者**全部作品**剔除 `paratext` 后计算生涯去重合作者（上限 10000 篇保护）；只有游标到底（`next_cursor` 耗尽）才填入 77，未拉全留空并在 `metrics_detail` 记录部分统计，**绝不拿近期样本冒充累计**。审计时也必须能在 `api_cache` 找到完整游标分页链，否则报 `api_response_not_cached`。
  - **78/79 国际合作与跨机构合作比例（全生涯口径，v1.3.0 起与 77 同为全生涯非 paratext 口径）**：78 = 作品国家代码并集≥2 国的作品数 / 至少含 1 个可解析国家代码的作品数；79 = 作品根机构（`lineage[0]`）并集≥2 个的作品数 / 至少含 1 个可解析根机构的作品数（4 位小数）。**缺失信息单独记、不混入分母**：国家/机构缺失的作品剔除出分母（既不算合作也不算非合作），分别记在 `metrics_detail.career_78_79_detail.country_missing_works` 与 `inst_missing_works`；有效分母为 0 或游标未拉全一律留空。
  - **80 合作网络密度（口径 A：窗口前 100 合作者子网密度，列名保留“合作网络密度”）**：窗口默认最近 10 个完整自然年（如 2026 年采集对应 `2016–2025`；可用 `density_window` 显式指定，写入 `metrics_detail.col80_window_list` 与 `evidence` 保证跨年审计复算同一窗口）。在窗口非 `paratext` 作品内排除本人与未解析 ID 的 `n:` 姓名项，按合作频次降序（平局按 ID 字典序）取前 100 合作者集合 S（节点数 N=len(S)），统计 S 内共同署名无向边数 E，密度 `d=E/[N(N-1)/2]`（4 位小数）。**`N<2`（分母为 0）或窗口样本未拉全（游标未到底且最早年份 > y0）一律留空**。另计算剔除作者数>50 超大合作组的敏感性密度存于 `metrics_detail.col80_density_detail`（参考用，不写入列 80）。`compute_network_metrics` 生成端与 `audit_fields.py` 审计端共用 `compute_network_stats_from_works` 纯函数，公式零漂移。
  - **获奖前五年合作指标（研究专用）**：自动按获奖年份 `v[18]` 往前推 5 个完整自然年（`[获奖年-5, 获奖年-1]`，严格不含获奖当年与获奖后）统计“窗口内合作者人数”和“重复合作者比例（合作≥2篇的合作者占比）”，连同窗口起止日期、纳入论文数、查询日期与完整性标记写入结果 JSON 的 **`metrics_detail.pre_award_5y`** 及 `notes`（不新增网站列，不破坏 96 列结构）。
- 若运行环境 Python 禁联网：查看 `metrics_result.json` 的 `missing_urls_file`（`missing_urls.txt`）和 `cache_dir`。**清单里的 URL 已全部去掉 `api_key`**。用你自己的网页工具逐个访问这些 URL（不要自行加 Key 参数），把返回的 JSON 按 `sha256(line).json` 存进 `cache_dir`（`hashlib.sha256(line.encode('utf-8')).hexdigest()[:32]+'.json'`，其中 `line` 就是 `missing_urls.txt` 里该行 URL 原文，精确算法见 `qa-and-evidence-rules.md` 第 7 节），然后重新运行上面的命令（可加 `--offline` 加速）。完成后你同样会得到完整的 `merged_v` 和 `evidence`。

### 第 4 步：组装 profile.json 与逐字段证据
- 以 `metrics_result.json` 的 `merged_v` 为基底，把第 2 步从正文中核实的检索字段（严格按 `fields.json` 对应列索引）填入对应位置，并给每个填入的非空检索字段写 `field_evidence[str(列索引)] = {"url": 来源URL, "quote": 该URL正文里的逐字原句}`（若后来人工核对或替换了代表作 `51`，把 `53`、`56` 同步更新并把 `field_evidence['51']` 更新为该论文的 DOI 链接证据）。
- 把 `metrics_result.json` 里的 `evidence`（API 来源证据）合并进 `field_evidence`，并把 `metrics_result.json` 的 `metrics_detail`（含全生涯/样本口径元数据与 `pre_award_5y` 获奖前五年指标）与 `person_id` 保存到 `profile.json` 顶层同名字段（保留在 JSON 与导出索引中，供后续研究区分同人多次获奖与样本口径）。
- 写好顶层 `id, prize, url（官方个人页）, home（个人主页）, img（头像URL）, notes（核查笔记与留空原因说明）`，保存到 `<person_dir>/profile.json`。**请把 `url`（官方得主页）抓到的真实正文一并存进公共 `sources.json`**（锚定列严格核对官方正文；若某页是反爬拦截页 403/空壳，换同奖官方新闻稿页或大学官方得主介绍页，别存空文本冒充官方正文）。

#### 字段格式与原文证据门禁（必用 `scripts/field_gates.py`，细则见 `references/field-gates-and-indicators.md`）
在往 `profile.json` 填入以下字段前，调用 `scripts/field_gates.py` 中的纯函数做门禁（先用 `python3 scripts/field_gates.py --self-test` 确认脚本完好）：
- **入学年份 30/36/42**：只填有官方原文入学证据的（自传/官方访谈第一人称入学句、含本人姓氏主语的官方传记句、或大学官网 CV `Education` 明确就读区间 `YYYY–YYYY 学位` 的起点年），过 `validate_enrollment_year(col, yr, quote, grad_year, en_surname)`。**严禁毕业年减学制反推**；拦截亲属/父辈 `He went to college`（无本人主语佐证）与 `entered government service`（进入政府工作）等陷阱。自传多只写授位年少写入学年，低填写率正常，宁缺勿反推。
- **其他重要奖项 23**：按 `国际大奖` / `国家级` / `校级荣誉` 三层标签写入 `国际大奖：奖名（年）`（普通名誉博士学位 honorary doctorate 默认不计入校级荣誉），用 `format_award_item_23` 保留原值追加。写入前用 `award_quote_is_self` 做本人归属门禁（防止自传里提到同行如 Atiyah 的菲尔兹/阿贝尔奖而错算给传主）。存量未加前缀格式不强行改写。
- **大科学装置 61**：格式 `中文装置名（English）——本人与装置关系`，用 `format_facility_item` 强制校验关系非空且具体（如首席研究员、探测器研制关键贡献者、项目领导角色等），不能只写装置名。纯理论/数学/经济/CS 等不涉及装置者留空属正常学科属性。
- **机构类型 59**：仅限 `大学`/`研究机构`/`企业`/`医院` 四词（按获奖时本人主职）。遇到企业+高校或医院+独立研究所主职并列歧义，先过 `institution_type_defer_check`，`defer=True` 则留空并列入待用户拍板清单，不默认填“大学”。
- **工作地 63 与机构名称 58**：63 格式 `中文地名（English地名），国家中文`（`validate_workplace_63`）；58 及文本字段用 `clean_html_entities` 清洗 HTML 实体（如 `&eacute;`）。
- **代表作 DOI 与 OpenAlex 提取**：从正文或作品列表提取 DOI 用 `field_gates.extract_dois`，兼容含括号 `<>` 的旧式 Crossref DOI（切勿用截断括号的正则造成 OpenAlex 404 而漏掉作者节点绑定）。
- **ORCID 71 错号清理**：凡预填或搜到的 ORCID 须过 MOD 11-2 与官方 `personal-details` 完整首名核对（例如 `Simon Johnson` 被错绑到 `Seth Johnson` 时必须清空并改核本人节点）。若错号源自底表原 Excel 而修订清空后仍被回写，须同步清理缓存里的 `confirmed_orcid` 并检查展示端 `orig_orcid` 回退优先级（详见参考文档第 6 节）；绝不改用户原始 Excel 底表。

### 第 5 步：下载与校验头像
```bash
python3 "<SKILL_DIR>/scripts/fetch_photo.py" --url "<官方头像URL>" --out "<person_dir>/photo.jpg"
# 若沙箱里 Python 下载不了图片、但你已把图片保存到本地，则用：
python3 "<SKILL_DIR>/scripts/fetch_photo.py" --file "<本地图片路径>" --out "<person_dir>/photo.jpg"
```
确认输出 `ok: true`（若环境无 Pillow，会保存原始图片字节并在输出 `note` 如实说明，不要谎称已转 JPEG）。实在没有官方肖像就不伪造图片，在 `notes` 说明“官网无公开高清肖像，使用姓名占位”。

### 第 6 步：全字段质量审计（严格证据默认门禁）
在准备生成交付物前，对所有人统一运行（`--sources` 必传，脚本默认开启严格证据模式；`--api-cache` 指向 `verify_metrics.py` 缓存目录，若缓存目录在 `sources.json` 同级会自动探测）：

```bash
python3 "<SKILL_DIR>/scripts/audit_fields.py" \
  --profile "award_talent_work/persons" \
  --sources "award_talent_work/sources.json" \
  --api-cache "award_talent_work/api_cache" \
  --out "award_talent_work/audit_report.json"
```

- 若退出码非 0（存在 error）：打开 `audit_report.json` 逐条处理：
  - `placeholder` → 改为 `''` 并写进 `notes`；
  - `orcid_checksum` / `geo_format` → 重核或留空；
  - `missing_evidence` / `missing_api_evidence` → 为事实字段补 `{url, quote}` 证据（API 硬指标必须重跑 `verify_metrics.py` 获取 `kind='api'` 证据与缓存，不可手填）；
  - `api_evidence_on_non_api_field` → 非 API 白名单字段用了 `kind='api'`，去掉该标签并补真实网页 URL + 原文引句；
  - `api_response_not_cached` / `api_value_mismatch` / `api_identity_mismatch` / `inconsistent_author_id` → API 数值在 `api_cache` 原始 JSON 中不存在、数值不一致或身份/作者节点不一致：一律以 `verify_metrics.py` 在 `--api-cache` 下重新实跑产出的 `found`/`merged_v` 与 `evidence` 为准（已证实的数值/身份错配**即使加 `--no-strict-evidence` 也不会放行**）；注意手动替换代表作 `51` 后不要再保留 `kind='api'` 标签，除非对应 DOI 真的在 `api_cache` 里且含本人署名；
  - `anchor_official_url_missing` / `anchor_official_source_not_cached` / `anchor_official_mismatch` / `anchor_id_format_mismatch` → 补 `profile.url` 并把官方页正文写进 `sources.json`，核对中文/英文姓名、年份、奖项与学科是否与官方名单对应、编号是否符合 `年份-学科-中文姓名`；
  - `sources_not_provided` / `source_not_cached` → 把对应来源网页的实际正文补进 `sources.json`（`[{url, text}]`）；
  - `quote_not_in_source` / `quote_too_short` → 回到该 URL 的真实 `text` 里复制原句替换 `quote`（若正文没有这句话支撑，宁可把该字段值清空并在 `notes` 说明证据不足）；
  - `semantic_evidence_mismatch`（学历字段引句无学历/学位线索）/ `kinship_evidence_mismatch`（引句缺对应亲属称谓）/ `year_value_not_in_quote`（填写的年份不在引句中）→ 重新换用真正支撑该字段、且包含对应信息的原文句子；实在找不到就把该字段留空（例如“母亲是小学教师”只能填母亲职业，不能用来填母亲最高学历）；
  - `duplicate_id` → 同批两条记录撞编号，核对是否重复采集；若确为同一人两次获奖，按各自获奖年份生成独立编号，共用同一 `person_id`（优先用核名 ORCID 自动生成）并在 `notes` 互注（跨奖项人数按 `audit_report.json` 的 `person_index.unique_person_count_by_person_id` 去重）；
  - 年份倒挂类 `year_order` → 回查 CV 修正年份。
- 修正后重跑审计直到 `ok: true`。审计严格模式可通过 `--no-strict-evidence` 关闭供调试预览，但正式交付绝不应关闭。

### 第 7 步：生成交付包（以及本机联动入库）

**通用交付（所有环境都做；内部同样执行默认严格审计，不会绕过第 6 步门禁）**：
```bash
python3 "<SKILL_DIR>/scripts/build_deliverables.py" \
  --profiles "award_talent_work/persons" \
  --sources "award_talent_work/sources.json" \
  --api-cache "award_talent_work/api_cache" \
  --out-dir "拔尖创新人才档案输出" \
  --zip "拔尖创新人才档案交付包.zip"
```
- 审计不通过时脚本以退出码 2 拒绝生成正式 Excel，只写 `audit_report.json` 与 `candidates_pending.json`（把所有“有值但证据不足/语义不符”的字段集中列为待核候选，方便你决定补证还是清空）。
- 只有排查问题时才显式加 `--allow-errors` 导出草稿：此时文件名强制为 `拔尖创新人才档案_候选诊断稿_未过审.xlsx`（`is_candidate_draft: true`），Markdown 与 Excel 说明页也会标明“候选诊断稿”，避免被误当正式档案使用或入库。
- 导出文件按编号命名并做防撞处理（同批内重名自动加序号后缀，绝不后写覆盖前写）。
- 如果环境支持把本地文件交付给用户下载（如豆包的 `present_files`、ChatGPT 的文件下载链接等），把生成的 `拔尖创新人才档案交付包.zip` 或 `拔尖创新人才档案_汇总.xlsx` 交付给用户。
- 在回复中简明汇报：本次完成几人、输出文件位置、总体与关键分组的填写情况（引用 `audit_report.json` 的分组填写率，不笼统吹“100% 填满”）、明确留空的重点字段类别及原因（例如老学者未公开注册 ORCID、提名记录 50 年保密期、精确经费项目数无公开总数等）。

**数据库联动（仅本机维护模式额外执行）**：
- 若第 1 步确认是本机数据库管理端且 `scripts/upsert_base.py` 存在：
  - 新建人物：把完整记录整理为 `[{"id": ..., "prize": "诺贝尔奖/图灵奖/...", "url": 官方页, "home": 主页, "notes": 核查说明, "v": v(96列)}]` 存为 `records.json`，运行 `python3 "<SKILL_DIR>/scripts/upsert_base.py" --records records.json`（自动定位底表、写前时间戳备份、原子写入、同批重复 id 前置拒绝、多文件/热重载任一步骤失败自动回滚所有底表到写入前状态、非目标人物零差异校验，无“已修订”标签）。若返回 `cleared_non_empty_columns` 非空，说明本次操作把原有非空字段清成了空字符串，必须向用户说明并核对是否有意清空。不要手工把新值塞进 `本地修订.json`。
  - 补全已有库内人物：用增量格式 `[{"id": ..., "updates": {"14": "...", ...}}]`，先只填原底表或页面确实空缺/旧值错误的列；若旧本地修订盖住了新底表值导致返回 `still_masked_by_local_edits` 非空，先核对旧修订内容，确认需用新核验值替换时再加 `--clear-masked-ed`。
  - 头像存本机 `网站/portraits/{id}.jpg`（不传 `--out` 并传 `--id` 即可自动写入）。
  - 公网同步：仅当用户明确要求“同步公网/更新公网”且本机存在私有部署脚本与密码环境变量时，才使用本机私有部署流程；公开分享版没有也不提供该能力。

## 安装与分享规则（当用户把本 Skill 包发给你让你安装，或问怎么装时）

本 Skill 遵循开放的 Agent Skills 标准（目录名 `award-talent-ingest`，内含 `SKILL.md`、`agents/openai.yaml`、`scripts/`、`references/`）。若你收到一个 zip 包并被要求“安装这个 skill”：

1. 解压 zip（先检查压缩包内没有 `..` 越界路径，安全解压到临时目录），确认里面有一个含 `SKILL.md` 的 `award-talent-ingest` 文件夹。
2. 运行包内自带安装脚本（自动排除缓存、旧版本先备份再覆盖）：
   - 安装到 Codex 个人技能目录（OpenAI 当前官方路径 `~/.agents/skills/`）：
     `python3 <解压目录>/award-talent-ingest/scripts/install_skill.py --target codex`
   - 安装到豆包个人技能目录（自动查找 `.user_skills`，找不到时用 `--dest` 指定豆包 workspace 的 `.user_skills` 路径）：
     `python3 .../install_skill.py --target doubao`（或 `--dest "/path/to/.user_skills"`）
   - 安装到 Claude 或当前项目仓库：分别用 `--target claude`（`~/.claude/skills/`）或 `--target repo`（`./.agents/skills/`），自定义目录用 `--target custom --dest "/路径"`。
   - 安装完成后告知用户**新开一个对话/重启客户端**以加载新技能，并说明可以用 `$award-talent-ingest`（Codex）或直接说“用 award-talent-ingest 采集某某某的全部资料”触发。
3. 如果用户是在**不支持本地目录安装的网页界面**里提问（例如用户想装到 ChatGPT 网页版账号），告诉用户图形界面操作步骤（这一步由人在网页上点，Agent 不要假装自己能点开 ChatGPT 设置页）：
   - **ChatGPT**：在侧边栏打开 **Plugins（插件目录）→ Skills（技能标签页）→ Add / Create → Upload from your computer**，选择下载得到的 `award-talent-ingest.zip`（保持 zip 不解压上传），等待 ChatGPT 安全扫描完成（账号/套餐需支持 Skills 功能，部分套餐可在桌面客户端的 Skills 中上传或在 Projects 中把 `SKILL.md` 放入项目指令、`references` 文件作为项目知识库使用）。ChatGPT 上传的 Skill 在云端沙箱运行时会自动走「独立交付模式 + 禁联网缓存工作流」。
   - **豆包桌面/客户端 Agent**：直接对豆包助手说“帮我把这个压缩包安装成你的技能”，它会自动走上面第 1–2 步；或手动解压把 `award-talent-ingest` 文件夹放到豆包 workspace 的 `.user_skills/` 目录下。
   - **Codex / 其他支持 SKILL.md 的助手**：直接把 zip 拖进对话说“解压并用里面的 install_skill.py 把 award-talent-ingest 安装成你的个人技能（装到 ~/.agents/skills）”。
