#!/usr/bin/env python3
"""
batch_analyze.py — 批量跑多条视频的分析 + 切片

适用场景:
  - 竞品横评(同品类下 N 条视频集中拆解)
  - 自家账号复盘(把过去 N 天的视频集中分析)
  - 标杆库建设(把行业 Top 100 视频建成可检索的语料库)

两种输入方式:
  1. 目录:扫描目录里所有 .mp4/.mov/.webm/.avi
  2. CSV:每行一个视频 (path,context,vertical),后两列可选

用法:
    # 扫描目录
    python batch_analyze.py --input-dir ./videos/ --output-dir ./batch_out/

    # 用 CSV 清单(支持指定每个视频的 context 和 vertical)
    python batch_analyze.py --input-csv competitors.csv --output-dir ./batch_out/

    # 默认全部用 beauty 品类
    python batch_analyze.py --input-dir ./videos/ -o ./batch_out/ --vertical beauty

输出结构:
    batch_out/
    ├── batch_summary.json     # 所有视频的元信息汇总,供 compare_videos.py 使用
    ├── batch.log              # 完整日志
    ├── video_0001/
    │   ├── analysis.json
    │   ├── clips/
    │   └── report.html
    ├── video_0002/
    │   └── ...
    └── ...

设计:每条视频独立目录,失败的视频不会拖累其他视频。
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".avi", ".mkv", ".m4v"}


def setup_logging(log_file: Path) -> logging.Logger:
    logger = logging.getLogger("batch")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S"
    )
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(sh)
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)
    return logger


def slugify(name: str, idx: int) -> str:
    """生成稳定的视频目录名: video_0001_xxx。"""
    base = re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fff]+", "_", Path(name).stem)[:30]
    return f"video_{idx:04d}_{base}".rstrip("_")


def collect_inputs(
    input_dir: Path | None,
    input_csv: Path | None,
    default_vertical: str,
    default_context: str,
) -> list[dict[str, Any]]:
    """
    返回一个列表,每个元素是 {path, vertical, context}。
    """
    items: list[dict[str, Any]] = []

    if input_csv:
        with input_csv.open("r", encoding="utf-8-sig") as f:
            reader = csv.reader(f)
            for row in reader:
                if not row or row[0].startswith("#"):
                    continue
                path = Path(row[0].strip())
                context = row[1].strip() if len(row) > 1 else default_context
                vertical = row[2].strip() if len(row) > 2 else default_vertical
                items.append({
                    "path": path,
                    "vertical": vertical,
                    "context": context,
                })

    if input_dir:
        for p in sorted(input_dir.iterdir()):
            if p.is_file() and p.suffix.lower() in VIDEO_EXTS:
                items.append({
                    "path": p,
                    "vertical": default_vertical,
                    "context": default_context,
                })

    return items


def run_pipeline_for_video(
    log: logging.Logger,
    video_path: Path,
    output_dir: Path,
    model: str,
    vertical: str,
    context: str,
    theme: str,
    skip_clips: bool,
) -> dict[str, Any]:
    """对单个视频跑完整流水线,返回结果摘要。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    analysis_path = output_dir / "analysis.json"
    report_path = output_dir / "report.html"

    result = {
        "video": str(video_path),
        "video_name": video_path.name,
        "output_dir": str(output_dir),
        "analysis_path": str(analysis_path),
        "report_path": str(report_path),
        "ok": False,
        "error": None,
        "elapsed_sec": 0.0,
    }

    start = time.time()

    # Step 1: 分析
    analyze_cmd = [
        sys.executable,
        str(SCRIPT_DIR / "analyze_video.py"),
        str(video_path),
        "-o", str(analysis_path),
        "-m", model,
    ]
    if vertical:
        analyze_cmd.extend(["-v", vertical])
    if context:
        analyze_cmd.extend(["-c", context])

    log.info(f"  ▸ 分析 {video_path.name} (vertical={vertical or 'none'})")
    r = subprocess.run(analyze_cmd, check=False)
    if r.returncode != 0:
        result["error"] = "analyze_video.py 失败"
        result["elapsed_sec"] = time.time() - start
        return result

    # Step 2: 切片(失败不影响最终的报告渲染,只是没有视频片段)
    if not skip_clips:
        clip_cmd = [
            sys.executable,
            str(SCRIPT_DIR / "extract_clips.py"),
            str(video_path),
            str(analysis_path),
            "--output-dir", str(output_dir),
        ]
        log.info(f"  ▸ 切片 {video_path.name}")
        r = subprocess.run(clip_cmd, check=False)
        if r.returncode != 0:
            log.warning(f"  ⚠ 切片失败,但继续生成报告")

    # Step 3: 报告
    report_cmd = [
        sys.executable,
        str(SCRIPT_DIR / "generate_report.py"),
        str(analysis_path),
        str(output_dir / "clips"),
        "-o", str(report_path),
        "--theme", theme,
    ]
    log.info(f"  ▸ 渲染 {video_path.name}")
    r = subprocess.run(report_cmd, check=False)
    if r.returncode != 0:
        result["error"] = "generate_report.py 失败"
        result["elapsed_sec"] = time.time() - start
        return result

    result["ok"] = True
    result["elapsed_sec"] = time.time() - start
    return result


def build_summary(
    results: list[dict[str, Any]],
    output_dir: Path,
) -> dict[str, Any]:
    """汇总所有视频的关键信息,供 compare_videos.py 直接使用。"""
    videos = []
    for r in results:
        if not r["ok"]:
            videos.append({
                "ok": False,
                "video_name": r["video_name"],
                "error": r["error"],
            })
            continue
        try:
            analysis = json.loads(Path(r["analysis_path"]).read_text(encoding="utf-8"))
            videos.append({
                "ok": True,
                "video_name": r["video_name"],
                "output_dir": r["output_dir"],
                "analysis_path": r["analysis_path"],
                "report_path": r["report_path"],
                "title": analysis.get("video_meta", {}).get("title", "—"),
                "duration": analysis.get("video_meta", {}).get("duration_seconds", 0),
                "category": analysis.get("video_meta", {}).get("category", "—"),
                "platform": analysis.get("video_meta", {}).get("platform_guess", "—"),
                "overall_score": analysis.get("viral_analysis", {}).get("overall_score", 0),
                "hook_strength": analysis.get("viral_analysis", {}).get("hook_strength", 0),
                "viral_formula": analysis.get("viral_analysis", {}).get("viral_formula", "—"),
                "narrative_structure": analysis.get("viral_analysis", {}).get("narrative_structure", "—"),
                "key_moment_types": [
                    m.get("type") for m in analysis.get("key_moments", []) if m.get("type")
                ],
            })
        except Exception as e:
            videos.append({
                "ok": False,
                "video_name": r["video_name"],
                "error": f"无法解析 analysis.json: {e}",
            })

    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total": len(results),
        "succeeded": sum(1 for r in results if r["ok"]),
        "failed": sum(1 for r in results if not r["ok"]),
        "total_elapsed_sec": sum(r["elapsed_sec"] for r in results),
        "videos": videos,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="批量跑爆款视频分析流水线",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=None,
        help="输入目录,会扫描里面的 mp4/mov/webm/avi/mkv",
    )
    parser.add_argument(
        "--input-csv",
        type=Path,
        default=None,
        help="输入 CSV 清单,每行: path,context,vertical (后两列可选)",
    )
    parser.add_argument(
        "-o", "--output-dir",
        type=Path,
        required=True,
        help="输出根目录,每个视频会有独立子目录",
    )
    parser.add_argument(
        "-m", "--model",
        default="gemini-2.5-pro",
        help="Gemini 模型",
    )
    parser.add_argument(
        "-v", "--vertical",
        default="",
        help="默认品类侧重(CSV 里的覆盖此值)",
    )
    parser.add_argument(
        "-c", "--context",
        default="",
        help="默认背景信息(CSV 里的覆盖此值)",
    )
    parser.add_argument(
        "-t", "--theme",
        default="editorial",
        choices=["editorial", "reelforge-dark", "xiaohongshu"],
        help="HTML 报告主题",
    )
    parser.add_argument(
        "--skip-clips",
        action="store_true",
        help="跳过切片步骤(只跑分析 + 报告,速度更快)",
    )
    parser.add_argument(
        "--continue-on-error",
        action="store_true",
        default=True,
        help="单条视频失败时继续处理其他视频(默认开启)",
    )
    args = parser.parse_args()

    if not args.input_dir and not args.input_csv:
        sys.stderr.write("必须指定 --input-dir 或 --input-csv 之一\n")
        return 1

    args.output_dir.mkdir(parents=True, exist_ok=True)
    log = setup_logging(args.output_dir / "batch.log")

    items = collect_inputs(
        args.input_dir, args.input_csv, args.vertical, args.context
    )

    if not items:
        log.error("没有找到任何视频")
        return 1

    log.info("=" * 68)
    log.info(f"批量分析:共 {len(items)} 条视频")
    log.info(f"输出目录: {args.output_dir.resolve()}")
    log.info(f"模型: {args.model} · 主题: {args.theme}")
    log.info("=" * 68)

    results: list[dict[str, Any]] = []
    batch_start = time.time()

    for idx, item in enumerate(items, start=1):
        video_path: Path = item["path"]
        if not video_path.exists():
            log.error(f"[{idx}/{len(items)}] 文件不存在: {video_path}")
            results.append({
                "video": str(video_path),
                "video_name": video_path.name,
                "ok": False,
                "error": "文件不存在",
                "elapsed_sec": 0.0,
            })
            continue

        sub_dir = args.output_dir / slugify(video_path.name, idx)
        log.info("")
        log.info(f"▶ [{idx}/{len(items)}] {video_path.name}")
        log.info(f"   → {sub_dir.name}")

        result = run_pipeline_for_video(
            log,
            video_path=video_path,
            output_dir=sub_dir,
            model=args.model,
            vertical=item["vertical"],
            context=item["context"],
            theme=args.theme,
            skip_clips=args.skip_clips,
        )

        if result["ok"]:
            log.info(f"  ✓ 完成,耗时 {result['elapsed_sec']:.1f}s")
        else:
            log.error(f"  ✗ 失败: {result['error']}")
            if not args.continue_on_error:
                log.error("--continue-on-error=False,中止后续视频")
                results.append(result)
                break

        results.append(result)

    # 写汇总
    summary = build_summary(results, args.output_dir)
    summary_path = args.output_dir / "batch_summary.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    total = time.time() - batch_start
    log.info("")
    log.info("=" * 68)
    log.info(f"批量完成: {summary['succeeded']}/{summary['total']} 成功,总耗时 {total:.1f}s")
    log.info(f"汇总文件: {summary_path}")
    log.info("=" * 68)
    log.info("")
    log.info("下一步: 跑 compare_videos.py 生成横向对比报告:")
    log.info(f"  python compare_videos.py {summary_path} -o {args.output_dir}/comparison.html")

    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
