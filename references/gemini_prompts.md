# 修改 Prompt 的指南

`analyze_video.py` 的 prompt 是这个 skill 最有杠杆的位置。这份文档解释怎么改、改哪里、改了之后要同步什么。

## Prompt 的三个动态部分

`build_analysis_prompt(vertical, extra_context)` 会动态组装出最终 prompt,包含:

1. **Few-shot 示例**(`FEW_SHOT_EXAMPLE`)
   - 给模型示范一条高质量分析输出的颗粒度和语气
   - 不是给答案,只校准风格
   - 当前用的是一个早 C 晚 A 痛点段的范例

2. **品类侧重**(由 `-v` 决定,从 `VERTICAL_HINTS` 字典查)
   - 告诉模型这个品类的爆款逻辑重点关注什么
   - 7 种内置品类:beauty / food / knowledge / ecommerce / emotional / tech / fashion

3. **用户补充背景**(由 `-c` 决定)
   - 用户能提供的最有价值的"知识",通常是品牌、人群、目标平台
   - 比改 prompt 影响更大,先建议用户充分提供

4. **主任务说明**(固定部分)
   - 12 种 type 枚举(动态从 `MOMENT_TYPES` 字典生成,改字典自动同步)
   - 输出 JSON schema
   - 时间戳铁律
   - 评分克制原则

## 加新 type 枚举

同步改三处,任何一处漏了都会出问题:

1. **`scripts/analyze_video.py`** 的 `MOMENT_TYPES` 字典
   ```python
   MOMENT_TYPES = {
       ...,
       "your_new_type": "中文描述,会写进 prompt 给模型看",
   }
   ```
   `validate_analysis()` 会自动用这个字典做白名单校验,加完就生效。

2. **`scripts/generate_report.py`** 的 `TYPE_LABELS` 和 `TYPE_GROUP` 字典
   ```python
   TYPE_LABELS = {
       ...,
       "your_new_type": "中文标签",  # 显示在 badge 上
   }
   TYPE_GROUP = {
       ...,
       "your_new_type": "g-<group_name>",  # 决定 badge 色系组
   }
   ```

3. **`assets/report_template.html`** 和 **`assets/comparison_template.html`** 的 `.badge-xxx` CSS
   ```css
   .badge-your_new_type { background: #xxxxxx; color: #yyyyyy; }
   /* 深色主题下浅填充 badge 需要降亮度 */
   body.theme-reelforge-dark .badge-your_new_type { background: ...; color: ...; }
   ```

加完后,跑一次单元测试:

```python
from analyze_video import validate_analysis, MOMENT_TYPES
print('your_new_type' in MOMENT_TYPES)  # True
```

## 加新 vertical 品类侧重

只改 `scripts/analyze_video.py` 一处:

```python
VERTICAL_HINTS = {
    ...,
    "pet": """【品类侧重:萌宠】
- 重点识别 relatability(主人日常)、super_effect(萌宠瞬间)、social_proof(网友共鸣评论)
- 注意萌宠主角的"人格化"程度,这是萌宠类爆款的核心差异点
- 评估视频是否有"涨粉钩"(让陌生用户也想关注的萌点)""",
}
```

`argparse` 的 `choices` 是自动从字典 keys 取的,会自动支持新值。

然后也要在 `scripts/run_pipeline.py` 和 `scripts/batch_analyze.py` 的 `choices` 里加上对应值(因为它们是显式列出的):

```python
choices=["", "beauty", "food", ..., "pet"],
```

## 改 Few-shot 示例

`FEW_SHOT_EXAMPLE` 是个字符串常量,直接改即可。注意:

- 示例只用作"风格参考",模型实际产出仍由它自己看视频得出
- 示例的颗粒度会显著影响输出的颗粒度,所以示例里 `analysis` 字段要够"信息密度高"
- 不要在示例里包含具体的品牌名或可识别的人物,避免污染模型对真实视频的判断

如果发现模型产出某个特定字段质量不稳定(比如 `analysis` 偏短),可以加第二条 few-shot 专门示范那个字段。

## 改 SYSTEM_INSTRUCTION

`SYSTEM_INSTRUCTION` 是模型的"人设"。当前强调:

- 结构化思维拆解,不感性堆形容词
- 关注用户心理(为什么停留、互动、转发)
- 评分克制(8 分以上慎重,9 分以上要现象级)
- 拒绝谄媚(即便视频优秀,也找出至少 1 个改进点)

如果产出风格偏离了上述任何一条,优先调 `SYSTEM_INSTRUCTION`,这比改 `ANALYSIS_PROMPT` 影响更直接。

## 字段层面的常见调整

### 想让 `analysis` 更深

调高字数下限(目前 60-100 字),并在 `SYSTEM_INSTRUCTION` 里强调"每条 analysis 必须包含用户心理 + 内容设计两个层面"。

### 想让 `viral_score` 分布更宽

模型默认会扎堆 7-8 分。在 prompt 里加:"评分要拉开差距,弱片段可以打到 4-5 分,平庸片段 6 分,真正出彩的才到 8+ 分"。

### 想新增字段(例如"互动潜力预估")

1. 在 `ANALYSIS_PROMPT` 里加字段说明 + JSON schema 字段
2. `validate_analysis()` 里加对应检查(可选)
3. `generate_report.py` 的 `prepare_render_data()` 里给字段做兜底
4. `assets/report_template.html` 里加渲染逻辑

## 横向对比的 prompt

`scripts/compare_videos.py` 里有独立的 `CROSS_ANALYSIS_PROMPT`,用于让 Gemini 看完所有 JSON 后做二次智能聚合。这个 prompt 强调:

- 只看每条视频本身已经被识别出来的事实,不要凭空创造新事实(避免幻觉)
- 输出严格 JSON,字段固定
- 共性洞察、可迁移结构、风险提示三个维度

如果想增加新的横向洞察维度(比如"高分视频的共性 vs 低分视频的失败模式对比"),在 `CROSS_ANALYSIS_PROMPT` 的 JSON schema 里加字段,并在 `assets/comparison_template.html` 里加对应渲染。

## 调试技巧

### 看模型实际收到的 prompt

```python
from analyze_video import build_analysis_prompt
prompt = build_analysis_prompt(vertical='beauty', extra_context='早C晚A教程')
print(prompt)
```

### 模型返回的 JSON 解析失败

`analyze_video.py` 自带 2 次重试。如果还失败,原始响应会保存为 `*.raw.txt`,直接打开看模型返回了什么。

常见原因:
- 模型回了 markdown 包裹(被 `extract_json()` 自动剥掉,但有时会失败)
- 模型添加了前言或解释(被剥不掉的话,在 prompt 里更强烈地强调"只输出 JSON")
- 字段缺失(`validate_analysis()` 报错,在 prompt 里把 schema 描述得更明确)

### 模型对特定品类表现差

优先改对应 vertical 的 `VERTICAL_HINTS` 条目,把那个品类的爆款逻辑写得更具体。其次才是改 `ANALYSIS_PROMPT` 主体。

## 不要做的事

- ❌ 不要在 prompt 里要求模型识别 BGM 具体曲目 —— 模型会编
- ❌ 不要在 prompt 里要求识别具体人物 —— 隐私 + 幻觉风险
- ❌ 不要把 prompt 写得太长 —— 当前主 prompt 约 6000 字符,再长 token 成本会跳一档,效果增益递减
- ❌ 不要去掉 "纯 JSON 输出" 的强约束 —— 这是流水线契约的基础
