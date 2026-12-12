# 趋势译站 · 全球 AI 资源中文工作台

一个发布在 GitHub Pages 的中文资源目录。把用户指定的 Skill / AI 工具站、可复用的全球 CC0 元数据、相关 GitHub 项目与 GitHub Trending 放在同一处查询。网站保留每条资源的原链接、来源、分类和抓取时间。收录是检索入口，**不代表项目质量、价格、可用性或安全性已验证**。

**在线访问：[趋势译站 · 全球 AI 资源中文工作台](https://wulinjun007.github.io/github-skill-atlas-zh/)**

## 使用

- 打开 GitHub Pages 网站，在“资源目录”搜索中文或英文关键词；可以依次按类型、来源、领域、细分类别筛选，收藏保存在当前浏览器。
- 切到“GitHub 热榜”查看发布时抓取的今日、本周、本月原榜顺序。热榜内无匹配只表示当次榜单无匹配。
- 输入关键词后，页面还会直接查询 GitHub 全站公开仓库，并明确标注这些结果不属于热榜。匿名 GitHub Search API 有频率限制；失败时可点原站搜索链接继续查。
- 页面标注各来源最近抓取时间。某来源失败时保留最后一次成功快照并标为“旧快照”。“实时”在此指 GitHub 全站仓库搜索在输入后请求官方 API；目录和热榜是定时发布快照，更新时间以页面显示为准。

## 数据与更新

公开站由 `pages/` 下的静态 HTML/CSS/JS 和 JSON 构成，不依赖用户电脑上的服务或登录态。`publish_site.py` 从公开源生成 `pages/data/catalog.json` 与 `pages/data/trending.json`。`.github/workflows/pages.yml` 在主分支更新、每天两次计划任务及手动触发时重抓并发布。计划任务可能延迟；以页面实际抓取时间判断新旧。

来源采集器只读取公开列表、公开 README 或 [Best of AI 内容库中标明 CC0 的元数据](https://github.com/best-of-ai/best-of-ai/blob/main/LICENSE)，不下载或执行任何列出的 Skill。部分原站限制自动访问，网站只保留合规可读的首页范围或原站入口，具体覆盖范围逐站显示。任何源站的商品、模型和技能说明仍需回原站核对。

中文简介来自原站或 AI 译文。译文按是否逐条对照原文分别标为“AI 译文 · 已对照原文”或“机器翻译 · 请核对原文”，并保留原文；原站只有表情符号或占位符时会标“原站未提供可读简介”。未来新增条目在译文完成前会标“中文简介待补全”。GitHub Pages 的运行环境不能调用用户电脑上的 Ollama，也不会在前端暴露 GitHub 令牌或付费 API Key。

## 本地预览

```sh
python3 -m http.server 8896 --directory pages
```

然后打开 `http://127.0.0.1:8896/`。如果要手动更新数据，先安装依赖并运行 `python3 publish_site.py --refresh`；公开来源失败时脚本保留上次成功快照。新接口可能有请求额度或 robots 限制，避免高频重复抓取。

## 来源、验收与费用

- [全球来源与 GitHub 前 20 对标](GLOBAL_SOURCES_RESEARCH.md)
- [本站功能和部署验收](PUBLIC_QA.md)
- [GitHub Trending](https://github.com/trending) 为热榜事实源；[GitHub Repository Search](https://docs.github.com/en/rest/search/search) 为全站仓库搜索，两者排序不同。
- 网页和数据更新无需新增付费服务。GitHub Pages 与公开仓库的标准 Actions runner 适用 GitHub 免费计划；外部来源、GitHub 搜索及模型/产品本身可能有各自限制。本站不代用户购买、安装或登录资源。

第三方标题、简介、商标和链接归各自权利人；本站只做短摘要索引并链接回原出处。Best of AI 的 `content/` 与 `data/` 依上游许可证为 CC0；本站代码未声明额外许可证。
