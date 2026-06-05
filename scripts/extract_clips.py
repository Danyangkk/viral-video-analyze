#!/usr/bin/env python3
"""
extract_clips.py — 根据 analysis.json 用 FFmpeg 切出关键片段和关键帧

输入:
  - 原始视频文件
  - analysis.json (由 analyze_video.py 产出)

输出:
  - <output_dir>/clips/<index>_<type>_<title>.mp4   # 视频片段
  - <output_dir>/clips/<index>_<type>_<title>.jpg   # 关键帧缩略图

用法:
    python extract_clips.py video.mp4 analysis.json --output-dir output/
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("extract")


# ============================================================================
# 工具函数
# ============================================================================


def check_ffmpeg() -> None:
    """确保 ffmpeg 命令可用。"""
    if shutil.which("ffmpeg") is None:
        sys.stderr.write(
            "找不到 ffmpeg 命令。请先安装:\n"
            "  macOS:   brew install ffmpeg\n"
            "  Ubuntu:  sudo apt install ffmpeg\n"
            "  Windows: https://ffmpeg.org/download.html\n"
        )
        sys.exit(2)


def timestamp_to_seconds(ts: str) -> float:
    """把 HH:MM:SS 或 HH:MM:SS.f 转成秒。"""
    parts = ts.strip().split(":")
    if len(parts) != 3:
        raise ValueError(f"时间戳格式错误,应为 HH:MM:SS: {ts}")
    h, m, s = parts
    return int(h) * 3600 + int(m) * 60 + float(s)


def slugify(text: str, max_len: int = 24) -> str:
    """把任意字符串变成文件名安全的 slug,保留中文。"""
    # 去掉文件系统不友好的字符
    text = re.sub(r'[\\/:*?"<>|\s]+', "_", text.strip())
    # 截断
    if len(text) > max_len:
        text = text[:max_len]
    return text or "untitled"


def run_ffmpeg(args: list[str], description: str) -> bool:
    """跑 ffmpeg,失败时打印错误并返回 False(不中断整个流程)。"""
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            log.error(f"{description} 失败:\n{result.stderr[-500:]}")
            return False
        return True
    except Exception as e:
        log.error(f"{description} 调用异常: {e}")
        return False


# ============================================================================
# 切片逻辑
# ============================================================================


def extract_one(
    video_path: Path,
    output_dir: Path,
    index: int,
    moment: dict[str, Any],
) -> tuple[Path | None, Path | None]:
    """切出一个片段 + 提取它的关键帧。返回 (clip_path, frame_path),失败的项为 None。"""
    try:
        start_sec = timestamp_to_seconds(moment["start_time"])
        end_sec = timestamp_to_seconds(moment["end_time"])
    except (ValueError, KeyError) as e:
        log.warning(f"跳过 moment[{index}],时间戳异常: {e}")
        return None, None

    if end_sec <= start_sec:
        log.warning(
            f"跳过 moment[{index}],结束时间 <= 开始时间 "
            f"({moment['start_time']} -> {moment['end_time']})"
        )
        return None, None

    duration = end_sec - start_sec
    if duration > 30:
        log.warning(
            f"moment[{index}] 时长 {duration:.1f}s 偏长,可能模型时间戳有误,仍继续切"
        )

    type_slug = slugify(moment.get("type", "unknown"), 16)
    title_slug = slugify(moment.get("title", "untitled"), 16)
    base_name = f"{index:02d}_{type_slug}_{title_slug}"

    clip_path = output_dir / f"{base_name}.mp4"
    frame_path = output_dir / f"{base_name}.jpg"

    # ---- 切视频片段 ----
    # -ss 放 -i 前面用 input seeking,速度最快;
    # 短视频通常关键帧密度足够,误差可接受
    # 不强制 -c copy:有些手机视频用 -c copy 切出来播放有问题,重编码更稳
    log.info(f"切片 [{index}] {moment.get('title', '?')} ({start_sec:.2f}s -> {end_sec:.2f}s)")
    clip_ok = run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-ss",
            f"{start_sec:.3f}",
            "-i",
            str(video_path),
            "-t",
            f"{duration:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "23",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",  # 让 HTML 里能边下边播
            str(clip_path),
        ],
        f"切片 {base_name}",
    )

    # ---- 提取片段中点的关键帧 ----
    mid_sec = start_sec + duration / 2
    log.info(f"   关键帧 @ {mid_sec:.2f}s")
    frame_ok = run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-ss",
            f"{mid_sec:.3f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-q:v",
            "3",  # 1-31,数字越小质量越高
            "-vf",
            "scale=720:-2",  # 缩到 720p 宽,够清晰但不会太大
            str(frame_path),
        ],
        f"关键帧 {base_name}",
    )

    return (
        clip_path if clip_ok and clip_path.exists() else None,
        frame_path if frame_ok and frame_path.exists() else None,
    )


# ============================================================================
# 主流程
# ============================================================================


def main() -> int:
    parser = argparse.ArgumentParser(
        description="根据 analysis.json 用 FFmpeg 切出关键片段",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("video", type=Path, help="原始视频文件路径")
    parser.add_argument("analysis", type=Path, help="analysis.json 路径")
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="输出目录,片段和关键帧会放在 <output-dir>/clips/ 下",
    )
    args = parser.parse_args()

    check_ffmpeg()

    if not args.video.exists():
        log.error(f"视频文件不存在: {args.video}")
        return 1
    if not args.analysis.exists():
        log.error(f"分析 JSON 不存在: {args.analysis}")
        return 1

    analysis = json.loads(args.analysis.read_text(encoding="utf-8"))
    moments = analysis.get("key_moments", [])
    if not moments:
        log.error("analysis.json 里没有 key_moments,无法切片")
        return 1

    clips_dir = args.output_dir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    log.info(f"准备切出 {len(moments)} 个片段 → {clips_dir}")

    # 把切出来的路径回写到 analysis,方便后续 generate_report 用相对路径
    success_count = 0
    for i, moment in enumerate(moments, start=1):
        clip_path, frame_path = extract_one(args.video, clips_dir, i, moment)
        if clip_path:
            moment["_clip_file"] = clip_path.name  # 相对 clips/ 的文件名
            success_count += 1
        if frame_path:
            moment["_frame_file"] = frame_path.name

    # 把带 _clip_file/_frame_file 的 analysis 回写
    args.analysis.write_text(
        json.dumps(analysis, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    log.info(f"切片完成: {success_count}/{len(moments)} 个片段成功")
    if success_count == 0:
        log.error("一个片段也没切出来,请检查视频文件和时间戳")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
