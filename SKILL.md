---
name: award-talent-ingest
description: 系统采集获奖人才（诺贝尔奖、菲尔兹奖、图灵奖及其他科学奖项）全字段档案资料并生成带逐字段来源证据的Excel、Markdown和JSON。支持两种输入：(1) 输入一个或多个人名（如“查某人全部资料/深度补全某得主档案”）；(2) 输入奖项和年份或届次（如“2024诺贝尔物理学奖得主”“近十年图灵奖名单及档案”），先核官方完整名单再逐个采集。覆盖网站全部14个分组96个字段：基本信息、家庭背景与父母具体单位、国内外与地方多语种新闻、本硕博学习经历与博士导师论文、职业履历、代表作DOI与被引核验、ORCID防同名核验、机构与平台、工作地与方向经纬度、学术影响力与合作网络、科研项目与社会影响。带字段质检和原文引句真实性核验，支持头像下载、跨平台安装分享；在本机数据库环境下支持安全写底表热重载入库。Use when asked to collect, build, enrich or verify full biographical, educational, family, career and research profiles of prize laureates into verifiable spreadsheet profiles.
---

# 拔尖创新人才全字段采集与档案生成

本 Skill 让任何安装了它的 AI 智能体（豆包 Agent、Codex、支持 Agent Skills 的沙箱等）把“采集一个人/一批得主的全部资料”做成一套固定、可核验、可交付的系统工程，而不是只凭记忆填表。

## 先读原则（不可妥协）

1. **认人先于填数**：每条事实至少核对一个身份锚点（英文原名、出生年/地、母校或导师、官方个人页 URL）。同名陌生人坚决不合并。
2. **查不到留空 `''`**：字段 `v[i]` 严禁写“没有查到/未查到/未找到/暂无/待补”等占位词；把查过哪些渠道、为什么留空写进记录顶层 `notes`。绝不推断或编造学历、年份、单位、经费、ORCID 或指标。
3. **证据可追溯**：每个非空检索字段在 `profile.json` 的 `field_evidence` 中绑定 `{url, quote}`，`quote` 是所存网页正文里的**逐字原句**。交付前跑 `audit_fields.py`，必须 0 error（特别是 `quote_not_in_source` 为 0）。
4. **硬指标交给脚本算**：ORCID、论文数、被引、代表作、合作网络指标、经纬度一律通过 `scripts/verify_metrics.py` 核验接口，不手编。

## 两种运行模式（自动判断，不强迫依赖本地网站）

- **独立交付模式（默认，适配他人电脑 / Codex / ChatGPT 技能环境）**：不依赖任何本地网站。最终产出：
  - `拔尖创新人才档案_汇总.xlsx`（与网站一致的分组表头与可见 95 列，默认隐藏代表作DOI列 56；含「人物档案」「字段来源与证据」「采集质检与说明」三个工作表）；
  - 每人一份按 14 组排版的 Markdown 深度档案（带证据链接）与标准 `json` 文件；可选打包 zip 供下载。
- **数据库联动模式（仅在作者本机或确实有本地数据库时启用）**：当以下两个条件**同时满足**时，在通用交付物之外再执行入库与同步：
  1. 当前 Skill 目录下存在 `scripts/upsert_base.py`（作者私有维护版才有此脚本，公开分享版不含）；
  2. 自动检测到本机项目目录（含 `人才采集助手/网站`）或本地 `http://127.0.0.1:18769` 服务可访问。
  - 他人电脑或 ChatGPT 云端沙箱即使出现同名文件也**不要**尝试连 SSH、改数据库或访问本机 IP，直接走独立交付模式输出 Excel/Markdown/zip。

把下面路径记清（首次使用前替换为本机真实路径）：
- `SKILL_DIR` = 当前这份 `SKILL.md` 所在的目录（内含 `scripts/` 与 `references/`）。
- 所有脚本都自带纯标准库依赖（`verify_metrics.py` 内部调用同目录 `metrics_core.py`）。只有 `build_deliverables.py` 生成 `.xlsx` 需要 `openpyxl`（若沙箱没装，可先尝试安装；装不上时脚本自动降级输出 UTF-8 CSV，不会报错中断）。
- 若环境配置了 `OPENALEX_API_KEY` 环境变量（或运行 `verify_metrics.py` 传 `--api-key`），OpenAlex 调用会带 Key。**实测 OpenAlex 按信用预算限流：不配 Key 时同一 IP 共享每天约 1000 积分的匿名小预算（搜索一次约 10 积分），共享网络/云端 IP 经常耗尽报 429；带个人免费注册的 Key 每天有约 10000 积分**。没配 Key 时脚本也能跑（单篇 DOI 消耗较小，或走网页工具抓取入缓存兜底），但**批量多人采集强烈建议先让用户配一个自己在 openalex.org 免费注册的 API Key**；若结果里 `missing_urls_count > 0`，按输出的 `how_to_fill_missing` 提示补 Key 重跑或用网页工具把缺失 JSON 补进缓存后重跑。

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
- 生成 `v`（96 个空字符串）与 `id = f"{year}-{disc}-{cn}"`。底版可先填 `v[0]=id, v[1]=cn, v[2]=en, v[17]=奖项名, v[18]=year, v[20]=disc`。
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

- 联网正常时脚本会自动从 `sources.json` 正文扫描 ORCID 并用 ORCID 官方接口核名，再用 OpenAlex 匹配并逐篇 DOI 验证代表作归属，产出 ORCID、代表作 51/53/56、被引与论文数 72/73、城市方向经纬度 65 以及合作网络样本指标 77–80（`--no-network` 可关掉网络指标省请求）。
- 若 OpenAlex 同名太多没匹配上（`found` 缺 `51/72/73`）：回到官方 CV 或个人主页找本人确切的 OpenAlex ID（`A` 开头数字）或 ORCID 填入 `input.json` 的 `oa_id` 再跑一次（脚本仍会再核姓名）。
- 若运行环境 Python 禁联网：查看 `metrics_result.json` 的 `missing_urls_file`（`missing_urls.txt`）和 `cache_dir`。用你自己的网页工具逐个访问这些 URL，把返回的 JSON 按 `sha256(url前32位).json` 存进 `cache_dir`（精确算法见 `qa-and-evidence-rules.md` 第 7 节，URL 字符串必须与清单完全一致），然后重新运行上面的命令（可加 `--offline` 加速）。完成后你同样会得到完整的 `merged_v` 和 `evidence`。

### 第 4 步：组装 profile.json 与逐字段证据
- 以 `metrics_result.json` 的 `merged_v` 为基底，把第 2 步从正文中核实的检索字段（严格按 `fields.json` 对应列索引）填入对应位置，并给每个填入的非空检索字段写 `field_evidence[str(列索引)] = {"url": 来源URL, "quote": 该URL正文里的逐字原句}`（若后来人工核对或替换了代表作 `51`，把 `53`、`56` 同步更新并把 `field_evidence['51']` 更新为该论文的 DOI 链接证据）。
- 把 `metrics_result.json` 里的 `evidence`（API 来源证据）合并进 `field_evidence`。
- 写好顶层 `id, prize, url（官方个人页）, home（个人主页）, img（头像URL）, notes（核查笔记与留空原因说明）`，保存到 `<person_dir>/profile.json`。

### 第 5 步：下载与校验头像
```bash
python3 "<SKILL_DIR>/scripts/fetch_photo.py" --url "<官方头像URL>" --out "<person_dir>/photo.jpg"
# 若沙箱里 Python 下载不了图片、但你已把图片保存到本地，则用：
python3 "<SKILL_DIR>/scripts/fetch_photo.py" --file "<本地图片路径>" --out "<person_dir>/photo.jpg"
```
确认输出 `ok: true`（若环境无 Pillow，会保存原始图片字节并在输出 `note` 如实说明，不要谎称已转 JPEG）。实在没有官方肖像就不伪造图片，在 `notes` 说明“官网无公开高清肖像，使用姓名占位”。

### 第 6 步：全字段质量审计（强制门禁）
在准备生成交付物前，对所有人统一运行：

```bash
python3 "<SKILL_DIR>/scripts/audit_fields.py" \
  --profile "award_talent_work/persons" \
  --sources "award_talent_work/sources.json" \
  --out "award_talent_work/audit_report.json"
```

- 若退出码非 0（存在 error）：打开 `audit_report.json` 逐条处理：
  - `placeholder` → 改为 `''` 并写进 `notes`；
  - `orcid_checksum` / `geo_format` → 重核或留空；
  - `quote_not_in_source` / `quote_too_short` → 回到该 URL 的真实 `text` 里复制原句替换 `quote`（若正文没有这句话支撑，宁可把该字段值清空并在 `notes` 说明证据不足）；
  - 年份倒挂类 `year_order` → 回查 CV 修正年份。
- 对 `missing_evidence` 警告尽量补齐 `field_evidence`；确实找不到出处的字段值删掉留空。修正后重跑审计直到 `ok: true`。

### 第 7 步：生成交付包（以及本机联动入库）

**通用交付（所有环境都做）**：
```bash
python3 "<SKILL_DIR>/scripts/build_deliverables.py" \
  --profiles "award_talent_work/persons" \
  --sources "award_talent_work/sources.json" \
  --out-dir "拔尖创新人才档案输出" \
  --zip "拔尖创新人才档案交付包.zip"
```
- 如果环境支持把本地文件交付给用户下载（如豆包的 `present_files`、ChatGPT 的文件下载链接等），把生成的 `拔尖创新人才档案交付包.zip` 或 `拔尖创新人才档案_汇总.xlsx` 交付给用户。
- 在回复中简明汇报：本次完成几人、输出文件位置、总体与关键分组的填写情况（引用 `audit_report.json` 的分组填写率，不笼统吹“100% 填满”）、明确留空的重点字段类别及原因（例如老学者未公开注册 ORCID、提名记录 50 年保密期、精确经费项目数无公开总数等）。

**数据库联动（仅本机维护模式额外执行）**：
- 若第 1 步确认是本机数据库管理端且 `scripts/upsert_base.py` 存在：
  - 新建人物：把完整记录整理为 `[{"id": ..., "prize": "诺贝尔奖/图灵奖/...", "url": 官方页, "home": 主页, "notes": 核查说明, "v": v(96列)}]` 存为 `records.json`，运行 `python3 "<SKILL_DIR>/scripts/upsert_base.py" --records records.json`（自动定位底表、备份、写 JSON、调 `ext_reload` 热重载，无“已修订”标签，非目标人物零差异）。不要手工把新值塞进 `本地修订.json`。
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
