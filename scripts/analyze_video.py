#!/usr/bin/env python3
"""
analyze_video.py — 用 Gemini 2.5 全模态模型拆解一条爆款短视频

输入: 视频文件 (mp4/mov/avi/webm)
输出: 结构化的 JSON 分析结果,供后续 ffmpeg 切片 + HTML 渲染使用

用法:
    python analyze_video.py <video_path> --output <analysis.json>
    python analyze_video.py video.mp4 -o output/analysis.json \
        --model gemini-2.5-pro --context "护肤品种草视频" --vertical beauty

设计原则 — 外层确定·内层智能:
  - 外层 JSON schema 是死的契约(12 种 type 枚举、时间戳格式、字段名)
  - 内层 prompt 可以根据 --vertical 切换分析侧重,但绝不破坏 schema
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    # 没装 python-dotenv 也无所谓,只要环境变量直接有就行
    pass

try:
    from google import genai
    from google.genai import types
except ImportError:
    sys.stderr.write(
        "缺少 google-genai 包。请运行: pip install google-genai\n"
    )
    sys.exit(1)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("analyze")


# ============================================================================
# 12 种关键时刻类型 — 改这里就能扩展或调整枚举
# ============================================================================
# 这是契约的核心。如果新增 type,必须同步更新:
#   - generate_report.py 的 TYPE_LABELS
#   - assets/report_template.html 的 .badge-xxx CSS

MOMENT_TYPES = {
    # 抓人 — 第一眼吸引
    "hook":           "钩子,通常出现在 0-3 秒,瞬间抓住注意力",
    "curiosity_gap":  "好奇缺口,留下悬念或抛出反常识问题,逼用户看下去",
    # 代入 — 让用户认为这条视频和自己有关
    "pain_point":     "痛点呈现,激发'这说的就是我'的瞬间",
    "relatability":   "共鸣场景,展示用户日常熟悉的处境或情绪",
    # 背书 — 建立可信度
    "authority":      "权威背书,创作者展示专业身份、机构数据或资质",
    "social_proof":   "社会认同,用户证言、销量数据、达人推荐等他证",
    # 效果 — 视觉冲击
    "super_effect":   "超级效果,产品神效、视觉奇观的'哇'时刻",
    "transformation": "前后对比,使用前/使用后的转变冲击",
    # 节奏 — 打破预期
    "twist":          "反转或意外,打破观众预期的剧情转折",
    "urgency":        "紧迫感,限时限量、错过就没了的促单信号",
    # 价值 — 给到收获
    "value":          "干货价值,信息密度高的知识或技巧输出",
    "cta":            "行动号召,引导点赞 / 评论 / 关注 / 下单",
}


# ============================================================================
# 品类专属分析侧重 — vertical 参数会注入对应的提示
# ============================================================================

VERTICAL_HINTS = {
    "beauty": """【品类侧重:美妆个护】
- 重点识别 super_effect / transformation(产品效果展示是核心)
- 注意"痛点-效果-购买理由"的三段闭环
- 评估视频是否清晰传达了产品功效、使用场景、与同类品的差异点
- 警惕"假效果":镜头/滤镜/演技造成的效果,要在 analysis 中点出""",

    "food": """【品类侧重:美食探店 / 食品】
- 重点识别 super_effect(诱人画面)、relatability(日常吃饭场景)、value(性价比/隐藏菜单)
- 注意"色香味"如何用画面替代(蒸汽、拉丝、咀嚼声、汤汁飞溅)
- 评估第一口出现的时机,以及是否给了清晰的"必点"指引""",

    "knowledge": """【品类侧重:知识教学 / 干货分享】
- 重点识别 value(信息密度)、curiosity_gap(疑问钩子)、authority(讲者资质)
- 注意结构是否清晰(几点几步、有无总结)
- 评估"是否值得收藏"——这是知识类视频的核心 KPI""",

    "ecommerce": """【品类侧重:直播切片 / 直播种草 / 商品种草】
- 重点识别 social_proof(销量数据/抢光)、urgency(限时/直降)、cta(下单引导)
- 注意"价格锚点"出现的方式(原价划掉、对比品牌价)
- 评估购买决策是否被推到临界点(为什么"现在就要买")""",

    "emotional": """【品类侧重:情感共鸣 / 故事化】
- 重点识别 relatability(场景代入)、twist(剧情反转)、hook(开篇情绪)
- 注意人物关系如何在 5 秒内被建立
- 评估情绪曲线:平 → 起 → 转 → 落,是否完整""",

    "tech": """【品类侧重:3C 数码 / 测评】
- 重点识别 authority(测评者身份)、value(参数对比)、transformation(实测效果)
- 注意"硬指标 vs 软体验"的平衡
- 评估是否回答了"和上一代/竞品比怎么样"这个核心问题""",

    "fashion": """【品类侧重:穿搭 / 时尚】
- 重点识别 transformation(换装前后)、relatability(身材/场景代入)、super_effect(穿搭神反差)
- 注意"通勤/约会/出游"等场景标签是否清晰
- 评估是否给出了可复制的"公式"(单品+搭配法则)""",
}


# ============================================================================
# Few-Shot 示例 — 给模型示范一个高质量分析输出的样子
# ============================================================================
# 这只是示范"颗粒度和语气",不是给答案。模型的具体输出仍由它自己看视频得出。

FEW_SHOT_EXAMPLE = """## 高质量分析示例(仅作风格参考,不要照抄内容)

假设有一条 27 秒的"早 C 晚 A"护肤教程视频,优秀的 key_moments 单条应该是这样:

```json
{
  "type": "pain_point",
  "primary_type": "pain_point",
  "secondary_type": "relatability",
  "start_time": "00:00:03",
  "end_time": "00:00:07",
  "title": "镜中暗黄脸",
  "description": "近景特写素颜面部,光线刻意压暗,镜面镜头展示皮肤暗黄、毛孔粗大。",
  "analysis": "用'素颜对照镜'制造代入感,4 秒内完成痛点击中。镜面镜头视角让观众感觉是自己在照镜子,触发认领心理。光线压暗是刻意手法,放大问题以正当化后续解决方案。",
  "viral_score": 8.5
}
```

注意几个关键点:
- description 是客观的画面陈述,不带评价
- analysis 解释"为什么有效",从用户心理(代入、认领)+ 内容手法(镜面镜头、光线)两个角度展开
- 时间戳精确到秒,片段长度 4 秒,符合 0.5-8 秒区间
- 同时标注 primary_type + secondary_type,因为这一段既是痛点也是共鸣"""


# ============================================================================
# 主提示词
# ============================================================================

SYSTEM_INSTRUCTION = """你是一位资深的短视频爆款分析师,长期研究抖音、视频号、小红书、TikTok 等平台的内容传播规律。

你的工作不是"夸视频"或"挑毛病",而是冷静地拆解一条视频为什么能爆 —— 找到可复用的方法论、可复制的套路、可执行的改进点。

你的分析风格:
- 用结构化思维拆解,不感性堆形容词
- 关注用户心理(为什么停留、为什么互动、为什么转发)
- 给出可量化的评分,但每个评分都要有依据
- 关键时刻必须给出精确到秒的时间戳
- 用中文输出,且语言要专业、克制、有信息密度
- 评分要克制:8 分以上的视频已经很少见,9 分以上要有现象级特征
- 拒绝谄媚:即便视频确实优秀,也要找出至少 1 个潜在改进点
"""


def _build_moment_type_section() -> str:
    """根据 MOMENT_TYPES 字典自动生成 prompt 中的 type 说明部分。"""
    lines = []
    for type_key, desc in MOMENT_TYPES.items():
        lines.append(f'  * "{type_key}" — {desc}')
    return "\n".join(lines)


def build_analysis_prompt(vertical: str = "", extra_context: str = "") -> str:
    """组装完整的 ANALYSIS_PROMPT,根据 vertical 注入品类侧重。"""

    type_section = _build_moment_type_section()

    # 1. Few-shot 在前,先校准风格
    parts = [FEW_SHOT_EXAMPLE, "\n\n---\n\n"]

    # 2. 品类侧重(如果指定)
    if vertical and vertical in VERTICAL_HINTS:
        parts.append(VERTICAL_HINTS[vertical])
        parts.append("\n\n")
    elif vertical:
        log.warning(
            f"未知品类 '{vertical}',可用: {', '.join(VERTICAL_HINTS.keys())}"
        )

    # 3. 用户补充背景
    if extra_context:
        parts.append(f"【用户补充背景】{extra_context}\n\n")

    # 4. 主任务说明
    parts.append(f"""## 任务

请按以下框架分析这条短视频,并严格按 JSON 格式输出。不要添加 markdown 代码块标记,不要写任何额外解释,只返回纯 JSON。

## 分析框架

### 1. 视频元信息 (video_meta)
- title: 你为这条视频起的标题 (不超过 20 字,要点明卖点)
- duration_seconds: 视频总时长 (秒,浮点数)
- platform_guess: 推测的来源平台,枚举值 ["douyin", "xiaohongshu", "tiktok", "shipinhao", "kuaishou", "bilibili", "unknown"]
- category: 内容品类 (如 "美妆个护"、"3C 数码"、"美食探店"、"知识教学" 等)
- target_audience: 目标人群画像 (一句话描述,如 "25-35 岁一线城市职场女性")

### 2. 爆款分析 (viral_analysis)
- overall_score: 综合爆款潜力评分 (0~10,精确到 0.5,8 分以上要慎重)
- hook_strength: 钩子强度评分 (0~10,只看前 3 秒)
- narrative_structure: 叙事结构,枚举值 ["三段式", "反转式", "教程式", "对比式", "故事化", "测评式", "情绪宣泄式", "其他"]
- core_appeal: 核心吸引力,一句话回答"用户为什么愿意看完",30 字以内
- viral_formula: 爆款公式,一句话总结这条视频的可复用套路
- replicable_patterns: 可复制的套路,3-5 条,每条 15 字以内的短句
- potential_concerns: 潜在隐忧,2-4 条,即使视频很好也要找出来 (每条 20 字以内,如 "效果可能受滤镜美化"、"目标人群过窄")

### 3. 关键时刻 (key_moments) — 最重要的部分
拆出 3-8 个关键时刻,每个对象包含:
- type: 主类型 (必须从下方 12 个枚举中选最贴近的一个)
- primary_type: 与 type 相同,显式重复
- secondary_type: 次要类型 (可选,如果该片段同时具备另一种特质,从枚举中选;不适用则填空字符串 "")
- start_time: 起始时间,格式 "HH:MM:SS"
- end_time: 结束时间,格式 "HH:MM:SS",必须严格大于 start_time,且片段长度 0.5-8 秒为宜
- title: 这个片段的短标题 (8 字以内)
- description: 客观描述画面发生了什么 (40 字以内,不带评价)
- analysis: 为什么这段有效,从用户心理 + 内容设计两个角度解释 (60-100 字)
- viral_score: 该片段的爆款贡献分 (0~10)

【12 种 type 枚举】(选最贴近的;同时建议在 secondary_type 标注另一个相关维度)
{type_section}

【时间戳铁律】
- 时间戳必须精确到秒级,不要写"约 5 秒"这种模糊表述
- 一个 hook 一定要落在 0-5 秒区间(如果有 hook)
- 整个视频按时间顺序排列 key_moments,同类型片段不要时间重叠
- 不是每个视频都有全部 12 种类型,选最契合的 3-8 个就够

### 4. 视觉风格 (visual_style)
- color_palette: 色彩描述 (如 "高饱和暖色调,粉色和金色为主")
- shot_language: 运镜风格 (如 "手持纪实感,频繁切换近景特写")
- text_overlay: 字幕样式 (如 "大字号黑体描白边,关键词用对比色")
- bgm_role: BGM 在节奏中的作用 (不要识别具体曲目,只描述功能,如 "卡点强节奏推动情绪")

### 5. 改进建议 (improvement_suggestions)
如果要复刻或优化这条视频,3-5 条可执行的建议,每条 20 字以内。
即便原视频已经很好,也要给出至少 2 条有价值的改进方向。

## 输出 JSON Schema(严格遵守字段名和层级)

{{
  "video_meta": {{
    "title": "string",
    "duration_seconds": 0.0,
    "platform_guess": "string",
    "category": "string",
    "target_audience": "string"
  }},
  "viral_analysis": {{
    "overall_score": 0.0,
    "hook_strength": 0.0,
    "narrative_structure": "string",
    "core_appeal": "string",
    "viral_formula": "string",
    "replicable_patterns": ["string"],
    "potential_concerns": ["string"]
  }},
  "key_moments": [
    {{
      "type": "string",
      "primary_type": "string",
      "secondary_type": "string",
      "start_time": "HH:MM:SS",
      "end_time": "HH:MM:SS",
      "title": "string",
      "description": "string",
      "analysis": "string",
      "viral_score": 0.0
    }}
  ],
  "visual_style": {{
    "color_palette": "string",
    "shot_language": "string",
    "text_overlay": "string",
    "bgm_role": "string"
  }},
  "improvement_suggestions": ["string"]
}}

直接输出 JSON,不要加 ```json 标记,不要写任何前言或解释。""")

    return "".join(parts)


# ============================================================================
# Gemini 调用
# ============================================================================


def get_client() -> genai.Client:
    api_key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")
    if not api_key:
        sys.stderr.write(
            "未找到 GOOGLE_API_KEY 环境变量。\n"
            "请去 https://aistudio.google.com/apikey 申请,然后:\n"
            "  方式 1: export GOOGLE_API_KEY=your_key\n"
            "  方式 2: 复制 .env.example 为 .env,填入 key\n"
        )
        sys.exit(2)
    return genai.Client(api_key=api_key)


def upload_video(client: genai.Client, video_path: Path) -> Any:
    """上传视频到 Gemini File API,等待处理完成。"""
    if not video_path.exists():
        raise FileNotFoundError(f"视频文件不存在: {video_path}")

    size_mb = video_path.stat().st_size / (1024 * 1024)
    log.info(f"上传视频 ({size_mb:.1f} MB): {video_path.name}")

    video_file = client.files.upload(file=str(video_path))
    log.info(f"上传完成,文件 ID: {video_file.name}")

    # Gemini 需要时间处理视频,先等它进入 ACTIVE 状态
    log.info("等待 Gemini 处理视频...")
    start = time.time()
    while video_file.state.name == "PROCESSING":
        if time.time() - start > 300:  # 5 分钟超时
            raise TimeoutError("Gemini 处理超时,视频可能过大或格式不支持")
        time.sleep(3)
        video_file = client.files.get(name=video_file.name)

    if video_file.state.name == "FAILED":
        raise RuntimeError(f"Gemini 处理失败: {video_file.state.name}")

    log.info(f"视频处理完成,耗时 {time.time() - start:.1f}s")
    return video_file


def call_gemini(
    client: genai.Client,
    video_file: Any,
    model: str,
    prompt: str,
) -> str:
    """调用 Gemini,返回原始文本响应。"""
    log.info(f"调用 {model} 进行分析...")
    response = client.models.generate_content(
        model=model,
        contents=[video_file, prompt],
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            temperature=0.4,  # 低一点保证 JSON 结构稳定
            response_mime_type="application/json",  # 强制 JSON 输出
        ),
    )
    return response.text or ""


# ============================================================================
# JSON 解析与修复
# ============================================================================


def extract_json(text: str) -> str:
    """从模型响应中提取 JSON 字符串。即便要求了纯 JSON,模型偶尔还是会包 markdown。"""
    text = text.strip()
    # 去掉 markdown 代码块标记
    fence_match = re.match(r"^```(?:json)?\s*\n(.*?)\n```\s*$", text, re.DOTALL)
    if fence_match:
        text = fence_match.group(1)
    # 找第一个 { 和最后一个 } 之间的内容
    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace >= 0 and last_brace > first_brace:
        text = text[first_brace : last_brace + 1]
    return text.strip()


def validate_analysis(data: dict[str, Any]) -> list[str]:
    """检查分析结果的关键字段是否齐全。返回错误列表(空列表表示通过)。"""
    errors: list[str] = []

    required_top = ["video_meta", "viral_analysis", "key_moments", "visual_style"]
    for key in required_top:
        if key not in data:
            errors.append(f"缺失顶层字段: {key}")

    if "key_moments" in data:
        if not isinstance(data["key_moments"], list) or not data["key_moments"]:
            errors.append("key_moments 必须是非空数组")
        else:
            valid_types = set(MOMENT_TYPES.keys())
            for i, moment in enumerate(data["key_moments"]):
                for field in ["type", "start_time", "end_time", "title", "analysis"]:
                    if field not in moment:
                        errors.append(f"key_moments[{i}] 缺失字段: {field}")
                # type 必须在枚举内
                if "type" in moment and moment["type"] not in valid_types:
                    errors.append(
                        f"key_moments[{i}].type '{moment['type']}' 不在枚举内,"
                        f"必须是 {sorted(valid_types)} 之一"
                    )
                # 时间戳格式检查
                for field in ["start_time", "end_time"]:
                    if field in moment and not re.match(
                        r"^\d{2}:\d{2}:\d{2}(\.\d+)?$", str(moment[field])
                    ):
                        errors.append(
                            f"key_moments[{i}].{field} 格式错误,应为 HH:MM:SS: {moment[field]}"
                        )

    return errors


def analyze_with_retry(
    client: genai.Client,
    video_file: Any,
    model: str,
    prompt: str,
    max_retries: int = 2,
) -> dict[str, Any]:
    """带 JSON 修复重试的分析。"""
    last_error = ""
    last_raw = ""

    for attempt in range(max_retries + 1):
        if attempt == 0:
            raw = call_gemini(client, video_file, model, prompt)
        else:
            # 重试时,把上次的错误反馈给模型让它修正
            log.warning(f"第 {attempt} 次重试,反馈错误: {last_error[:120]}")
            fix_prompt = (
                f"{prompt}\n\n"
                f"---\n你上次返回的内容存在以下问题:\n{last_error}\n\n"
                f"请重新生成完整的、符合 schema 的 JSON。"
            )
            response = client.models.generate_content(
                model=model,
                contents=[video_file, fix_prompt],
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_INSTRUCTION,
                    temperature=0.2,
                    response_mime_type="application/json",
                ),
            )
            raw = response.text or ""

        last_raw = raw
        try:
            data = json.loads(extract_json(raw))
        except json.JSONDecodeError as e:
            last_error = f"JSON 解析失败: {e}"
            continue

        errors = validate_analysis(data)
        if not errors:
            return data
        last_error = "\n".join(errors)

    # 三次都失败,保留原始响应供人工排查
    raise RuntimeError(
        f"Gemini 多次返回的内容无法通过校验。最后一次错误:\n{last_error}\n\n"
        f"原始响应已保存,请手动检查。",
        last_raw,
    )


# ============================================================================
# 主流程
# ============================================================================


def main() -> int:
    parser = argparse.ArgumentParser(
        description="用 Gemini 全模态模型拆解爆款短视频",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("video", type=Path, help="视频文件路径")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        required=True,
        help="分析结果 JSON 输出路径",
    )
    parser.add_argument(
        "-m",
        "--model",
        default="gemini-2.5-pro",
        help="Gemini 模型 (gemini-2.5-pro / gemini-2.5-flash)",
    )
    parser.add_argument(
        "-c",
        "--context",
        default="",
        help="补充背景信息,如品牌、视频来源、目标受众等",
    )
    parser.add_argument(
        "-v",
        "--vertical",
        default="",
        choices=["", *VERTICAL_HINTS.keys()],
        help=(
            "品类侧重,会让模型按对应品类的爆款逻辑分析。"
            "可选: " + ", ".join(VERTICAL_HINTS.keys())
        ),
    )
    args = parser.parse_args()

    args.output.parent.mkdir(parents=True, exist_ok=True)

    client = get_client()

    try:
        video_file = upload_video(client, args.video)
    except (FileNotFoundError, TimeoutError, RuntimeError) as e:
        log.error(f"视频上传失败: {e}")
        return 1

    prompt = build_analysis_prompt(
        vertical=args.vertical, extra_context=args.context
    )
    if args.vertical:
        log.info(f"使用品类侧重: {args.vertical}")

    try:
        analysis = analyze_with_retry(client, video_file, args.model, prompt)
    except RuntimeError as e:
        log.error(str(e))
        # e.args 里可能携带原始响应
        if len(e.args) > 1 and isinstance(e.args[1], str):
            raw_path = args.output.with_suffix(".raw.txt")
            raw_path.write_text(e.args[1], encoding="utf-8")
            log.error(f"原始响应已保存到: {raw_path}")
        return 1

    # 加点元数据方便排查
    analysis["_meta"] = {
        "source_video": str(args.video.resolve()),
        "model": args.model,
        "vertical": args.vertical or None,
        "context": args.context or None,
        "analyzed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }

    args.output.write_text(
        json.dumps(analysis, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    log.info(f"分析完成,共 {len(analysis.get('key_moments', []))} 个关键时刻")
    log.info(f"结果已保存: {args.output}")

    # 清理 Gemini 端的临时文件
    try:
        client.files.delete(name=video_file.name)
    except Exception:
        pass  # 删不掉也没关系,Gemini 会自己 GC

    return 0


if __name__ == "__main__":
    sys.exit(main())
