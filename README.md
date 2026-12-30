# award-talent-ingest

> **v1.3.0（第二轮外部审阅加固版，当前最新）**：`kind="api"` 仅限 11 个硬指标列且必须对照 `api_cache` 原始 JSON 复算数值/署名/分页链；普通字段严禁 api 标签绕过；姓名核对完整首名（Robert/Richard 拒绝、缩写转人工）；ORCID 多人歧义不取第一个；机构按 Jaccard≥0.6 单机构核对且 DOI 多候选歧义拒绝；锚定列须官方页缓存正文核对；新增跨奖项稳定 `person_id` 与 Excel「人物去重索引」表；78/79 分母剔除机构/国家信息缺失论文并单独记录缺失篇数。使用时审计/导出请传 `--api-cache`，并把官方页正文放入 `sources.json`。

拔尖创新人才（诺贝尔科学奖、菲尔兹奖、图灵奖等）获奖人物全字段档案采集与核验 Skill（v1.1.0 安全与审计加固版）。
支持按**人名**或**奖项名称+届次/年份**发起采集，输出带逐字段来源证据的 Excel（默认 95 列，14 个分组表头）、Markdown 和 JSON。

## 一键安装

### 1. Codex / 支持 GitHub 链接的安装器
在对话中发送（链接末尾不要加 `.git`）：
> 请用 $skill-installer 安装这个 Skill：https://github.com/Ava-www/award-talent-ingest

### 2. ChatGPT / 上传 Skill 包客户端
下载 `award-talent-ingest.zip`：
https://github.com/Ava-www/award-talent-ingest/releases/latest/download/award-talent-ingest.zip

在 ChatGPT 侧边栏进入 **Plugins → Skills → Add / Create → Upload from your computer**，选择刚下载的 zip 上传（保持 zip 格式直接选，不要解压）。

### 3. 本地通用安装脚本
解压 zip 后运行：
```bash
python3 scripts/install_skill.py --target codex
```
支持 `--target agents / codex-legacy / claude / repo / doubao / custom`；自定义目录用 `--target custom --dest <目标目录>`。

## 使用示例
> 使用 award-talent-ingest 采集「2025 年图灵奖」或「某某某」的全字段档案，查不到的字段留空并注明原因，所有结论必须附可核验的来源链接与原文引句，通过严格证据审计后输出正式 Excel。

## v1.1.0 安全与可信度加固说明
1. **OpenAlex API Key 零落盘泄露**：Key 仅在 HTTP 请求瞬间拼入内存请求 URL；缓存文件名/内容、异常信息、`missing_urls.txt` 一律剥离 `api_key`（`missing_urls.txt` 每行 `sha256(url)[:32].json` 即缓存文件名）。
2. **正式导出默认严格证据门禁 + 语义核验**：`audit_fields.py` 与 `build_deliverables.py` 默认要求非锚定非空字段同时具备 URL、可读正文缓存（`--sources`）和逐字匹配的 quote，并对学历/亲属关系/纯年份做语义一致性核对；API 硬指标必须来自 API 证据。正式导出审计不过退出码为 2，只生成 `audit_report.json` 与 `candidates_pending.json`；`--allow-errors` 导出的草稿文件名强制带“候选诊断稿_未过审”标识。
3. **OpenAlex 同名作者防误选**：移除按名字/国家/发文量凑分自动确认。自动匹配只认官方核名 ORCID 匹配，或已知代表作 DOI 单篇署名作者 + 机构经历/ORCID 交叉吻合（支持 `--known-dois`）；其余一律标“作者身份待核”且不填 72/73/51/53/56/77–80。
4. **合作指标口径严格区分**：列 77 只在分页游标拉到底时写全生涯累计合作者（拉不全留空）；78–80 为最近至多 400 篇样本比例/密度并标明样本起止日期、篇数与查询日期；另输出严格获奖前五年 `[ay-5, ay-1]`（不含获奖年）合作窗口指标于顶层 `metrics_detail.pre_award_5y` 与 notes。
5. **编号与防覆盖保护**：编号保留“年份-学科-姓名”事件编号规则（同人两次获奖各建独立编号互注）；同批重复 id 报 `duplicate_id` 拦截且文件加载不再静默去重，`--allow-errors` 下文件名自动防撞绝不覆盖。
6. **Key 配置与离线缓存**：批量采集建议配置个人免费 OpenAlex API Key（环境变量 `OPENALEX_API_KEY` 或 `--api-key`）。不带 Key 遇 429 时脚本把**无 Key 的干净 URL** 写入 `missing_urls.txt`，用网页工具抓取 JSON 按 `sha256(url)[:32].json` 存入 `api_cache` 后重跑即可命中缓存。
