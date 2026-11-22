# -*- coding: utf-8 -*-
"""验收④：每场动画实际占了多少画布（内容外接框 + 画布利用率 + 标题层落区）。

判据（和 `版式规范.md` / `pipeline.md` 里的数字是同一套，改这里就要改文档）：
    宽占 ≥ 80%   —— 对内容区宽 936 取比值，低于 80% 就是「还是窄版式」
    下沿 ≥ 1150  —— 低于 1150 会被读成「上面一坨、下面空了」
    标题层       —— 画在内容区上沿（L.CONTENT[1]）以上的字必须落在 L.TITLE_BAND 内

为什么外接框不能再取 min/max（会静默恒真）：
    旧实现是「与纯背景逐像素差 > 10」后取 min/max。任何铺满全屏的层
    （`K.dim()` 压暗、照片底、整屏卡片）都会让差分覆盖整幅画面，外接框直接变成全画布
    （宽 1080/936 = 115%、下沿 1920）——两道判据**恒真**，等于没查。
    现在拆成三层：
      1) 满屏层检测：某帧差分覆盖 ≥ FULLSCREEN_FRAC 画布 → 这一帧的框不可信。
         场景必须显式声明 `BG_FULLSCREEN = True`（声明后本场跳过框判据、输出 [SKIP]，
         可审计），没声明就判 FAIL —— 沉默地恒真比明确报错更糟。
      2) 分位数：框取 2% / 98% 分位而不是 min/max，抗单个游离像素、抗锯齿边缘。
      3) 顶部薄膜（`K.scrim_box()`）仍排除在「内容」之外，但标题层不再因此失明：
         另用 `motion.text_tracking()` 记下的文字框单独查 TITLE_BAND（见 title_hits）。
    一帧里差分不到 EMPTY_PX 像素 = 这帧没画东西（入场首帧本来就没有内容），只计数；
    **整场**一帧都画不出内容才算 FAIL（旧实现整场跳过 = 空场景算通过）。

采样：默认 `layout.SAMPLE_FPS`（10fps）。入场动效 0.35–0.55s，10fps 下每个入场至少 3 帧，
      能覆盖「元素一开始画在圆头像里再滑出来」这种过程。`--fps` 可覆盖，改低了请写进报告。

用法: python audit_canvas.py
      python audit_canvas.py s03 s07
      python audit_canvas.py --fps 20
"""
from __future__ import annotations

import argparse
import sys

import numpy as np

import _paths

_paths.ensure_import_path()

import layout as L          # noqa: E402
import motion               # noqa: E402
import scene_kit as K       # noqa: E402

MIN_WIDTH = 0.80
MIN_BOTTOM = 1150
CONTENT_W = 936.0
EMPTY_PX = 50            # 一帧差分像素少于此数 = 这一帧没画东西
FULLSCREEN_FRAC = 0.55   # 差分覆盖 ≥ 画布这个比例 = 有满屏层，外接框失去意义
Q = 2.0                  # 外接框取 2% / 98% 分位，不用 min/max
TITLE_TOL = 12           # 标题层允许带外扩：scene_head 故意上探 6px，入场还有 10px 位移


def sample_times(dur: float, fps: float) -> list[float]:
    """按统一采样口径取帧时刻（六道验收共用 layout.SAMPLE_FPS）。"""
    n = max(1, int(round(dur * fps)))
    return [min(dur * i / n, max(0.0, dur - 0.01)) for i in range(n)]


def content_mask(img, ref) -> np.ndarray:
    """与「同一帧纯背景」逐像素差，去掉顶部薄膜（固定的背景件，不是这一场画的）。"""
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    m = np.abs(a - ref).max(axis=2) > 10
    x0, y0, x1, y1 = K.scrim_box()
    m[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = False
    return m


def box_of(mask: np.ndarray):
    """返回 (外接框, 差分像素数, 是否满屏层)；差分太少时框为 None。"""
    ys, xs = np.nonzero(mask)
    n = int(xs.size)
    if n < EMPTY_PX:
        return None, n, False
    full = (n / mask.size) >= FULLSCREEN_FRAC
    x0, x1 = np.percentile(xs, [Q, 100 - Q])
    y0, y1 = np.percentile(ys, [Q, 100 - Q])
    return (float(x0), float(y0), float(x1), float(y1)), n, full


def title_hits(t: float, boxes) -> list[tuple]:
    """内容区上沿以上的字（= 标题层）有没有出 TITLE_BAND。

    标题层整条落在 `K.scrim_box()` 排除区里，所以像素差那条路看不见它；
    `motion.text_tracking()` 记的是真实文字框，不受满屏层/排除区影响。
    内容区里的字不归这里管（那是 ② check_text / ⑥ audit_text_band 的活）。
    """
    bad = []
    band0, band1 = L.TITLE_BAND
    for b in boxes:
        if b["a"] <= 0.06 or not b["t"].strip():
            continue
        x0, y0, x1, y1 = b["box"]
        if y0 >= L.CONTENT[1]:          # 内容区里，不归标题层
            continue
        if y1 <= 0 or y0 >= L.H:        # 完全在画布外（滑动入场的起始位置）
            continue
        if (y0 < band0 - TITLE_TOL or y1 > band1 + TITLE_TOL
                or x0 < L.CONTENT[0] - TITLE_TOL or x1 > L.CONTENT[2] + TITLE_TOL):
            bad.append((round(t, 2), b["t"], [round(v) for v in b["box"]]))
    return bad


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("keys", nargs="*", help="只查这些场次（s03 / S03 / s03_xxx）")
    ap.add_argument("--fps", type=float, default=L.SAMPLE_FPS,
                    help=f"采样帧率，默认 {L.SAMPLE_FPS:g}（layout.SAMPLE_FPS，六道共用）")
    args = ap.parse_args()

    files = _paths.discover_scenes()
    if args.keys:
        files = [p for p in files if _paths.matches(p, args.keys)]
    if not files:
        # 一个场景都没匹配到 ≠ 全部达标：旧版这里打印「0 场不达标」然后 exit 0，
        # 冒烟测试恰好断言 rc=0，于是把这条完全掩盖了。
        print("[!] 没有匹配的场景文件（只认 sNN_*.py；scenes/ 为空或命名不合规则都会走到这里）")
        return 1

    bg = np.asarray(K.canvas(0).finish().convert("RGB")).astype(np.int16)
    rows = []
    bad: list[str] = []
    skipped: list[str] = []
    errs: list[tuple] = []       # (场景, t, 异常摘要)

    for p in files:
        mod = _paths.load_scene(p)
        dur = _paths.duration(mod)
        declared = bool(getattr(mod, "BG_FULLSCREEN", False))
        x0s, y0s, x1s, y1s = [], [], [], []
        empty = fulls = 0
        t_hits: list[tuple] = []
        for t in sample_times(dur, args.fps):
            try:
                with motion.text_tracking() as boxes:
                    img = mod.frame(t)
                    t_hits += title_hits(t, list(boxes))
            except Exception as exc:            # 收集，不吞：帧渲不出来就是这一场不达标
                errs.append((p.stem, t, f"{type(exc).__name__}: {exc}"))
                continue
            ref = K.bg_ref(mod, t)
            if ref is None:
                ref = bg
            box, _n, full = box_of(content_mask(img, ref))
            if box is None:
                empty += 1
                continue
            if full:
                fulls += 1
                continue
            x0s.append(box[0]); y0s.append(box[1])
            x1s.append(box[2]); y1s.append(box[3])

        if t_hits:
            uniq = {(h[1], tuple(h[2])) for h in t_hits}
            bad.append(f"{p.stem} 标题层越界 {len(uniq)} 处")
            print(f"[BAD ] {p.stem} 标题层必须落在 TITLE_BAND y{L.TITLE_BAND[0]}-{L.TITLE_BAND[1]}：")
            for t, txt, bx in t_hits[:6]:
                print(f"       t={t:.2f}s 「{txt}」 box={bx}")

        if not x0s:
            if [e for e in errs if e[0] == p.stem]:
                continue        # 这一场是渲染异常，上面已经登记，别再说「没画出内容」
            if fulls and declared:
                skipped.append(p.stem)
                print(f"[SKIP] {p.stem} 已声明 BG_FULLSCREEN = True，"
                      f"满屏层下外接框无意义，跳过画布利用率判据"
                      f"（{fulls}/{len(sample_times(dur, args.fps))} 帧是满屏层）")
            elif fulls:
                bad.append(f"{p.stem} 有满屏层但没声明 BG_FULLSCREEN")
                print(f"[BAD ] {p.stem} 有铺满全屏的层（压暗/照片底/整屏卡片），"
                      f"外接框会等于全画布、判据恒真。二选一：\n"
                      f"       ① 场景顶部声明 BG_FULLSCREEN = True（则本场跳过框判据，可审计）；\n"
                      f"       ② 把背景提成模块级 def bg_frame(t)，K.bg_ref() 会拿它做差。")
            else:
                bad.append(f"{p.stem} 整场没画出任何内容")
                print(f"[BAD ] {p.stem} 整场没画出任何内容（{empty} 帧差分都 < {EMPTY_PX}px）"
                      f"——旧版这里会「跳过」，等于空场景算通过")
            continue

        bx0, bx1 = min(x0s), max(x1s)
        by0, by1 = min(y0s), max(y1s)
        rows.append((p.stem, bx0, bx1, by0, by1, (bx1 - bx0) / CONTENT_W, by1,
                     empty, fulls, len(x0s)))

    print(f"\n{'场景':26} {'x 范围':>13} {'y 范围':>13}  {'宽占':>5} {'下沿':>5}  {'有内容帧':>8} {'空帧':>4} {'满屏帧':>6}")
    for r in rows:
        print(f"{r[0]:26} {r[1]:5.0f}-{r[2]:5.0f} {r[3]:5.0f}-{r[4]:5.0f}  "
              f"{r[5]*100:4.0f}% {r[6]:5.0f}  {r[9]:8d} {r[7]:4d} {r[8]:6d}")

    narrow = [r[0] for r in rows if r[5] < MIN_WIDTH]
    low = [r[0] for r in rows if r[6] < MIN_BOTTOM]
    print(f"\n宽度不足 {MIN_WIDTH*100:.0f}%（还是窄版）：{len(narrow)} 场 -> {', '.join(narrow) or '无'}")
    print(f"下沿不到 {MIN_BOTTOM}（下半屏空）：{len(low)} 场 -> {', '.join(low) or '无'}")
    if skipped:
        print(f"按声明跳过（BG_FULLSCREEN）：{len(skipped)} 场 -> {', '.join(skipped)}")
    print(f"采样 {args.fps:g}fps（layout.SAMPLE_FPS={L.SAMPLE_FPS:g}）")
    if narrow:
        bad.append(f"宽度不足 {MIN_WIDTH*100:.0f}%：{', '.join(narrow)}")
    if low:
        bad.append(f"下沿不到 {MIN_BOTTOM}：{', '.join(low)}")
    if errs:
        print(f"\n[ERR ] {len(errs)} 帧渲染抛异常（没画出来的帧谈不上构图，按失败计）：")
        for stem, t, msg in errs[:6]:
            print(f"       {stem} @{t:.2f}s  {msg[:160]}")
        if len(errs) > 6:
            print(f"       ...（还有 {len(errs) - 6} 帧）")
        bad.append(f"{len({e[0] for e in errs})} 场有渲染异常（{len(errs)} 帧）")
    if bad:
        print(f"\n[FAIL] {len(bad)} 项不达标：")
        for b in bad:
            print(f"  - {b}")
        return 1
    print("\n[OK  ] 画布利用率与标题层落区全部达标")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
