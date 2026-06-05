#!/usr/bin/env python3
"""
run_pipeline.py — 一站式跑完整条爆款视频分析流水线

依次执行:
  1. analyze_video.py  — Gemini 分析,产出 analysis.json
  2. extract_clips.py  — FFmpeg 切片,产出 clips/
  3. generate_report.py — Jinja2 渲染,产出 report.html

所有产物落在同一个 output 目录下,完整日志写到 output/pipeline.log。

用法:
    python run_pipeline.py video.mp4 --output-dir output/
    python run_pipeline.py video.mp4 -o output/ --context "护肤品种草视频" --model gemini-2.5-pro
"""

from __future__ import annotations

import argparse
import logging
import subprocess
import sys
import time
from pathlib import Path

# 计算脚本所在目录,定位同级的子脚本
SCRIPT_DIR = Path(__file__).resolve().parent


def setup_logging(log_file: Path) -> logging.Logger:
    """同时把日志写到 stdout 和 log_file。"""
    logger = logging.getLogger("pipeline")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S"
    )

    # 标准输出
    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.setFormatter(fmt)
    logger.addHandler(stdout_handler)

    # 文件
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)

    return logger


def run_step(
    log: logging.Logger,
    name: str,
    script: str,
    cli_args: list[str],
) -> bool:
    """跑一个子脚本,返回成功与否。stdout/stderr 实时透传到主日志。"""
    script_path = SCRIPT_DIR / script
    cmd = [sys.executable, str(script_path), *cli_args]

    log.info("=" * 68)
    log.info(f"▶ {name}")
    log.info(f"   {' '.join(cmd[:4])} ...")
    log.info("=" * 68)

    start = time.time()
    try:
        # 不捕获,让子脚本的日志直接显示在终端;同时 file handler 不会接到子脚本的输出,
        # 这是一个折中:用户能实时看到进度,但 pipeline.log 里只有我们自己的记录。
        # 若想把子脚本输出也写入文件,可以改用 subprocess.PIPE + tee。
        result = subprocess.run(cmd, check=False)
        elapsed = time.time() - start
        if result.returncode == 0:
            log.info(f"✓ {name} 完成,耗时 {elapsed:.1f}s")
            return True
        else:
            log.error(f"✗ {name} 失败,退出码 {result.returncode},耗时 {elapsed:.1f}s")
            return False
    except KeyboardInterrupt:
        log.warning(f"用户中断了 {name}")
        return False
    except Exception as e:
        log.error(f"✗ {name} 抛出异常: {e}")
        return False


def main() -> int:
    parser = argparse.ArgumentParser(
        description="一站式跑爆款视频分析流水线 (Gemini 分析 → FFmpeg 切片 → HTML 报告)",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("video", type=Path, help="视频文件路径")
    parser.add_argument(
        "-o",
        "--output-dir",
        type=Path,
        required=True,
        help="输出目录,所有产物会落在这里",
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
        help="补充背景信息,如 '这是一条护肤品种草视频'",
    )
    parser.add_argument(
        "-v",
        "--vertical",
        default="",
        choices=["", "beauty", "food", "knowledge", "ecommerce", "emotional", "tech", "fashion"],
        help="品类侧重(让 Gemini 按对应品类的爆款逻辑分析)",
    )
    parser.add_argument(
        "-t",
        "--theme",
        default="editorial",
        choices=["editorial", "reelforge-dark", "xiaohongshu"],
        help="HTML 报告主题",
    )
    parser.add_argument(
        "--skip-analyze",
        action="store_true",
        help="跳过分析步骤(已有 analysis.json 时使用)",
    )
    parser.add_argument(
        "--skip-clips",
        action="store_true",
        help="跳过切片步骤(只生成报告)",
    )
    args = parser.parse_args()

    if not args.video.exists():
        sys.stderr.write(f"视频文件不存在: {args.video}\n")
        return 1

    args.output_dir.mkdir(parents=True, exist_ok=True)
    analysis_path = args.output_dir / "analysis.json"
    clips_dir = args.output_dir / "clips"
    report_path = args.output_dir / "report.html"
    log_path = args.output_dir / "pipeline.log"

    log = setup_logging(log_path)
    pipeline_start = time.time()

    log.info(f"输入视频: {args.video}")
    log.info(f"输出目录: {args.output_dir.resolve()}")
    log.info(f"模型: {args.model}")
    if args.context:
        log.info(f"背景信息: {args.context}")

    # ---- Step 1: 分析 ----
    if args.skip_analyze and analysis_path.exists():
        log.info(f"跳过分析步骤,使用已有: {analysis_path}")
    else:
        analyze_args = [
            str(args.video),
            "-o",
            str(analysis_path),
            "-m",
            args.model,
        ]
        if args.context:
            analyze_args.extend(["-c", args.context])
        if args.vertical:
            analyze_args.extend(["-v", args.vertical])
        if not run_step(log, "STEP 1/3 — Gemini 视频分析", "analyze_video.py", analyze_args):
            log.error("分析步骤失败,流水线中止")
            return 1

    # ---- Step 2: 切片 ----
    if args.skip_clips:
        log.info("跳过切片步骤(--skip-clips)")
    else:
        clip_args = [
            str(args.video),
            str(analysis_path),
            "--output-dir",
            str(args.output_dir),
        ]
        if not run_step(log, "STEP 2/3 — FFmpeg 切出关键片段", "extract_clips.py", clip_args):
            log.warning("切片步骤失败,但仍尝试生成报告(只有文字,没有视频)")

    # ---- Step 3: 报告 ----
    report_args = [
        str(analysis_path),
        str(clips_dir),
        "-o",
        str(report_path),
        "--theme",
        args.theme,
    ]
    if not run_step(log, "STEP 3/3 — 渲染 HTML 报告", "generate_report.py", report_args):
        log.error("报告生成失败")
        return 1

    total = time.time() - pipeline_start
    log.info("=" * 68)
    log.info(f"✓ 全部完成,总耗时 {total:.1f}s")
    log.info(f"   报告: {report_path.resolve()}")
    log.info(f"   分析数据: {analysis_path.resolve()}")
    log.info(f"   片段目录: {clips_dir.resolve()}")
    log.info("=" * 68)
    log.info("用浏览器打开 report.html 即可查看完整报告。")

    return 0


if __name__ == "__main__":
    sys.exit(main())
