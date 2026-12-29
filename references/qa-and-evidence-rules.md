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
  "url": "https://amturing.acm.org/award_winners/brasard_...",
  "home": "https://...个人主页或机构页",
  "img": "https://...官方头像URL",
  "notes": "采集说明：父母单位查到的依据；哪些渠道查过仍无可靠公开信息故留空；ORCID若未填写的核查结论；样本指标口径说明。",
  "v": ["共96个字符串元素的列表"],
  "field_evidence": {
    "14": {"url": "https://...原文URL", "quote": "原文中逐字复制的一句话"},
    "31": {"url": "https://...CV或母校页面", "quote": "B.Sc., University of ..., 1979"},
    "71": {"url": "https://pub.orcid.org/v3.0/0000-.../personal-details", "quote": "...", "kind": "api"}
  }
}
```

- `v` 严格 96 个字符串，不能用数字类型 `2024` 或 `null` 代替 `'2024'` 或 `''`。
- `id == v[0]`，格式 `'{v[18]}-{v[20]}-{v[1]}'`（如 `'2026-化学-亨利·卡甘'`）。
- `notes` 写详实的中文核查笔记（多个要点用 `；` 分隔），是留给用户看的“我为什么填/为什么留空”说明区。

## 2. `field_evidence` 与 `sources.json` 写法

### `field_evidence`（字典，键为列索引的字符串 `'0'`–`'95'`）
- 每一个非空的检索类字段（非脚本自动列）都尽量写一条：
  - `url`：你看到那句话的真实网页 URL（不是搜索结果页 URL，也不是把数据库内网 IP 写进去）。
  - `quote`：**从该网页正文中逐字复制**的一段原文（长度建议 12–220 字；英文可以就是一句英文原句，无需先翻译成中文再放进 quote）。程序比对时忽略大小写与空白差异，但不允许你改词或把两句相隔很远的话拼成一句。
  - 若一个字段由两个来源合并支撑，可写成列表 `[{url, quote}, {url, quote}]`（脚本支持字典或列表）。
- API 自动列（`51, 53, 56, 65, 71, 72, 73, 77, 78, 79, 80`）：直接采用 `verify_metrics.py` 输出结果中的 `evidence` 字典合并进 `field_evidence`（里面已自动写好 `url`、`quote` 和 `'kind': 'api'`，`audit_fields.py` 遇到 `kind=='api'` 不会拿去和网页正文比对，避免误报）。
- 公式派生列 `50`（学术年龄）：给一条以 `47`（首个任职年）或 `43`（博士毕业年）来源页面为依据的证据，quote 可写原文履历句，备注公式。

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
  --out work/audit_report.json
```

门禁标准：
- **必须做到 0 个 error**（退出码 0）：包括无占位词、ORCID 校验位合法、经纬度方向格式正确、本科/硕士/博士学位年份不倒挂、所有带 quote 的证据都能在对应 URL 的缓存正文 `text` 中找到（不报 `quote_not_in_source` 或 `quote_too_short`）。
- 若有 `missing_evidence` 警告：回头为未绑定来源的非空字段补上 `field_evidence`（实在补不上证据的来源就删掉该字段值让它留空，不要留无来源的数字或履历）。在交付给用户时说明 warnings 情况。
- 审计 `ok: true` 后，才运行 `build_deliverables.py` 生成最终 Excel / Markdown / zip 交付包（建议同样带上 `--sources work/sources.json`；生成脚本自带门禁，若有 error 会只写 `audit_report.json` 并以退出码 2 拒绝输出正式 Excel，只有排查问题需要导出诊断稿时才显式加 `--allow-errors`）。若用户要求更严格，可加 `--strict-evidence`（此模式下除 `{0,1,2,17,18,20}` 官方名单锚定列与 API 自动列外，其他所有非空字段都必须有 `field_evidence`）。

## 7. 禁联网沙箱（如部分 ChatGPT 环境）的兜底工作流

有些云端沙箱（如 ChatGPT 代码解释器）禁止 Python 直接发起 HTTPS 连接，但允许模型使用内置网页浏览/搜索工具（如 `web.run` / 网页读取）。本 Skill 对此专门兼容：

1. **指标 API 离线两轮跑**：
   - 第一轮直接运行 `verify_metrics.py ... --offline`（加 `--offline` 可瞬间跳过无效直连等待），脚本会从缓存 `api_cache/` 读已有响应，把没缓存的 OpenAlex / ORCID / Open-Meteo URL 写进 `missing_urls.txt`。
   - Agent 用**自己的网页工具**逐个访问 `missing_urls.txt` 里的 URL（OpenAlex 和 ORCID 链接在浏览器里打开返回的就是纯 JSON 文本），把返回的 JSON 内容保存为文件。
   - 用 Python 标准库为每个 URL 计算缓存文件名：
     ```python
     import hashlib, json
     from pathlib import Path
     def save_api_cache(cache_dir, url, json_text):
         fn = Path(cache_dir) / (hashlib.sha256(url.encode('utf-8')).hexdigest()[:32] + '.json')
         obj = json.loads(json_text)  # 确保存进去的是合法 JSON 对象
         fn.parent.mkdir(parents=True, exist_ok=True)
         fn.write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')
     ```
     **注意 URL 必须和 `missing_urls.txt` 中的字符串一字不差**（参数顺序、URL 编码都要一致，因为文件名按该 URL 字符串哈希计算）。保存后再跑一次 `verify_metrics.py`（仍可带 `--offline`）即可从缓存完成计算并产出全部 `evidence`。
2. **网页证据来源**：`sources.json` 里 `text` 直接放 Agent 网页工具抓回来的页面正文，`field_evidence` 的 `url` 用该网页地址，后续 `audit_fields.py` 本地比对不依赖网络，照常能抓出假引句。
3. **照片获取**：若沙箱 Python 下不了图片，用浏览工具下载图片或先保存到本地文件再调用 `fetch_photo.py --file ... --out ...`。
4. **数据库脚本不在沙箱里调用**：在没有 `upsert_base.py` 或没有本地 `127.0.0.1:18769` 服务的环境（比如 ChatGPT 云端），只输出通用交付包（Excel + Markdown + JSON），把 zip 下载链接发给用户即可。
