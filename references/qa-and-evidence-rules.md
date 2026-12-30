# 证据绑定、质量门禁与名单核验规则

本文件保证输出“严谨、有依据、不胡编”，也是安装到其他平台（豆包、Codex、ChatGPT 技能沙箱）后仍能稳定产出高质量结果的保障。

## 目录

1. 单人标准档案 `profile.json` 结构
2. `field_evidence` 与 `sources.json` 写法
3. 引句（quote）真实性规则
4. 按“奖项 + 年份”输入时的完整得主名单核验
5. 冲突裁决与查重规则
6. 运行质量门禁（审计脚本的通过标准）
7. 禁联网沙箱（如部分 ChatGPT 环境）的证据与 API 兜底工作流

---

## 1. 单人标准档案 `profile.json` 结构

每个对象在工作目录中建立一个独立文件夹（如 `work/<编号>/profile.json`），结构如下：

```json
{
  "id": "2025-计算机科学-吉勒·布拉萨尔",
  "prize": "图灵奖",
  "url": "https://awards.acm.org/award-recipients/brassard_UJ34503",
  "person_id": "ORCID:0000-0002-4380-117X",
  "home": "https://...个人主页或机构页",
  "img": "https://...官方头像URL",
  "notes": "采集说明：父母单位查到的依据；哪些渠道查过仍无可靠公开信息故留空；ORCID若未填写的核查结论；样本指标口径说明。",
  "v": ["共96个字符串元素的列表"],
  "field_evidence": {
    "14": {"url": "https://...原文URL", "quote": "原文中逐字复制的一句话"},
    "31": {"url": "https://...CV或母校页面", "quote": "B.Sc., University of ..., 1979"},
    "71": {"url": "https://pub.orcid.org/v3.0/0000-.../personal-details", "quote": "...", "kind": "api", "orcid": "0000-..."}
  }
}
```

- `v` 严格 96 个字符串，不能用数字类型 `2024` 或 `null` 代替 `'2024'` 或 `''`。
- `id == v[0]`，格式 `'{v[18]}-{v[20]}-{v[1]}'`（如 `'2026-化学-亨利·卡甘'`）。
- `notes` 写详实的中文核查笔记（多个要点用 `；` 分隔），是留给用户看的“我为什么填/为什么留空”说明区。
- `person_id`（顶层可选但建议保留）：跨奖项稳定人物标识（同一人的多次获奖事件共享同一个 `person_id`）。推荐直接用 `verify_metrics.py` 结果中的 `person_id`（`ORCID:...` 优先，否则 `NAME:...:B<出生年>` 兜底），也可显式指定同一字符串绑定同人记录；**不要写进 `v` 数组**。

## 2. `field_evidence` 与 `sources.json` 写法

### `field_evidence`（字典，键为列索引的字符串 `'0'`–`'95'`）
- **正式交付默认严格模式（不可妥协）**：每个非空的检索事实字段都必须写一条（缺一条就会报 error 拦截正式导出，而不是只给警告）：
  - `url`：你看到那句话的真实网页 URL（不是搜索结果页 URL，也不是把数据库内网 IP 写进去）。该 URL 的正文**必须**同时保存到 `sources.json` 并传给 `--sources`，否则严格模式下报 `source_not_cached` / `sources_not_provided`。
  - `quote`：**从该网页正文中逐字复制**的一段原文（长度建议 12–220 字；英文可以就是一句英文原句，无需先翻译成中文再放进 quote）。程序比对时忽略大小写与空白差异，但不允许你改词或把两句相隔很远的话拼成一句。
  - 若一个字段由两个来源合并支撑，可写成列表 `[{url, quote}, {url, quote}]`（脚本支持字典或列表）。
  - **基础锚定列 `{0, 1, 2, 17, 18, 20}`**：统一由顶层 `profile.url`（官方得主名单/个人页）核验——**必须把该官方页真实正文存进 `--sources` 的 `sources.json`**，脚本会自动核对英文姓氏+完整首名（缩写不自动过）、`v[18]` 年份、奖项族与 `v[20]` 学科线索；同时硬校验 `v[0] == "{v[18]}-{v[20]}-{v[1]}"`。若个别锚定项在总名单页未体现，可在对应 `field_evidence[str(c)]` 单独绑定含该值的网页 URL+quote（quote 逐字在 `sources.json` 命中）。缺官方 URL 报 `anchor_official_url_missing`、官方页未缓存报 `anchor_official_source_not_cached`、内容不符报 `anchor_official_mismatch`。
- **API 硬指标列白名单**（仅 `{51, 53, 56, 65, 71, 72, 73, 77, 78, 79, 80}` 允许 `kind="api"`）：必须采用 `verify_metrics.py` 输出结果中的 `evidence` 字典合并进 `field_evidence`，并保留 `verify_metrics.py` 生成的 **`api_cache/` 目录**传给审计/导出的 `--api-cache`（或放在 `sources.json` 同级自动探测）。审计会按每条证据 URL 计算 `sha256(sanitize_url(url))[:32].json` 找到缓存 JSON 并核对**具体数值/身份**：`72/73` 对 `works_count`/`cited_by_count`、`71` 对 `personal-details` 的 family+given 完整姓名、`65` 对 `results` 坐标格式化结果、`51/53/56` 逐 DOI 对单篇 OpenAlex `authorships`（必须含本人 `author_id`）与 `title`/`publication_year`、`77–80` 从 `works?...&cursor=%2A` 第一页起沿 `meta.next_cursor` 读完全部缓存页后用 `compute_network_stats_from_works` 重算比对。
- **非 API 字段严禁 `kind="api"`**：其余任何字段的证据里只要出现 `kind="api"`，报 `api_evidence_on_non_api_field` 且仍要求网页 URL + 正文逐字 quote 与语义核对。
- **数值/身份错配永不降级**：`api_value_mismatch`（填值与缓存 JSON 复算不符）、`api_identity_mismatch`（ORCID/论文署名与本人不符）、`inconsistent_author_id`（不同证据混了不同 OpenAlex 作者节点）**始终为 error**，即使加 `--no-strict-evidence` 或 `--allow-uncached-sources` 也不会放行；只有“缺来源缓存/缺 API 缓存响应”（`api_response_not_cached` 等）可在非正式预览模式下临时降级。
- **口径元数据**：`77` 只在全生涯分页拉齐时填入；`78/79` 为全生涯非 paratext 国际合作/跨机构比例（国家/机构信息缺失的作品剔除出分母并单列于 `metrics_detail.career_78_79_detail.country_missing_works / inst_missing_works`，分母为0或游标未拉全留空）；`80` 为口径A窗口（默认最近10个完整自然年如2016–2025，见 `metrics_detail.col80_window_list`）前100合作者子网密度 `E/[N(N-1)/2]`（N<2或窗口未拉全留空），生成与审计共用同一 `compute_network_stats_from_works` 纯函数；字段分层与入学/奖项/装置门禁另见 `field-gates-and-indicators.md`；获奖前五年指标存于 `metrics_detail.pre_award_5y` 与 `notes`。
- 公式派生列 `50`（学术年龄）：由 `43`（博士毕业年）或 `47`（首个任职年）公式派生，要求 43 或 47 至少一个有值，同时建议给对应来源引句。

### `sources.json`（数组，传给脚本做原文包含核验）
每读完一篇正文网页，就追加一条（不要只留搜索摘要，必须保留实际读到的正文）：

```json
[
  {
    "url": "https://www.nobelprize.org/prizes/chemistry/2026/kagan/biographical/",
    "label": "诺奖官方自传",
    "status": 200,
    "text": "页面完整正文纯文本（几万字也可以）"
  }
]
```

保存位置建议：`work/sources.json`（多人共用，URL 不重复；多人时用一个大 `sources.json` 传给 `--sources` 即可，审计按各自字段的 `url` 去匹配对应条目）。如果一篇长传记你只读了片段，就把实际读到的片段原样存进 `text`（`quote` 只需是 `text` 的子串）。

## 3. 引句（quote）真实性规则

- 这是防“AI 编造证据”的硬约束：**禁止**为了显得规范而把自己写的概括句塞进 `quote`。`quote` 必须逐字来自 `text`。
- 若 `text` 是中文译文而页面原句是英文：以读到的正文语言为准；如果是你自己把英文网页翻译后存的 `text`，`quote` 就复制你存进 `text` 的那句中文原句（保证和 `sources.json` 里存的一致）。
- `audit_fields.py` 在提供 `--sources sources.json` 时会做去空白包含检查，报出 `quote_not_in_source`（退出码非 0）时，**必须回查原网页或修正 quote 为正文原句**，不能直接删掉 `field_evidence` 蒙混过关。

## 4. 按“奖项 + 年份”输入时的完整得主名单核验

当用户说“采集 2023 年图灵奖得主”“把 2024 年诺贝尔物理学奖得主做成档案”“近十年某奖所有人”时：

1. **明确时间窗口与学科口径**：例如“近十年”向用户交代清楚窗口（如 2016–2025 十届或 2017–2026），本批任务内部口径一致即可。
2. **先找官方获奖名单页**：
   - 诺奖：`https://www.nobelprize.org/prizes/<category>/<year>/summary/`（category 为 `physics`/`chemistry`/`medicine`/`economic-sciences`）。官网列出该年每位 laureate、份额（1/4、1/2 等）与中文标准译名来源（官网新闻稿或权威通讯社译名；若官网仅英文，先搜中文权威译名再确认中文名与本人对应）。
   - 图灵奖：`https://amturing.acm.org/by_year.cfm` 或对应年份官方新闻稿（ACM 官网 laureates 名单页）。
   - 菲尔兹奖：IMU 官网 `mathunion.org` 对应年份 Fields Medal laureates 名单与 ICM 新闻稿。
   - 其他奖项：该奖主办方官网对应年份 winners/laureates 页。
3. **至少两个独立来源核对人数**：官方名单 + 官方新闻稿/维基该届条目交叉核对得主人数、并列获奖人拼写。特别注意：
   - 图灵奖并非每年一人（如 2018 年 3 人、2024 年 2 人、2025 年 2 人）；菲尔兹奖一届通常 2–4 人；诺奖一个奖可能 1–3 人分享（每届同一学科最多 3 人）。
   - 中文译名一致性：同一人在中文媒体报道中的常见译名（如 `'杰弗里·辛顿'`、`'约书亚·本吉奥'`）与官方英文名一一对应，避免同一人在本批次出现两种中文名。
4. 把确认后的名单先形成 `roster.json`（每项含 `cn, en, year, discipline, prize, official_url, facts_url, photo_url_hint`）保存到工作目录，并向用户简要确认或（若用户已授权直接全做）直接按名单逐个执行全流程，**不遗漏并列得主**。若单人检索中途同名出现歧义，回到 `roster` 的官方链接认人。

## 5. 冲突裁决与查重规则

来源优先级（高 → 低）：
1. 奖项官方页 / 本人正式 CV / 学位证书或机构官方人事履历；
2. 官方自传（诺奖 biographical 常由本人撰写）、母校官方校友页、ORCID 公开 educations/employments；
3. 权威主流媒体（Nature/Science 新闻、NYT、BBC、新华社、人民日报等）与地方政府官网人物报道；
4. 维基百科正文（**维基只作线索索引，应尽量追到其脚注里的一手来源再引用**；个别字段如精确生卒日多来源一致且可靠时可引用维基，同时附正文缓存）；
5. 自媒体/百科镜像/无出处转载：仅作线索，不单独作为家庭单位、学历、年份的证据。

冲突处理：
- 年份冲突：以本人 CV 与官方传记为主；若本人 CV 与诺奖官网不一致，优先采用 CV 并把差异写进 `notes`（如“CV 记博士毕业 1974，维基记 1975，采用 CV”）。
- 两个权威来源各执一词且无法判断：留空并在 `notes` 写明两种说法及各自 URL，绝不取平均或猜一个。
- 查重：在通用模式下检查输出目录已有 `profile.json` 是否已有同 `id`；在作者本机数据库模式下调 `http://127.0.0.1:18769/data` 按中文名/`v[2]` 英文名查是否已在库中（存在则走补全模式，保留原编号与锁定列）。

## 6. 运行质量门禁（审计脚本通过标准）

交付前必须运行：

```bash
python3 <SKILL_DIR>/scripts/audit_fields.py \
  --profile work/profiles_dir \
  --sources work/sources.json \
  --api-cache work/api_cache \
  --out work/audit_report.json
```

门禁标准（`audit_fields.py` 与 `build_deliverables.py` **默认严格一致**，内部审计不会偷偷关掉严格开关）：
- **必须做到 0 个 error**（退出码 0），error 规则包括：
  1. 基础格式类：`placeholder`、`orcid_checksum`（MOD 11-2）、`geo_format`/`geo_range`、硬指标整数/四位小数格式（`api_int_format`/`api_ratio_format`）、`year_order`；
  2. 证据链与 API 缓存核验类：`missing_evidence`（非空事实字段无 `{url, quote}`）、`missing_api_evidence`、`api_evidence_on_non_api_field`（非白名单列滥用 `kind="api"`）、`api_response_not_cached`（API 响应未在 `api_cache` 缓存或游标链不全）、`api_value_mismatch`（数值与缓存复算不符）、`api_identity_mismatch`（ORCID 全名/代表作作者节点与档案不符）、`inconsistent_author_id`（跨证据混入不同 OpenAlex 节点）、`anchor_official_url_missing` / `anchor_official_source_not_cached` / `anchor_official_mismatch`（锚定列未通过官方页核对）、`anchor_id_format_mismatch`（编号与年份-学科-姓名不符）、`sources_not_provided`（未传 `--sources`）、`source_not_cached`（来源 URL 不在正文缓存）、`quote_not_in_source`（引句不在正文原句中）、`quote_too_short`；
  3. **字段-证据语义对应核对**（确定性规则护栏，针对已通过原文逐字匹配的引句）：
     - `semantic_evidence_mismatch`：学历/学位类字段（12/13 及列名含“学历/学位”）的引句不含任何学历、学位或毕业线索（如“母亲是小学教师”可支持母亲职业，**不能**支持母亲最高学历）；
     - `kinship_evidence_mismatch`：列名以“父亲/母亲/配偶”开头时，引句未出现对应亲属称谓词（防止拿本人或导师履历冒充父母经历）；
     - `year_value_not_in_quote`：纯年份字段（列名以“年份”结尾）填写的 4 位年份未出现在已核验原文引句中（防止张冠李戴引用别的事件年份）。
   5. **同人多次获奖提示（非错误）**：`audit_report.json` 顶层 `person_index` 汇总 `total_event_records`、`unique_person_count_by_person_id` 与 `multi_award_persons` 清单，供跨奖项人数去重；同人不同年份的多条记录**不会**被判为 `duplicate_id`。
    - 说明：语义核对是“防止明显错配”的规则护栏，对职业等开放词汇的语义最终仍由模型结合 `notes` 人工复核，脚本对罕见职业词仅给 `check_occupation_semantics` 警告提醒，不误杀。
  4. 跨档案重复：`duplicate_id`（同一批次两个档案使用同一编号）。**注意区分**：编号规则 `年份-学科-中文姓名` 是“获奖事件编号”，同一人两次获奖在库内按不同年份各建一条独立编号并互注（如 `2018-计算机科学-杰弗里·辛顿` 与 `2024-物理学-杰弗里·辛顿`），这是合法设计；拦截的是同一批中两条记录误用同一个编号导致文件覆盖或重复入库。加载档案时脚本**不会**按 id 静默去重吞记录，导出时文件名也做防碰撞处理，绝不后写覆盖前写。
- 查不到或补不上可靠证据的非空字段：最稳妥的处理是**把字段值清空留 `''`** 并在 `notes` 写明已查渠道与留空原因。`build_deliverables.py` 在审计被拦截时会自动写出 `candidates_pending.json`（保留待核候选字段值与原因，供核对）；只有显式传 `--allow-errors` 才会导出草稿，且文件名强制为 `拔尖创新人才档案_候选诊断稿_未过审.xlsx` 并带醒目标记。

## 7. 禁联网沙箱（如部分 ChatGPT 环境）的兜底工作流

有些云端沙箱（如 ChatGPT 代码解释器）禁止 Python 直接发起 HTTPS 连接，但允许模型使用内置网页浏览/搜索工具（如 `web.run` / 网页读取）。本 Skill 对此专门兼容：

1. **指标 API 离线两轮跑**：
   - 第一轮直接运行 `verify_metrics.py ... --offline`（加 `--offline` 可瞬间跳过无效直连等待），脚本会从缓存 `api_cache/` 读已有响应，把没缓存的 OpenAlex / ORCID / Open-Meteo URL 写进 `missing_urls.txt`（**写入前已自动剥离 `api_key`，文件中绝无密钥**）。
   - Agent 用**自己的网页工具**逐个访问 `missing_urls.txt` 里的 URL（OpenAlex 和 ORCID 链接在浏览器里打开返回的就是纯 JSON 文本；**不要自行往 URL 后面拼接 `api_key`**），把返回的 JSON 内容保存为文件。
   - 用 Python 标准库为每个 URL 计算缓存文件名（`url` 直接取 `missing_urls.txt` 里那一行原文）：
     ```python
     import hashlib, json
     from pathlib import Path
     def save_api_cache(cache_dir, url, json_text):
         clean_url = url.strip()  # missing_urls.txt 每行已是去 api_key 的规范 URL
         fn = Path(cache_dir) / (hashlib.sha256(clean_url.encode('utf-8')).hexdigest()[:32] + '.json')
         obj = json.loads(json_text)  # 确保存进去的是合法 JSON 对象
         fn.parent.mkdir(parents=True, exist_ok=True)
         fn.write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')
     ```
     **注意 `url` 必须与 `missing_urls.txt` 中的字符串一字不差**（参数顺序、URL 编码都要一致，因为内部缓存文件名就是按去密钥 URL 字符串哈希计算的，等价于 `metrics_core.cache_file_name(url)`）。保存后再跑一次 `verify_metrics.py`（仍可带 `--offline`）即可从缓存完成计算并产出全部 `evidence`。
   - **重要**：严格审计同样需要读取这套 `api_cache`（`77` 还会沿 `next_cursor` 检查后续每一页是否都已缓存）。若第一页尚未缓存导致首轮 `missing_urls.txt` 只列出第一页，按第 1 轮补完第一页后再跑一次 `--offline` 让它列出下一页 URL，直到 `missing_urls` 为空且 `77` 正常产出。官方得主页正文同样要用网页工具抓回存进 `sources.json` 并在 `profile.url` 写上该地址，否则锚定列会报错。
2. **网页证据来源**：`sources.json` 里 `text` 直接放 Agent 网页工具抓回来的页面正文，`field_evidence` 的 `url` 用该网页地址，后续 `audit_fields.py` 本地比对不依赖网络，照常能抓出假引句。
3. **照片获取**：若沙箱 Python 下不了图片，用浏览工具下载图片或先保存到本地文件再调用 `fetch_photo.py --file ... --out ...`。
4. **数据库脚本不在沙箱里调用**：在没有 `upsert_base.py` 或没有本地 `127.0.0.1:18769` 服务的环境（比如 ChatGPT 云端），只输出通用交付包（Excel + Markdown + JSON），把 zip 下载链接发给用户即可。
