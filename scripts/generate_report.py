#!/usr/bin/env python3
"""
generate_report.py — 把 analysis.json 渲染成一份专业的 HTML 分析报告

输入:
  - analysis.json (extract_clips 之后版本,带 _clip_file 和 _frame_file)
  - clips 目录 (包含视频片段和关键帧 jpg)

输出:
  - report.html (单文件,关键帧 base64 嵌入,视频用相对路径)

用法:
    python generate_report.py output/analysis.json output/clips \
        --output output/report.html --theme editorial
    python generate_report.py output/analysis.json output/clips \
        -o output/report.html --theme reelforge-dark
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

try:
    from jinja2 import Environment, FileSystemLoader, select_autoescape
except ImportError:
    sys.stderr.write("缺少 jinja2 包。请运行: pip install jinja2\n")
    sys.exit(1)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("report")


# ============================================================================
# 12 种 type 的中文标签 — 与 analyze_video.py 的 MOMENT_TYPES 同步
# ============================================================================

TYPE_LABELS = {
    # 抓人
    "hook":           "钩 子",
    "curiosity_gap":  "好奇缺口",
    # 代入
    "pain_point":     "痛 点",
    "relatability":   "共 鸣",
    # 背书
    "authority":      "权 威",
    "social_proof":   "他 证",
    # 效果
    "super_effect":   "超级效果",
    "transformation": "前后对比",
    # 节奏
    "twist":          "反 转",
    "urgency":        "紧迫感",
    # 价值
    "value":          "干 货",
    "cta":            "行动号召",
}

# 标签所属的色系组(用于模板里给 badge 着色)
TYPE_GROUP = {
    "hook": "g-attract", "curiosity_gap": "g-attract",
    "pain_point": "g-empathy", "relatability": "g-empathy",
    "authority": "g-credible", "social_proof": "g-credible",
    "super_effect": "g-effect", "transformation": "g-effect",
    "twist": "g-rhythm", "urgency": "g-rhythm",
    "value": "g-payoff", "cta": "g-payoff",
}

PLATFORM_LABELS = {
    "douyin": "抖音",
    "tiktok": "TikTok",
    "xiaohongshu": "小红书",
    "shipinhao": "视频号",
    "kuaishou": "快手",
    "bilibili": "B 站",
    "unknown": "未识别",
}

# 支持的主题(模板会通过 body class 切换)
VALID_THEMES = ["editorial", "reelforge-dark", "xiaohongshu"]


# ============================================================================
# 数据准备
# ============================================================================


def load_frame_as_base64(frame_path: Path) -> str:
    """读取关键帧 jpg,返回 base64 字符串(用于 inline 到 HTML)。"""
    try:
        return base64.b64encode(frame_path.read_bytes()).decode("ascii")
    except Exception as e:
        log.warning(f"关键帧读取失败 {frame_path}: {e}")
        return ""


def prepare_render_data(
    analysis: dict[str, Any],
    clips_dir: Path,
    theme: str,
) -> dict[str, Any]:
    """把 analysis.json 处理成模板需要的数据。"""
    # 顶层字段做防御性兜底,避免模板渲染时缺字段崩溃
    video_meta = analysis.get("video_meta", {}) or {}
    video_meta.setdefault("title", "未命名视频")
    video_meta.setdefault("duration_seconds", 0.0)
    video_meta.setdefault("platform_guess", "unknown")
    video_meta.setdefault("category", "—")
    video_meta.setdefault("target_audience", "—")

    viral = analysis.get("viral_analysis", {}) or {}
    viral.setdefault("overall_score", 0.0)
    viral.setdefault("hook_strength", 0.0)
    viral.setdefault("narrative_structure", "—")
    viral.setdefault("core_appeal", "—")
    viral.setdefault("viral_formula", "—")
    viral.setdefault("replicable_patterns", [])
    viral.setdefault("potential_concerns", [])  # 新增:潜在隐忧

    visual = analysis.get("visual_style", {}) or {}
    for k in ["color_palette", "shot_language", "text_overlay", "bgm_role"]:
        visual.setdefault(k, "—")

    moments = analysis.get("key_moments", []) or []
    # 给每个 moment 注入 base64 缩略图 + 色系组
    for m in moments:
        frame_file = m.get("_frame_file")
        if frame_file:
            frame_path = clips_dir / frame_file
            if frame_path.exists():
                m["_frame_b64"] = load_frame_as_base64(frame_path)
            else:
                log.warning(f"关键帧文件不存在: {frame_path}")
                m["_frame_b64"] = ""
        else:
            m["_frame_b64"] = ""
        # 色系组(让模板里 badge 配色统一)
        m["_group"] = TYPE_GROUP.get(m.get("type", ""), "g-default")
        # 兜底字段
        m.setdefault("secondary_type", "")
        m.setdefault("description", "")

    platform_key = video_meta.get("platform_guess", "unknown")
    platform_label = PLATFORM_LABELS.get(platform_key, platform_key)

    meta_info = analysis.get("_meta", {}) or {}

    return {
        "video_meta": video_meta,
        "viral_analysis": viral,
        "visual_style": visual,
        "key_moments": moments,
        "improvement_suggestions": analysis.get("improvement_suggestions", []) or [],
        "platform_label": platform_label,
        "type_labels": TYPE_LABELS,
        "type_groups": TYPE_GROUP,
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "model_used": meta_info.get("model", "—"),
        "vertical_used": meta_info.get("vertical") or "通用",
        "theme": theme,
    }


# ============================================================================
# 模板渲染
# ============================================================================


def render_report(template_dir: Path, data: dict[str, Any]) -> str:
    env = Environment(
        loader=FileSystemLoader(str(template_dir)),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    template = env.get_template("report_template.html")
    return template.render(**data)


# ============================================================================
# 主流程
# ============================================================================


def main() -> int:
    parser = argparse.ArgumentParser(
        description="把 analysis.json 渲染成 HTML 分析报告",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("analysis", type=Path, help="analysis.json 路径")
    parser.add_argument("clips_dir", type=Path, help="clips 目录(包含视频片段和关键帧)")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        required=True,
        help="HTML 报告输出路径",
    )
    parser.add_argument(
        "-t",
        "--theme",
        default="editorial",
        choices=VALID_THEMES,
        help="报告主题。editorial=研报风(默认);reelforge-dark=深色金调;xiaohongshu=小红书暖色",
    )
    parser.add_argument(
        "--template-dir",
        type=Path,
        default=None,
        help="模板目录,默认是相对 scripts 目录的 ../assets",
    )
    args = parser.parse_args()

    # 默认模板目录:relative to this script
    if args.template_dir is None:
        args.template_dir = Path(__file__).resolve().parent.parent / "assets"

    if not args.analysis.exists():
        log.error(f"analysis.json 不存在: {args.analysis}")
        return 1
    if not args.clips_dir.exists():
        log.warning(f"clips 目录不存在: {args.clips_dir} (报告里不会有缩略图和视频)")
    if not (args.template_dir / "report_template.html").exists():
        log.error(f"模板文件不存在: {args.template_dir}/report_template.html")
        return 1

    analysis = json.loads(args.analysis.read_text(encoding="utf-8"))
    data = prepare_render_data(analysis, args.clips_dir, args.theme)

    html = render_report(args.template_dir, data)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(html, encoding="utf-8")

    size_kb = args.output.stat().st_size / 1024
    log.info(f"报告生成完成: {args.output} ({size_kb:.1f} KB,主题: {args.theme})")
    log.info(f"用浏览器打开即可查看。")

    return 0


if __name__ == "__main__":
    sys.exit(main())
