# award-talent-ingest

拔尖创新人才（诺贝尔科学奖、菲尔兹奖、图灵奖等）获奖人物全字段档案采集与核验 Skill。
支持按**人名**或**奖项名称+届次/年份**发起采集，输出带逐字段来源证据的 Excel（默认 95 列，14 个分组表头）、Markdown 和 JSON；内置 ORCID 官方核名与校验位验证、OpenAlex 论文/被引/合作网络与方向经纬度核验、引文真实性审计。

## 一键安装

### 1. Codex / 支持 GitHub 链接的安装器
在对话中发送：
> 请用 $skill-installer 安装这个 Skill：https://github.com/Ava-www/award-talent-ingest

或命令行：
```bash
gh api repos/Ava-www/award-talent-ingest/zipball -H "Accept: application/vnd.github+json" > /tmp/award-talent-ingest-repo.zip
```

### 2. ChatGPT / 不支持 Git 安装器的客户端
1. 打开右侧 Releases 页面（或下方链接）下载 `award-talent-ingest.zip`：
   https://github.com/Ava-www/award-talent-ingest/releases/latest
2. 在 ChatGPT 侧边栏进入 **Plugins → Skills → Add / Create → Upload from your computer**，选择刚下载的 zip 上传。

### 3. 通用安装脚本（本地已有本压缩包目录时）
```bash
python3 scripts/install_skill.py --target codex
```
支持 `--target agents / claude / repo / doubao / custom --dir <路径>`。

## 使用示例
> 使用 award-talent-ingest 采集「2025 年图灵奖」或「某某某（化学奖得主）」的全字段档案，查不到的字段留空并注明原因，所有结论必须附可核验的来源链接与原文引句。

> 提示：批量采集建议配置个人免费 OpenAlex API Key（环境变量 `OPENALEX_API_KEY` 或参数 `--api-key`），避免共享 IP 匿名配额限流；不带 Key 遇到 429 时脚本会把失败 URL 写入 `missing_urls.txt`，可用 `--offline` 缓存模式配合网页抓取重跑。
