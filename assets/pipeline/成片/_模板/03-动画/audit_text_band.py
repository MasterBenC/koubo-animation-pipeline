# -*- coding: utf-8 -*-
"""验收⑥：文字落区（画面里的字只许待在允许框里）。

为什么需要它：字幕带（竖屏默认 y 1300–1460）是用户后期自己烧字幕的地方，
画面里任何一个字进去都会被盖住；而标题层又贴着内容区上沿，改个字号就顶出去了。
① check_layout 查图形/卡片越界、③ audit_band 只查字幕带、② check_text 查"字压字"，
都不查"字有没有出上下左右四条边"——这道补的就是它。

原理：`motion.text_tracking()` 打开后，每次 `c.text()` 都会把（文本, 包围盒）
记进 `motion.TEXT_BOXES`；逐场按 fps 采样跑 `frame(t)`，把所有 alpha > 0.05 的
文字框跟允许框比一次。

允许框（默认取 layout.py，改版式只改 layout，这里自动跟着变）：
    x  L.CONTENT[0] .. L.CONTENT[2]     默认 72 .. 1008
    y  L.SAFE["top"] .. min(L.CONTENT[3], L.band_limit())   默认 140 .. 1290

下沿为什么取 min：字幕带的下沿口径**只有一处真源** `layout.BAND_TOLERANCE`
（① check_layout 和本道共用）。现在 CONTENT[3]=1290 比带上沿 1300 更严，
所以 min 取的是 1290；哪天有人把内容区下沿放到字幕带里，这条会自动收紧到带沿。

区间合并（v0.4.2 加）：
    同一段文字连续几帧都越界，旧版**每帧算一处**，一次 12.5s 的越界能报成 126 处，
    数字一大反而没人看。现在按「同一段文字、相邻帧（≤1.2/fps）」合并成一个区间，
    报区间起止 + 峰值。

命令行放宽容忍框会留痕（v0.4.2 加）：
    `--top/--bottom/--left/--right` 仍然可用，但只要比 layout 的默认值宽松，
    就会在前面打一行 `[!] 允许框被放宽` 并把放宽项写进末尾结论——
    以前这些参数悄无声息地把判据改松，报告上看不出来。

用法:
    python audit_text_band.py                 # 全部场景
    python audit_text_band.py s03 s07         # 只查指定场次（大小写不敏感）
    python audit_text_band.py --fps 20        # 采密一点（默认 layout.SAMPLE_FPS）
"""
from __future__ import annotations

import argparse
import sys

import _paths

_paths.ensure_import_path()

import layout as L          # noqa: E402
import motion               # noqa: E402


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("only", nargs="*", help="只查这些场次（s03 / S03 / s03_xxx）")
    ap.add_argument("--fps", type=float, default=L.SAMPLE_FPS,
                    help=f"采样帧率，默认 {L.SAMPLE_FPS:g}（layout.SAMPLE_FPS，六道共用）")
    ap.add_argument("--top", type=int, default=L.SAFE["top"])
    ap.add_argument("--bottom", type=int, default=min(L.CONTENT[3], L.band_limit()))
    ap.add_argument("--left", type=int, default=L.CONTENT[0])
    ap.add_argument("--right", type=int, default=L.CONTENT[2])
    a = ap.parse_args(argv[1:])

    # 留痕：命令行把允许框改松了没有
    loosened = []
    if a.top < L.SAFE["top"]:
        loosened.append(f"上沿 {a.top} < {L.SAFE['top']}")
    if a.bottom > min(L.CONTENT[3], L.band_limit()):
        loosened.append(f"下沿 {a.bottom} > {min(L.CONTENT[3], L.band_limit())}")
    if a.left < L.CONTENT[0]:
        loosened.append(f"左沿 {a.left} < {L.CONTENT[0]}")
    if a.right > L.CONTENT[2]:
        loosened.append(f"右沿 {a.right} > {L.CONTENT[2]}")
    if loosened:
        print(f"[!] 允许框被放宽：{'；'.join(loosened)}——本次结果不代表版式达标，"
              f"报告里必须写清用了什么参数")

    files = _paths.discover_scenes()
    if a.only:
        files = [p for p in files if _paths.matches(p, a.only)]
    if not files:
        print("[!] 没有匹配的场景文件（只认 sNN_*.py）")
        return 1

    bad = 0
    for p in files:
        mod = _paths.load_scene(p)
        dur = _paths.duration(mod)
        n = max(1, int(round(dur * a.fps)))
        raw = []       # (t, 文本, 框)
        for i in range(n):
            t = min(dur * i / n, max(0.0, dur - 0.01))
            with motion.text_tracking() as boxes:
                mod.frame(t)
                for box in list(boxes):
                    if box["a"] <= 0.05 or not box["t"].strip():
                        continue
                    x0, y0, x1, y1 = box["box"]
                    if y0 < a.top or y1 > a.bottom or x0 < a.left or x1 > a.right:
                        raw.append((t, box["t"], [round(v) for v in box["box"]]))

        merged = []    # 同一段文字连续越界 -> 一个区间
        step = 1.0 / a.fps
        for t, txt, bx in raw:
            if merged and merged[-1]["t"] == txt and t - merged[-1]["t1"] <= 1.2 * step + 1e-6:
                merged[-1]["t1"] = t
            else:
                merged.append({"t": txt, "t0": t, "t1": t, "box": bx})
        if merged:
            bad += len(merged)
            print(f"[!! ] {p.stem}: {len(merged)} 处越界（{len(raw)}/{n} 帧）")
            for m in merged[:4]:
                print(f"       t={m['t0']:.2f}-{m['t1']:.2f}s 「{m['t']}」 box={m['box']}")
        else:
            print(f"[OK ] {p.stem}")

    print(f"\n越界合计 {bad} 处"
          f"（允许区 y {a.top}-{a.bottom} / x {a.left}-{a.right}，"
          f"字幕带 {L.SUBTITLE_BAND[0]}-{L.SUBTITLE_BAND[1]} 不进、容忍 {L.BAND_TOLERANCE}px；"
          f"采样 {a.fps:g}fps）")
    if loosened:
        print(f"[!] 注意：允许框被命令行放宽（{'；'.join(loosened)}），不算达标证据")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
