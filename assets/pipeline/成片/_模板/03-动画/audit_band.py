# -*- coding: utf-8 -*-
"""验收③：字幕带内有没有**文字**（竖屏默认 y 1300–1460）。

分工（别看串了）：
    ③ `audit_band.py`        只查「文字 × 字幕带」这一条，逐场定位、报压带像素数
    ⑥ `audit_text_band.py`   查「文字 × 整个允许框」（上沿 140 / 下沿 1290 / 左右 72–1008）
    ① `check_layout.py`      查「像素（含图形） × 圆头像 / 字幕带 / 安全区」

    也就是说：图形（色块、图表、卡片）进字幕带的锅归 ① 管；
    这里只统计 `c.text()` 画出来的字。

采样：默认 `layout.SAMPLE_FPS`（10fps，六道共用）。
      旧版固定 0.5s 一采，一次 0.35s 的弹入能整段漏掉；现在与 ①④⑥ 同口径。
      向量差：③ 只看文字框、比像素差便宜得多，但同口径才好在报告里交叉对账。

容忍度：与 ①⑥ 共用 `layout.BAND_TOLERANCE`（=0，一个像素都不许进）。
        压带像素数 > 容忍度即判失败。

用法: python audit_band.py            # 全跑
      python audit_band.py s01 S02    # 只跑匹配的（大小写不敏感）
      python audit_band.py --fps 20
"""
from __future__ import annotations

import argparse
import sys

import _paths

_paths.ensure_import_path()

import layout as L          # noqa: E402
import motion               # noqa: E402

B0, B1 = L.SUBTITLE_BAND


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("keys", nargs="*", help="只查匹配的场次（s01 / S01 / s01_xxx）")
    ap.add_argument("--fps", type=float, default=L.SAMPLE_FPS,
                    help=f"采样帧率，默认 {L.SAMPLE_FPS:g}（layout.SAMPLE_FPS，六道共用）")
    args = ap.parse_args()

    files = _paths.discover_scenes()
    if args.keys:
        files = [p for p in files if _paths.matches(p.stem, args.keys)]
    if not files:
        # 一个场景都没匹配到 ≠ 达标：旧版这里也是 return 1，保持一致
        print("[!] 没有匹配的场景文件（只认 sNN_*.py）")
        return 1

    bad = 0
    for p in files:
        mod = _paths.load_scene(p)
        dur = _paths.duration(mod)
        hits: dict[str, list] = {}
        n = max(1, int(round(dur * args.fps)))
        times = [min(dur * i / n, dur - 0.01) for i in range(n)]
        for t in times:
            with motion.text_tracking() as boxes:
                mod.frame(t)
                for b in list(boxes):
                    y0, y1 = b["box"][1], b["box"][3]
                    if not b["t"].strip():
                        continue
                    overlap = L.band_overlap(y0, y1)
                    if overlap > L.BAND_TOLERANCE:
                        rec = hits.setdefault(b["t"], [0.0, t, y0, y1])
                        rec[0] = max(rec[0], overlap)
        if not hits:
            print(f"[OK  ] {p.name:30} 字幕带内无文字（{len(times)} 帧）")
            continue
        bad += 1
        print(f"[BAD ] {p.name:30} {len(hits)} 处文字进了字幕带")
        for txt, (overlap, t, y0, y1) in sorted(hits.items(), key=lambda kv: -kv[1][0])[:8]:
            print(f"        「{txt[:16]}」 y{y0:.0f}-{y1:.0f}  压带 {overlap:.0f}px  首见 t={t:.2f}")
    print(f"\n合计 {bad} 个场景有文字进字幕带（带 {B0}-{B1}，容忍 {L.BAND_TOLERANCE}px，"
          f"采样 {args.fps:g}fps）")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
