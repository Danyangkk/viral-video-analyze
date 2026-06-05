---
name: viral-video-analyzer
description: 拆解爆款短视频的完整方法论。用 Gemini 全模态模型对视频做画面级理解,识别钩子、痛点、共鸣、权威、他证、超级效果、对比转变、反转、紧迫感、CTA 等 12 种关键时刻,用 FFmpeg 切出对应片段,渲染成带评分、片段卡片、可复用公式、潜在隐忧的 HTML 分析报告(支持研报、深色金调、小红书三套主题)。也支持批量分析 N 条视频 + Gemini 二次智能聚合产出横向对比报告。任何时候用户上传了短视频(抖音/视频号/小红书/TikTok)、说"这条为什么火"、"帮我拆解这条爆款"、"分析这条视频的爆款逻辑"、"切出关键片段"、"做一份视频分析报告"、"批量分析竞品"、"做横向对比",或提供了 mp4/mov 文件让你帮忙看,都应该使用这个 skill。即便用户没明说"爆款分析",只要场景是短视频内容拆解、竞品视频研究、标杆库建设,也要主动用这个 skill。
---

# 爆款视频分析 Skill

把一条短视频拆成可复用的方法论。这个 skill 不是简单地"看视频写感想",而是用一套确定的流水线 —— Gemini 做画面级理解 → FFmpeg 切片 → HTML 渲染 —— 产出一份能直接发给团队、能反推到拍摄脚本的分析报告。批量模式下,还能把 N 条视频的洞察叠在一起,找出共性爆款引擎。

## 核心理念

**外层确定,内层智能。**

- **外层**是一条不变的 DAG:分析 → 切片 → 渲染。每一步的输入输出都是结构化的。批量模式只是把这条 DAG 在更高层级复用。
- **内层**是 Gemini 2.5 的视觉理解力,负责"看懂"视频在做什么、为什么有效。

这样做的好处是结果可预测、能复跑、出错时能定位到具体一步。不要把整条流水线塞给模型自己自由发挥。

## 何时使用

主动用这个 skill 的信号:

- 用户上传了 mp4/mov/avi 文件,问"帮我看看这条"、"这条为什么火"、"拆解一下"
- 用户提到"爆款分析"、"竞品视频"、"标杆视频"、"对标账号"
- 用户想要"切出某个画面"、"提取高光片段"、"分关键帧"
- 用户说"做横评"、"对比竞品 N 条视频"、"建立标杆库"、"找共性套路" → 用批量+对比模式
- 任何"短视频 + 分析/研究/复盘"的组合

**不要用的场景:**

- 用户只是想剪视频(没有分析诉求)→ 用普通的 ffmpeg 指令
- 用户问的是视频技术参数(分辨率、码率)→ 用 ffprobe 直接答
- 用户想做长视频章节标记 → 这套提示词是为 60s 以内的短视频调的,长视频效果会下降

## 两种工作流

### 单视频模式

三个步骤,每步对应一个独立脚本。常规情况下直接跑 `run_pipeline.py` 一键产出报告;只有当用户明确想单独跑某一步(比如"只分析不切片")时,才分步调用。

```
视频文件 ──► analyze_video.py ──► analysis.json ──► extract_clips.py ──► clips/ ──► generate_report.py ──► report.html
                  ↑                                            ↑                                              ↑
               Gemini                                       FFmpeg                                       Jinja2 模板
```

### 批量 + 对比模式

```
videos/ ──► batch_analyze.py ──► video_0001/ video_0002/ ... + batch_summary.json ──► compare_videos.py ──► comparison.html
                ↑                         ↑                              ↑
            扫目录/CSV          每条独立跑完整流水线              本地聚合 + Gemini 二次智能洞察
```

## 第 0 步:环境检查

在调用任何脚本前,先确认环境:

1. **Python 依赖**:`pip install -r requirements.txt`(包含 `google-genai`、`jinja2`、`python-dotenv`)
2. **FFmpeg**:运行 `ffmpeg -version`,如果没有,根据系统提示用户安装(macOS: `brew install ffmpeg`;Ubuntu: `apt install ffmpeg`)
3. **Gemini API Key**:检查环境变量 `GOOGLE_API_KEY` 或同目录下的 `.env` 文件。没有的话,引导用户去 [aistudio.google.com](https://aistudio.google.com/apikey) 申请,复制 `.env.example` 为 `.env` 并填进去

如果用户在 Claude Code 之外的环境(比如直接对话)上传视频,先告知用户这套 skill 需要本地 Python + FFmpeg + API Key,在 claude.ai 网页上跑不了 —— 但你可以帮他把 skill 装到本地 Claude Code 里再用。

## 第 1 步:用 Gemini 分析视频

```bash
python scripts/analyze_video.py <视频路径> -o <输出目录>/analysis.json
```

**核心参数:**

- `-m gemini-2.5-pro` 默认。要更快可用 `gemini-2.5-flash`,但拆解深度会下降,爆款分析建议坚持用 Pro
- `-c "这是一条护肤品种草视频"` 用户能提供的背景,会显著提升分析质量
- `-v <vertical>` **品类侧重**(强烈建议指定,会让模型按对应品类的爆款逻辑分析):
  - `beauty` 美妆个护
  - `food` 美食探店
  - `knowledge` 知识教学
  - `ecommerce` 电商种草 / 直播切片
  - `emotional` 情感共鸣 / 故事化
  - `tech` 3C 数码
  - `fashion` 穿搭时尚

脚本会上传视频到 Gemini File API → 等待 10~30 秒处理 → 调用模型 → 强制 JSON 输出 → 保存到指定路径。

### 输出 JSON 结构(契约)

这个结构是流水线的契约,后续两步都依赖它:

```json
{
  "video_meta": {
    "title": "标题(模型推测)",
    "duration_seconds": 32.5,
    "platform_guess": "douyin | xiaohongshu | tiktok | shipinhao | kuaishou | bilibili | unknown",
    "category": "美妆 | 数码 | 美食 | ...",
    "target_audience": "目标人群画像"
  },
  "viral_analysis": {
    "overall_score": 8.5,
    "hook_strength": 9.0,
    "narrative_structure": "三段式 | 反转式 | 教程式 | 对比式 | 故事化 | 测评式 | 情绪宣泄式 | 其他",
    "core_appeal": "为什么人愿意看完并互动",
    "viral_formula": "可复用的爆款公式,一句话总结",
    "replicable_patterns": ["可复制套路 1", "可复制套路 2"],
    "potential_concerns": ["潜在隐忧 1", "潜在隐忧 2"]
  },
  "key_moments": [
    {
      "type": "pain_point",
      "primary_type": "pain_point",
      "secondary_type": "relatability",
      "start_time": "00:00:00",
      "end_time": "00:00:04",
      "title": "短标题(8字内)",
      "description": "这一秒画面上发生了什么(客观)",
      "analysis": "为什么这段有效(用户心理 + 内容设计)",
      "viral_score": 8.5
    }
  ],
  "visual_style": {
    "color_palette": "...", "shot_language": "...",
    "text_overlay": "...", "bgm_role": "..."
  },
  "improvement_suggestions": ["..."]
}
```

### `key_moments[].type` — 12 种枚举,分 6 组色系

| 组别 | 主类型 | 副类型 | 含义 |
|---|---|---|---|
| **抓人** | `hook` | `curiosity_gap` | 0-3 秒抓住注意力 / 留悬念逼用户继续看 |
| **代入** | `pain_point` | `relatability` | 痛点呈现 / 共鸣场景 |
| **背书** | `authority` | `social_proof` | 专业权威 / 他证(用户证言、销量) |
| **效果** | `super_effect` | `transformation` | 神效"哇"时刻 / 前后对比 |
| **节奏** | `twist` | `urgency` | 反转 / 紧迫感(限时限量) |
| **价值** | `value` | `cta` | 干货输出 / 行动号召 |

- `type` 是主类型,必须从 12 个枚举中选
- `secondary_type` 是可选的次要类型,如果该片段同时具备另一种特质就标注(比如一个 hook 也可能同时是 curiosity_gap)。不适用就填空字符串
- 不是每条视频都有 12 种全部,模型会选最契合的 3-8 个

### Prompt 升级机制

`analyze_video.py` 的 prompt 包含三个动态部分:

1. **Few-shot 示例**:示范一个高质量分析的颗粒度和语气(不是给答案,只校准风格)
2. **品类侧重**(由 `-v` 决定):告诉模型这个品类的爆款逻辑重点关注什么
3. **反爆款思维**:即便视频很好,也要找出 2-4 条 `potential_concerns`,避免谄媚

修改 prompt 看 `references/gemini_prompts.md`。

## 第 2 步:用 FFmpeg 切出关键片段

```bash
python scripts/extract_clips.py <视频路径> <analysis.json> --output-dir <输出目录>
```

脚本读 `key_moments[]`,对每个时间戳 `[start_time, end_time]` 用 FFmpeg 切出一个 mp4 + 一张中点的关键帧 jpg,放到 `<输出目录>/clips/`。文件名稳定可追溯:`01_hook_开场反差.mp4`。

切完后,脚本会把每个 moment 的 `_clip_file` 和 `_frame_file` 写回 analysis.json,供下一步渲染使用。

如果 FFmpeg 失败(片段时长非法、源视频损坏),会跳过那一段但不影响其他片段。

## 第 3 步:渲染 HTML 报告

```bash
python scripts/generate_report.py <analysis.json> <clips 目录> -o <报告路径>.html [--theme <主题>]
```

**核心参数:**

- `-t / --theme` 三套主题任选:
  - `editorial`(默认):暖米白底 + 衬线大标题 + 红色强调,研报风,适合内部分享
  - `reelforge-dark`:深炭灰底 #0f0f10 + 金色 #d4af37 强调,适合对外汇报和投资人材料
  - `xiaohongshu`:温暖橘粉底 #fff5ed + 圆润字体 + 小红书红 #ff2442,适合 C 端社交分享

模板用 Jinja2,关键帧 base64 嵌入 HTML(单文件可分发),视频用相对路径(发文件时把 clips 目录一起带上)。

### 三套主题怎么选

| 场景 | 推荐主题 |
|---|---|
| 团队 wiki、PRD 附件、给老板看的分析 | `editorial` |
| 投资人材料、品牌外发、ReelForge 团队内部研报 | `reelforge-dark` |
| 朋友圈分享、小红书种草、社群发帖 | `xiaohongshu` |

主题只是 `<body class="theme-xxx">` 切换,所有 CSS 都在一个文件内,不破坏单文件分发。

## 第 4 步:一键流水线(单视频快捷方式)

99% 的场景下用这个就够了:

```bash
python scripts/run_pipeline.py <视频路径> -o <输出目录> -v beauty -t editorial
```

会依次跑分析 → 切片 → 渲染,所有产物落在同一目录:
- `analysis.json` 结构化分析数据
- `clips/` 关键片段视频 + 关键帧 jpg
- `report.html` 最终 HTML 报告
- `pipeline.log` 完整日志

## 第 5 步:批量分析(多条视频)

```bash
# 扫描目录里所有 mp4/mov/webm
python scripts/batch_analyze.py --input-dir ./videos/ -o ./batch_out/ -v beauty -t editorial

# 或用 CSV 清单(每行: path,context,vertical 后两列可选)
python scripts/batch_analyze.py --input-csv competitors.csv -o ./batch_out/
```

每条视频独立目录(`video_0001_xxx/`),单条失败不影响其他。完成后产出 `batch_summary.json` 汇总所有视频的元信息。

**适用场景:**
- 竞品横评(同品类下 N 条视频集中拆解)
- 自家账号复盘(过去 N 天的视频集中分析)
- 标杆库建设(把行业 Top 100 视频建成可检索语料库)

## 第 6 步:横向对比(N 条视频找共性)

```bash
python scripts/compare_videos.py batch_out/batch_summary.json -o batch_out/comparison.html -t editorial
```

输出一份对比报告,包含:

1. **本地统计**:评分均值/极差、type 频次条形图、叙事结构分布、视频卡片矩阵
2. **Gemini 二次智能洞察**(独立调用一次 Gemini):
   - 共性钩子套路(从所有 hook 类 moment 里提炼)
   - 共性痛点(同类视频共有的痛点交集)
   - 可迁移结构(哪条视频的套路能搬到哪个品类)
   - 各自差异化亮点
   - 一句话总结(`top_takeaway`)
   - 风险提示(`risk_alerts`)
3. 同样支持三套主题

**加 `--no-llm` 跳过智能聚合**(用于离线/没 API key 的场景,只产出本地统计部分)。

## 决策树:用户给我一个视频/一批视频,我该怎么做

```
用户提供了 1 个视频?
├─ 是 ──► 检查环境 → 用 run_pipeline.py 一键流水线
│        (优先建议指定 -v 品类侧重,默认 editorial 主题)
└─ 否 ──► 提供了多个视频或一个目录?
         ├─ 是 ──► 检查环境 → batch_analyze.py 批量 → compare_videos.py 对比
         │        (强烈建议指定 -v 让所有视频用统一品类侧重)
         └─ 否 ──► 没有视频文件,只是讨论方法论?
                  └─► 直接用 references/ 里的知识回答,不用跑脚本
```

## 常见用户意图 → 脚本映射

| 用户说 | 你该做 |
|---|---|
| "帮我拆解这条爆款"、"为什么这条火" | `run_pipeline.py`,默认 editorial 主题 |
| "我是做美妆的,看这条" | `run_pipeline.py -v beauty` |
| "给老板看的版本"、"做研报"、"高级一点" | 加 `-t reelforge-dark` |
| "我想发小红书"、"做种草分享" | 加 `-t xiaohongshu` |
| "做横评"、"对比这 10 条"、"竞品分析" | `batch_analyze.py` → `compare_videos.py` |
| "我只要分析数据,不要切片" | `analyze_video.py` 单独跑,或 `--skip-clips` |
| "我已经分析过了,只要换个主题重新渲染" | `generate_report.py --theme xxx` |

## 调优旋钮

如果用户对默认表现不满意,这些是可调的地方:

- **想让模型分析更深更细** → 在 `-c` 里写更具体的背景。模型在视频上看到的画面已经够多,真正缺的是背景知识(品牌、人群、目标平台)
- **特定品类有偏差** → 改 `analyze_video.py` 里的 `VERTICAL_HINTS[<品类>]`,这是最有杠杆的位置
- **加新的 type 枚举** → 同步改三处:`analyze_video.py` 的 `MOMENT_TYPES`、`generate_report.py` 的 `TYPE_LABELS` 和 `TYPE_GROUP`、`assets/report_template.html` 的 `.badge-xxx` CSS
- **新增主题** → 改 `assets/report_template.html` 和 `assets/comparison_template.html`,加 `body.theme-<新主题>` 的 CSS 变量覆盖。同步改 `generate_report.py` 的 `VALID_THEMES`

## 失败模式与降级

- **Gemini 处理超时** → 视频可能过大(>2GB)或格式问题,试试 `ffmpeg -i input -c copy output.mp4` 重打包后再传
- **JSON 解析失败** → 脚本自带 2 次重试,把上一次错误反馈给模型。重试后还失败,原始响应保存为 `.raw.txt` 供人工修复
- **片段时长非法** → FFmpeg 跳过那段,报告里那个 moment 显示"关键帧未生成"
- **API key 不足额度** → 切到 `gemini-2.5-flash`,深度会下降但能跑通
- **批量分析中途某条失败** → 默认 `--continue-on-error` 跳过那条继续其他视频,日志里有完整失败原因
- **compare_videos 不想调用 LLM** → 加 `--no-llm`,只产出本地统计部分

## 参考资料

- `references/analysis_framework.md` — 12 种 type 的判定标准、爆款维度的定义
- `references/gemini_prompts.md` — 怎么修改 prompt、加新 vertical、加新 few-shot
- `examples/example_analysis.json` — 一个完整的 analysis.json 样例,含 secondary_type 和 potential_concerns
