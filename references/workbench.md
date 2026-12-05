# 工作台和日期归档

- 打开发布生成的 `热点监控工作台.html`。日期、快照和默认主视觉写在同一个 HTML 里，可以直接发给别人查看。迁移后继续取数时，同时携带「日报归档」「取数快照」和「工作台风格.json」。
- `日报归档/YYYY-MM-DD.json` 每个日期一份。同日更新已有日期，其他日期继续保留。日历依据北京时间，平台原帖和榜单分别保留各自的时间。
- 每次成功发布自动保留完整日报快照。同一天可以保存多轮，重复发布同一个取数时刻更新这条记录。重建页面时会补录已有日报作为历史基线。`publish` 默认记录手动取数，定时任务发布时追加 `--run-kind scheduled`。各平台数据的比较沿用自身榜期和采集时间。
- 总览的「查看完整对比」默认使用上一轮手动取数，可切换其他历史轮次。全站只有一轮时，已保存前值的同帖视频仍可比较。音乐的进出前 20 需要有足够的榜单覆盖，视频的精确增量需要确切读数，AI 进展沿用已核实的原文及主题关联。
- 页面右上的「外观」可以改预设、强调色、留白、版式和标题字形。将导出的「工作台风格.json」放到工作台所在目录，可让下一份也沿用。也可以直接请 Codex 改这份设置并重建。页面即时调整依赖浏览器本地保存能力，导出设置可以跨浏览器使用。

默认采用折纸蓝、舒展留白、音乐并排和系统标题。风格字段均可省略，`accent` 留空使用预设色。

| 设置 | 取值 |
| --- | --- |
| preset | `paper` 折纸蓝，`xiaowu` 墨黑 |
| accent | 例如 `#FFC200` |
| density | `comfortable` 舒展，`compact` 紧凑 |
| layout | `columns` 并排，`stacked` 纵排 |
| font | `ink` 书写风格，`system` 系统字体 |

工作台默认使用 Skill 的 `assets/workbench.html`。需要项目专属模板时，把它复制为工作台旁的「工作台模板.html」后编辑，发布和重建会优先使用副本。保留 `__WORKBENCH_DATA__` 数据入口。`--template` 可指定本地预览模板。

# 日报字段

取数后运行 `prepare.py` 可获得完整草稿格式。Windows 可用 `py -3` 代替 `python3`。所有 URL 都用可直接打开的公开 HTTPS 链接。所有发布时间、播放核验和互动取数时间使用带时区的 ISO 时间，例如 `2026-12-05T15:18:00+08:00`。榜期只有日期时用 `YYYY-MM-DD`。

- 顶层为 `date`、`updated_at`、`music`、`videos`、`ai`、`sources` 和 `notes`。日期格式 `YYYY-MM-DD`。来源为 `{label,url}` 数组，`notes` 为文本数组。
- `music` 包含 `note`、`groups` 和 `charts`。`groups` 固定 `multi`、`rising`、`bgm` 三个数组。每首填写 `title,artist,ranks,summary,url,playback,action`。`ranks` 是 `{label,rank,url}` 数组。`playback` 用 `verified`（本轮实播）、`earlier`（以前实播）或 `unchecked`（未实播）。在 `summary` 写版本、实播时间或时长。榜单填 `name,url,captured_at,released_at,tracks`，榜位列使用 `{rank,title,artists}`，`artists` 为文本数组。
- `videos` 使用 `{note,items}`。每项填 `title,url,reason,author,published_at,checked_at,likes,comments,saves,shares,status,categories`，赛道 ID 见 `scripts/video_categories.py`。状态 `new` 为新入选，`reviewed` 为原帖复核。同一时点的互动保留页面显示精度。只有明确显示零时填 `0`。如果有前次同帖完整读数，用 `previous` 保存 `checked_at,likes,comments,saves,shares`。
- `ai` 使用 `{note,items}`。每条填 `title,summary,why,source,category,published_at,url`，`published_at` 为原始发布日期，使用 `YYYY-MM-DD`。`url` 指向发布方或首发来源。
- AI 条目可带 `topic_key`、`previous_urls` 和 `milestone`。跟踪同一产品或同一型号时沿用同一个 `topic_key`，或用 `previous_urls` 关联已核实的历史原文。按原文填写 `milestone`，可选 `announced`（发布消息）、`features`（新增功能）、`trial`（开放试用）、`available`（上线可用）、`weights_pending`（权重待开放）和 `weights`（已开放权重）。
- 数据不足时保留空数组，用 `note` 写本轮情况。展示历史榜单回放时标明其快照日期和未核内容。
- 总览的歌曲、视频和 AI 条目可以加 `cover_url`，指向已核实的原曲封面、原帖画面或发布方演示图，使用公开 HTTPS 图片。缺图或加载失败时显示折角卡。

从别处收到某天的日报 JSON 时，可以先用 `workbench.py validate --input <日报.json>`，再用 `publish` 导入。更新已有日期前先比较核验时间。改外观时只运行 `rebuild`。
