# -*- coding: utf-8 -*-
"""验收②：逐帧检查「文字压文字」。

思路：`motion.text_tracking()` 打开后，每次画字都会记下（文本, 包围盒）。
把每个场景按 `layout.SAMPLE_FPS`（10fps，六道共用）跑一遍，两两比较包围盒，
相交面积超过小字框 35% 就报。

**渲染异常算失败**（v0.4.2 修）：以前 `except Exception` 只打印一行 `[ERR]` 然后
`continue`，于是「整场每一帧都抛异常」的脚本也会打出 `[OK ] 无文字重叠` 并 exit 0——
没画出来的东西当然不重叠。现在异常逐帧收集，末尾汇总报 FAIL + `return 1`，
并把真实异常摘要打出来（缺字体、坐标 NaN、素材路径错都在这里现形）。

用法：
    python check_text.py                 # 全部场景
    python check_text.py s12 S14         # 只查指定的（大小写不敏感）
    python check_text.py --fps 20 --verbose
"""
from __future__ import annotations

import argparse
import sys

import _paths

_paths.ensure_import_path()

import layout as L  # noqa: E402
import motion       # noqa: E402


def _on_canvas(b, w=1080, h=1920):
    return b[2] > 0 and b[3] > 0 and b[0] < w and b[1] < h


def area(b):
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def inter(a, b):
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    return max(0.0, x1 - x0) * max(0.0, y1 - y0)


def scan(path, fps: float, ratio: float, min_px: float):
    """返回 (合并后的重叠区间, 异常列表, 采样帧数)。"""
    mod = _paths.load_scene(path)
    dur = _paths.duration(mod)
    w, h = int(getattr(mod, "W", 1080)), int(getattr(mod, "H", 1920))
    hits = []
    errors: list[tuple[float, str]] = []
    frames = 0
    t = 0.0
    while t < dur:
        frames += 1
        with motion.text_tracking() as boxes:
            try:
                mod.frame(t)
            except Exception as exc:      # 收集，不吞：末尾汇总判失败
                errors.append((t, f"{type(exc).__name__}: {exc}"))
                t += 1.0 / fps
                continue
            boxes = [b for b in list(boxes) if b["a"] > 0.06 and b["t"].strip()]
            for i in range(len(boxes)):
                for j in range(i + 1, len(boxes)):
                    A, B = boxes[i], boxes[j]
                    ia = inter(A["box"], B["box"])
                    # 画到画布外的字（滑动入场的起始位置）本来就看不见，不算重叠
                    if not _on_canvas(A["box"], w, h) or not _on_canvas(B["box"], w, h):
                        continue
                    if ia <= 0:
                        continue
                    small = min(area(A["box"]), area(B["box"]))
                    if small <= 0:
                        continue
                    # 同一段文字被重画（阴影/描边/重复调用）：文本相同且几乎重合，跳过
                    if A["t"] == B["t"] and ia / small > 0.6:
                        continue
                    # 一个框被另一个完全包住且文本是包含关系（"1.5万亿" 与 "万亿"）
                    if A["t"] in B["t"] or B["t"] in A["t"]:
                        if ia / small > 0.75:
                            continue
                    if ia / small >= ratio and ia >= min_px:
                        hits.append((t, A, B, ia / small))
        t += 1.0 / fps

    # 同一对文字连续出现，合并成一个区间
    merged = []
    for t, A, B, r in hits:
        key = (A["t"], B["t"])
        if merged and merged[-1]["key"] == key and t - merged[-1]["t1"] <= 1.2 / fps + 1e-6:
            merged[-1]["t1"] = t
            merged[-1]["r"] = max(merged[-1]["r"], r)
        else:
            merged.append({"key": key, "t0": t, "t1": t, "r": r,
                           "a": A["box"], "b": B["box"]})
    return merged, errors, frames


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("scenes", nargs="*", help="场景（s12 / S12 / scenes/s12_x.py 都行）")
    ap.add_argument("--fps", type=float, default=L.SAMPLE_FPS,
                    help=f"采样帧率，默认 {L.SAMPLE_FPS:g}（layout.SAMPLE_FPS，六道共用）")
    ap.add_argument("--ratio", type=float, default=0.35)
    ap.add_argument("--min-px", type=float, default=900)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    files = _paths.discover_scenes()
    if args.scenes:
        files = [p for p in files if _paths.matches(p, args.scenes)]
    if not files:
        print("[!] 没有匹配的场景文件（只认 sNN_*.py）")
        return 1

    total = 0
    err_total = 0
    for path in files:
        hits, errors, frames = scan(path, args.fps, args.ratio, args.min_px)
        if errors:
            err_total += len(errors)
            print(f"[ERR] {path.stem:24s} {len(errors)}/{frames} 帧渲染抛异常"
                  f"（没画出来的帧谈不上重叠，按失败计）")
            for t, msg in errors[:5]:
                print(f"      @{t:6.2f}s  {msg[:160]}")
            if len(errors) > 5:
                print(f"      ...（还有 {len(errors) - 5} 帧，首个异常已经足够定位）")
        if not hits:
            tag = "[!! ]" if errors else "[OK ]"
            print(f"{tag} {path.stem:24s} 无文字重叠" + ("（但有渲染异常，见上）" if errors else ""))
            continue
        total += len(hits)
        print(f"[!! ] {path.stem:24s} {len(hits)} 处")
        for h in hits:
            a, b = h["key"]
            print(f"      {h['t0']:6.2f}-{h['t1']:6.2f}s  重叠{h['r']*100:3.0f}%  "
                  f"「{a}」x{h['a'][0]:.0f}-{h['a'][2]:.0f} y{h['a'][1]:.0f}-{h['a'][3]:.0f}  ×  "
                  f"「{b}」x{h['b'][0]:.0f}-{h['b'][2]:.0f} y{h['b'][1]:.0f}-{h['b'][3]:.0f}")
    print(f"\n合计 {total} 处重叠、{err_total} 帧渲染异常"
          f"（采样 {args.fps:g}fps，layout.SAMPLE_FPS={L.SAMPLE_FPS:g}）")
    if err_total or total:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
