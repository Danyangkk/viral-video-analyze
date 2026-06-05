#!/usr/bin/env python3
"""
compare_videos.py — 横向对比多条视频,产出对比分析报告

输入:
  - batch_summary.json (由 batch_analyze.py 产出)
  - 或 一个目录,会自动扫描里面所有 analysis.json

输出:
  - comparison.html (横向对比报告,一份)

做什么:
  1. 本地聚合:评分分布、type 频次、爆款公式并排
  2. Gemini 智能二次分析:看完所有 JSON,提炼共性 hook、共性痛点、可迁移结构
  3. 渲染成专业的横向对比 HTML

用法:
    python compare_videos.py batch_out/batch_summary.json -o batch_out/comparison.html
    python compare_videos.py --scan-dir batch_out/ -o batch_out/comparison.html

注意:这个脚本可选调用 Gemini。如果没有 API key 或加 --no-llm,会只产出本地聚合的对比,
不会有"共性洞察"那一段。
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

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
log = logging.getLogger("compare")


# 与 analyze_video.py 保持同步的 12 种 type 标签
TYPE_LABELS = {
    "hook": "钩 子", "curiosity_gap": "好奇缺口",
    "pain_point": "痛 点", "relatability": "共 鸣",
    "authority": "权 威", "social_proof": "他 证",
    "super_effect": "超级效果", "transformation": "前后对比",
    "twist": "反 转", "urgency": "紧迫感",
    "value": "干 货", "cta": "行动号召",
}


CROSS_ANALYSIS_PROMPT = """以下是对 {n} 条短视频的逐条分析结果(每条都是一个 JSON)。请基于这些数据,做一次横向对比分析。

【关键】只看每条视频本身已经被识别出来的事实,不要凭空创造新事实。

---
{summaries}
---

请按以下格式严格输出 JSON,不要写任何额外解释,不要加 markdown 代码块标记:

{{
  "common_hooks": [
    {{
      "pattern": "共性钩子套路名(8字以内,如'素颜痛点开场')",
      "examples": ["哪些视频用了"],
      "why_it_works": "为什么这套路普遍奏效(60字以内)"
    }}
  ],
  "common_pain_points": [
    {{
      "pain": "共性痛点(15字以内,如'素颜暗黄、毛孔粗大')",
      "examples": ["哪些视频用了"]
    }}
  ],
  "transferable_structures": [
    {{
      "structure": "可迁移的结构(20字以内,如'痛点-成分-对比-CTA四步法')",
      "from_video": "原视频标题",
      "transfer_to": "可以套用到的其它品类(20字以内)"
    }}
  ],
  "differentiators": [
    {{
      "video": "视频标题",
      "what_makes_it_unique": "它和其他视频的差异点(30字以内)"
    }}
  ],
  "top_takeaway": "一句话总结看完这批视频最大的发现(40字以内)",
  "risk_alerts": [
    "如果要照搬这些套路,需要警惕的风险点(20字以内)"
  ]
}}

要求:
- common_hooks 给 2-4 个最显著的
- common_pain_points 给 2-4 个
- transferable_structures 给 2-3 个
- differentiators 给所有视频,每条一个
- top_takeaway 一句话点睛
- risk_alerts 给 2-3 条
- 全部用中文,语言专业克制
"""


# ============================================================================
# 数据采集
# ============================================================================


def load_summary_or_scan(
    summary_path: Path | None,
    scan_dir: Path | None,
) -> list[dict[str, Any]]:
    """从 batch_summary.json 或 scan_dir 加载所有 analysis 数据。"""
    analyses: list[dict[str, Any]] = []

    if summary_path:
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        for v in summary.get("videos", []):
            if not v.get("ok"):
                continue
            analysis_path = Path(v["analysis_path"])
            if analysis_path.exists():
                analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
                analysis["_video_name"] = v.get("video_name", analysis_path.parent.name)
                analyses.append(analysis)
            else:
                log.warning(f"analysis.json 不存在: {analysis_path}")

    if scan_dir:
        for analysis_path in sorted(scan_dir.rglob("analysis.json")):
            try:
                analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
                analysis["_video_name"] = analysis_path.parent.name
                analyses.append(analysis)
            except Exception as e:
                log.warning(f"无法读取 {analysis_path}: {e}")

    return analyses


# ============================================================================
# 本地聚合统计
# ============================================================================


def aggregate_locally(analyses: list[dict[str, Any]]) -> dict[str, Any]:
    """纯本地统计,不需要调 LLM 也能产出的硬数据。"""

    if not analyses:
        return {}

    overall_scores = [
        a.get("viral_analysis", {}).get("overall_score", 0) for a in analyses
    ]
    hook_strengths = [
        a.get("viral_analysis", {}).get("hook_strength", 0) for a in analyses
    ]

    # type 频次
    type_counter: Counter[str] = Counter()
    for a in analyses:
        for m in a.get("key_moments", []):
            t = m.get("type")
            if t:
                type_counter[t] += 1
            st = m.get("secondary_type")
            if st:
                type_counter[st] += 0.5  # 副类型权重低一些

    # 叙事结构频次
    structure_counter: Counter[str] = Counter()
    for a in analyses:
        s = a.get("viral_analysis", {}).get("narrative_structure", "")
        if s:
            structure_counter[s] += 1

    # 平台分布
    platform_counter: Counter[str] = Counter()
    for a in analyses:
        p = a.get("video_meta", {}).get("platform_guess", "unknown")
        platform_counter[p] += 1

    # 给前端用的视频卡片数据
    videos_card = []
    for a in analyses:
        vm = a.get("video_meta", {})
        va = a.get("viral_analysis", {})
        videos_card.append({
            "video_name": a.get("_video_name", "—"),
            "title": vm.get("title", "—"),
            "duration": vm.get("duration_seconds", 0),
            "platform": vm.get("platform_guess", "—"),
            "category": vm.get("category", "—"),
            "overall_score": va.get("overall_score", 0),
            "hook_strength": va.get("hook_strength", 0),
            "viral_formula": va.get("viral_formula", "—"),
            "narrative_structure": va.get("narrative_structure", "—"),
            "moment_count": len(a.get("key_moments", [])),
        })

    return {
        "total": len(analyses),
        "avg_overall": sum(overall_scores) / len(overall_scores) if overall_scores else 0,
        "max_overall": max(overall_scores) if overall_scores else 0,
        "min_overall": min(overall_scores) if overall_scores else 0,
        "avg_hook": sum(hook_strengths) / len(hook_strengths) if hook_strengths else 0,
        "type_freq": sorted(
            [(t, n) for t, n in type_counter.items()], key=lambda x: -x[1]
        ),
        "structure_freq": sorted(
            [(s, n) for s, n in structure_counter.items()], key=lambda x: -x[1]
        ),
        "platform_freq": sorted(
            [(p, n) for p, n in platform_counter.items()], key=lambda x: -x[1]
        ),
        "videos": videos_card,
    }


# ============================================================================
# Gemini 智能聚合
# ============================================================================


def call_llm_for_cross_analysis(
    analyses: list[dict[str, Any]], model: str
) -> dict[str, Any] | None:
    """让 Gemini 看所有 JSON,提炼横向洞察。返回 None 表示跳过/失败。"""
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        log.warning("没装 google-genai,跳过智能聚合")
        return None

    api_key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")
    if not api_key:
        log.warning("没配 GOOGLE_API_KEY,跳过智能聚合(本地聚合仍然会有)")
        return None

    # 给 LLM 一个紧凑的摘要,而不是把所有 analysis.json 全塞进去
    summaries = []
    for i, a in enumerate(analyses, start=1):
        vm = a.get("video_meta", {})
        va = a.get("viral_analysis", {})
        moments_brief = [
            {
                "type": m.get("type"),
                "title": m.get("title"),
                "description": m.get("description"),
                "analysis": m.get("analysis"),
                "score": m.get("viral_score"),
            }
            for m in a.get("key_moments", [])
        ]
        summaries.append({
            "video_idx": i,
            "title": vm.get("title", "—"),
            "category": vm.get("category", "—"),
            "duration": vm.get("duration_seconds", 0),
            "overall_score": va.get("overall_score", 0),
            "narrative_structure": va.get("narrative_structure", "—"),
            "viral_formula": va.get("viral_formula", "—"),
            "replicable_patterns": va.get("replicable_patterns", []),
            "key_moments": moments_brief,
        })

    prompt = CROSS_ANALYSIS_PROMPT.format(
        n=len(analyses),
        summaries=json.dumps(summaries, ensure_ascii=False, indent=2),
    )

    log.info(f"调用 {model} 做横向洞察分析...")
    client = genai.Client(api_key=api_key)
    try:
        resp = client.models.generate_content(
            model=model,
            contents=[prompt],
            config=types.GenerateContentConfig(
                temperature=0.3,
                response_mime_type="application/json",
            ),
        )
        text = (resp.text or "").strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
            text = text.strip().rstrip("`").strip()
        data = json.loads(text)
        log.info("智能聚合完成")
        return data
    except Exception as e:
        log.error(f"智能聚合失败: {e}")
        return None


# ============================================================================
# 模板渲染
# ============================================================================


def render(template_dir: Path, data: dict[str, Any]) -> str:
    env = Environment(
        loader=FileSystemLoader(str(template_dir)),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    template = env.get_template("comparison_template.html")
    return template.render(**data)


# ============================================================================
# 主流程
# ============================================================================


def main() -> int:
    parser = argparse.ArgumentParser(
        description="横向对比多条视频,产出对比分析报告",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "summary",
        type=Path,
        nargs="?",
        default=None,
        help="batch_summary.json 路径(由 batch_analyze.py 产出)",
    )
    parser.add_argument(
        "--scan-dir",
        type=Path,
        default=None,
        help="或者:扫描目录里所有 analysis.json",
    )
    parser.add_argument(
        "-o", "--output",
        type=Path,
        required=True,
        help="HTML 对比报告输出路径",
    )
    parser.add_argument(
        "-m", "--model",
        default="gemini-2.5-pro",
        help="智能聚合用的模型",
    )
    parser.add_argument(
        "-t", "--theme",
        default="editorial",
        choices=["editorial", "reelforge-dark", "xiaohongshu"],
        help="报告主题",
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="跳过 Gemini 智能聚合,只用本地统计",
    )
    parser.add_argument(
        "--template-dir",
        type=Path,
        default=None,
        help="模板目录,默认是 ../assets",
    )
    args = parser.parse_args()

    if not args.summary and not args.scan_dir:
        sys.stderr.write("必须指定 summary 文件或 --scan-dir\n")
        return 1

    if args.template_dir is None:
        args.template_dir = Path(__file__).resolve().parent.parent / "assets"

    analyses = load_summary_or_scan(args.summary, args.scan_dir)
    if not analyses:
        log.error("没有找到任何 analysis.json")
        return 1

    log.info(f"加载了 {len(analyses)} 条视频分析")

    # 本地聚合
    local = aggregate_locally(analyses)
    log.info(f"本地统计:平均分 {local['avg_overall']:.1f},type 种类 {len(local['type_freq'])}")

    # Gemini 智能聚合
    if args.no_llm:
        log.info("--no-llm 已指定,跳过智能聚合")
        cross = None
    else:
        cross = call_llm_for_cross_analysis(analyses, args.model)

    data = {
        "local": local,
        "cross": cross,
        "type_labels": TYPE_LABELS,
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "model_used": args.model if cross else "(未使用)",
        "theme": args.theme,
    }

    html = render(args.template_dir, data)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(html, encoding="utf-8")

    log.info(f"对比报告生成完成: {args.output} ({args.output.stat().st_size/1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
