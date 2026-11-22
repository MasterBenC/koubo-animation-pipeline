# -*- coding: utf-8 -*-
"""验收⑤：时间轴自检 + 台词 vs 动画节拍 对齐审计。

> 说明：v0.4.1 之前这个脚本的 `main()` 无论如何都 `return 0`，只把「视觉事件」和
> 「台词起点」并排打印出来给人看——第五道验收实际上不会失败。现在它有真判据。

## 判据 A：时间轴自检（读 `layout.SCHEDULE` / `layout.SCENE_SLOTS`）

    - 两张表都不能为空；每行的字段不能少、必需的字符串字段不能是空串
    - 每段 `止 > 起`；`SCENE_SLOTS` 的 `dur` 必须等于 `止 - 起`（±0.01s）
    - 两张表都要按时间升序、互不重叠（重叠 = 全屏/画中画判不出来、片段会重复）
    - 每个场次槽位必须整段落在某个 `SCHEDULE` 段里
    - 场次文件的 `DURATION` 必须和槽位时长一致（渲染/合成按不同时长 = 声画不同步）
    - **发现场景文件却不在 `SCENE_SLOTS` 里 → 失败**（旧版是 `[注] 跳过`，覆盖率 0% 也报通过）

## 判据 B：台词表自检（`<项目>/02-剪辑/cues.json`，由 build_cues.py 生成）

    - 必需字段 `start` / `end` / `text` 齐全且非空，`start`/`end` 必须是数字
    - `0 ≤ start < end ≤ 节目总时长`（`SCHEDULE` 末段终点）
    - 按时间升序、前后不重叠（`end == 下一条 start` 允许，相邻不算重叠）
    - 找不到 / 空 `cues.json` 直接失败：没有台词表就无从对齐

判据之外还打印「视觉事件 × 台词」并排表（人看的，不参与判定）：
    逐帧算相邻帧变化**像素个数**，尖峰 = 动画出现了一个新东西。
    `--thresh` 的单位是变化像素个数（1080×1920 画布上），不是帧、也不是秒：
        900（默认）  只看大动作（整块内容出现/翻页）
        60           连轻动作、呼吸、死区一起看（找「画面停了 6 秒」用这个）

退出码：0 全部通过 / 1 有判据不通过 / 2 没有可审计的输入（缺 cues.json、场次表为空）

用法:
    python audit_timing.py s03 s05          # 只看这两场（大小写不敏感）
    python audit_timing.py                  # 全部场景
    python audit_timing.py s05 --fps 20 --thresh 60
    python audit_timing.py --json timing.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

import _paths

_paths.ensure_import_path()

import layout as L  # noqa: E402

CUES = _paths.HERE.parent / "02-剪辑" / "cues.json"
MAX_PRINT = 25          # 失败项最多打印这么多条，剩下的报个数
EPS = 1e-6


def load_cues():
    """返回 (cues, 错误信息)。错误信息为 None 表示文件读到了。"""
    if not CUES.exists():
        return [], (f"找不到台词表 {CUES}\n"
                    "    先跑：python 管线/scripts/build_cues.py <项目>/02-剪辑/asr_verify/words.json "
                    "-o <项目>/02-剪辑/cues.json")
    try:
        data = json.loads(CUES.read_text(encoding="utf-8-sig"))
    except Exception as exc:            # json 坏了也是「没有可审计的输入」
        return [], f"{CUES} 读不了：{exc!r}"
    if isinstance(data, dict):          # 兼容 {"cues": [...]}
        data = data.get("cues", [])
    if not isinstance(data, list):
        return [], f"{CUES} 顶层既不是数组也不是 {{\"cues\": [...]}}：{type(data).__name__}"
    return data, None


def check_cues(cues: list, program_end: float) -> list[str]:
    """判据 B：cues 结构 + 时间不越界 + 不重叠。"""
    if not cues:
        return ["cues.json 里一条台词都没有，无从对齐"]

    fails: list[str] = []
    prev_end = None
    for i, c in enumerate(cues, start=1):
        if not isinstance(c, dict):
            fails.append(f"第 {i} 条 cue 不是对象：{c!r}")
            continue
        bad_field = False
        for k in ("start", "end", "text"):
            if k not in c:
                fails.append(f"第 {i} 条 cue 缺必需字段 {k!r}：{c!r}")
                bad_field = True
            elif c[k] is None or (isinstance(c[k], str) and not c[k].strip()):
                fails.append(f"第 {i} 条 cue 的 {k!r} 是空的：{c!r}")
                bad_field = True
        if bad_field:
            continue
        try:
            start, end = float(c["start"]), float(c["end"])
        except (TypeError, ValueError):
            fails.append(f"第 {i} 条 cue 的 start/end 不是数字：{c!r}")
            continue
        if not end > start:
            fails.append(f"第 {i} 条 cue 的终点 {end} 不大于起点 {start}")
        if start < -EPS:
            fails.append(f"第 {i} 条 cue 的起点 {start} 是负数")
        if program_end > 0 and end > program_end + 0.01:
            fails.append(f"第 {i} 条 cue 结束于 {end:.2f}s，越过节目总时长 {program_end:.2f}s")
        if prev_end is not None and start < prev_end - 0.01:
            fails.append(f"第 {i} 条 cue 起点 {start:.2f}s 早于上一条终点 {prev_end:.2f}s"
                         "（乱序或重叠，字幕会盖字）")
        prev_end = end
    return fails


def check_cue_coverage(cues: list, slots: list) -> list[str]:
    """每条 cue 的起点必须落在某个场次槽位里。

    台词表和场次表对不上是很常见的翻车：换片时只改了 cues、没改 SCENE_SLOTS，
    于是台词全落在「没有动画的时段」——画面和话完全错位，而旧版这里一条都不查。
    """
    fails: list[str] = []
    ranges = [(str(r[0]), float(r[2]), float(r[3])) for r in slots
              if isinstance(r, (tuple, list)) and len(r) == 5]
    if not ranges:
        return fails
    for i, c in enumerate(cues, start=1):
        if not isinstance(c, dict):
            continue
        try:
            start = float(c["start"])
        except (KeyError, TypeError, ValueError):
            continue
        if not any(t0 - 0.01 <= start < t1 for _sid, t0, t1 in ranges):
            fails.append(f"第 {i} 条 cue 起点 {start:.2f}s 不在任何场次槽位里"
                         f"（台词落在没有动画的时段，画面会跟话错位）")
    return fails


def check_schedule(schedule: list) -> list[str]:
    """判据 A 的一半：SCHEDULE（全屏/画中画时间轴）自洽。"""
    if not schedule:
        return ["layout.SCHEDULE 是空的：全屏/画中画的时间轴没有数据"
                "（新片必须换成自己的段落表，见 layout.py 里 SCHEDULE 上方的注释）"]
    fails: list[str] = []
    prev_end = None
    for i, seg in enumerate(schedule):
        if not isinstance(seg, (tuple, list)) or len(seg) != 3:
            fails.append(f"SCHEDULE[{i}] 应该是 (起, 止, 状态)：{seg!r}")
            continue
        t0, t1, state = seg
        if str(state) not in ("full", "pip"):
            fails.append(f"SCHEDULE[{i}] 状态 {state!r} 不是 full / pip")
        if not (float(t1) > float(t0)):
            fails.append(f"SCHEDULE[{i}] 止 {t1} 不大于 起 {t0}")
        if prev_end is not None and float(t0) < prev_end - 0.01:
            fails.append(f"SCHEDULE[{i}] 起点 {t0} 落在上一段终点 {prev_end} 之前（乱序/重叠）")
        prev_end = float(t1) if prev_end is None else max(prev_end, float(t1))
    return fails


def check_slots(slots: list, schedule: list) -> list[str]:
    """判据 A 的一半：SCENE_SLOTS（场次表）自洽，且每场落在某个段落里。"""
    if not slots:
        return ["layout.SCENE_SLOTS 是空的：没有「场次 -> 起止时间」这张表就查不了节拍"
                "（新片必须换成自己的场次表）"]
    fails: list[str] = []
    prev_end = None
    for i, row in enumerate(slots):
        if not isinstance(row, (tuple, list)) or len(row) != 5:
            fails.append(f"SCENE_SLOTS[{i}] 应该是 (编号, 文件主干, 起, 止, 时长)：{row!r}")
            continue
        sid, stem, t0, t1, dur = row
        sid, stem = str(sid).strip(), str(stem).strip()
        if not sid:
            fails.append(f"SCENE_SLOTS[{i}] 的场次编号是空的：{row!r}")
        if not stem:
            fails.append(f"SCENE_SLOTS[{i}] 的文件主干是空的：{row!r}")
        t0, t1, dur = float(t0), float(t1), float(dur)
        if not t1 > t0:
            fails.append(f"{sid or f'SCENE_SLOTS[{i}]'} 的止 {t1} 不大于起 {t0}")
        if abs((t1 - t0) - dur) > 0.01:
            fails.append(f"{sid} 的时长 {dur:.2f}s 与起止 {t0:.2f}-{t1:.2f}"
                         f"（{t1 - t0:.2f}s）不一致：验收采样的帧和真正渲出来的不是同一段")
        if prev_end is not None and t0 < prev_end - 0.01:
            fails.append(f"{sid} 的起点 {t0:.2f}s 落在上一场终点 {prev_end:.2f}s 之前（乱序/重叠）")
        prev_end = t1 if prev_end is None else max(prev_end, t1)
        if schedule and not any(a - 0.01 <= t0 and t1 <= b + 0.01 for a, b, _ in schedule):
            fails.append(f"{sid} 的 {t0:.2f}-{t1:.2f}s 不在任何 SCHEDULE 段里"
                         "（compose_final 判不出该全屏还是画中画）")
    return fails


def events(mod, dur: float, fps: float, thresh: float = 900.0, gap: float = 0.28):
    """返回 [(t, 变化像素数)]，只保留显著尖峰。"""
    n = int(dur * fps)
    prev = np.asarray(mod.frame(0.0).convert("L")).astype(np.int16)
    raw = []
    for i in range(1, n + 1):
        t = i / fps
        cur = np.asarray(mod.frame(min(t, dur - 0.01)).convert("L")).astype(np.int16)
        d = int((np.abs(cur - prev) > 6).sum())
        raw.append((round(t, 3), d))
        prev = cur
    # 局部极大 + 最小间隔
    out = []
    for idx, (t, d) in enumerate(raw):
        if d < thresh:
            continue
        lo = max(0, idx - 2)
        hi = min(len(raw), idx + 3)
        if d < max(x[1] for x in raw[lo:hi]):
            continue
        if out and t - out[-1][0] < gap:
            if d > out[-1][1]:
                out[-1] = (t, d)
            continue
        out.append((t, d))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("prefix", nargs="*", help="场景 s03 / S03 / s03_xxx")
    ap.add_argument("--fps", type=float, default=L.SAMPLE_FPS,
                    help=f"采样帧率，默认 {L.SAMPLE_FPS:g}（layout.SAMPLE_FPS，六道共用）")
    ap.add_argument("--thresh", type=float, default=900.0, help="变化像素数阈值")
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    schedule, slots = L.SCHEDULE, L.SCENE_SLOTS
    fails: list[str] = []
    input_missing = False

    print(f"场次表来源：{L.SCHEDULE_SOURCE}")
    if L.SCHEDULE_SOURCE != "schedule.json":
        print("[注] 当前读的是 layout.py 里的 EP.01 样例数据；新片请写 03-动画/schedule.json"
              "（格式见 layout.py 注释），或直接改 layout.py 的两张表")

    fails += check_schedule(schedule)
    fails += check_slots(slots, schedule)

    cues, cue_err = load_cues()
    if cue_err:
        input_missing = True
        fails.append(cue_err)
    else:
        program_end = (max(float(seg[1]) for seg in schedule
                           if isinstance(seg, (tuple, list)) and len(seg) == 3)
                       if schedule else 0.0)
        fails += check_cues(cues, program_end)
        fails += check_cue_coverage(cues, slots)

    slot_by_key = {str(row[1]).lower(): (str(row[0]), str(row[1]), float(row[2]),
                                         float(row[3]), float(row[4]))
                   for row in slots if isinstance(row, (tuple, list)) and len(row) == 5}

    files = _paths.discover_scenes()
    if args.prefix:
        files = [p for p in files if _paths.matches(p.stem, args.prefix)]
    if not files:
        fails.append("没有匹配的场景文件（scenes/sNN_*.py）——没有场景就没有节拍可审")
        input_missing = True

    rows = []
    for p in files:
        key = p.stem.lower()
        if key not in slot_by_key:
            # 旧版是 [注] 跳过 + 最后 return 0：新片忘了更新场次表时覆盖率 0% 也显示通过。
            fails.append(f"{p.name} 不在 SCENE_SLOTS 里：这场的时间轴/台词没有任何验收覆盖"
                         "（先在 layout.SCENE_SLOTS 或 schedule.json 里补上）")
            continue
        sid, stem, t0, t1, dur = slot_by_key[key]
        mod = _paths.load_scene(p)
        real_dur = _paths.duration(mod)
        if abs(real_dur - dur) > 0.05:
            fails.append(f"{sid}（{p.name}）的 DURATION={real_dur:.2f}s 与场次表 {dur:.2f}s 不一致："
                         "验收采样和 build_clips/compose_final 用的不是同一段时长")
        local_cues = [
            (round(max(0.0, c["start"] - t0), 2), round(min(dur, c["end"] - t0), 2), c["text"])
            for c in cues
            if isinstance(c, dict) and isinstance(c.get("start"), (int, float))
            and isinstance(c.get("end"), (int, float))
            and c["end"] > t0 and c["start"] < t1
        ]
        ev = events(mod, dur, args.fps, args.thresh)
        rows.append(dict(scene=sid, stem=stem, dur=dur, cues=local_cues,
                         events=[[t, d] for t, d in ev]))

        print(f"\n{'=' * 74}\n{sid}  {stem}   时长 {dur:.2f}s   "
              f"台词 {len(local_cues)} 条 / 视觉事件 {len(ev)} 个")
        print(f"{'视觉事件':>10}   {'台词':<6} 内容")
        merged = [("EV", t, d) for t, d in ev] + [("CUE", c[0], c[2]) for c in local_cues]
        merged.sort(key=lambda x: (x[1], 0 if x[0] == "CUE" else 1))
        for kind, t, val in merged:
            if kind == "EV":
                print(f"{t:9.2f}s   [动效] 变化 {val}px")
            else:
                print(f"{t:9.2f}s   台词   {val}")

    if args.json:
        Path(args.json).write_text(json.dumps(rows, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
        print(f"\n已写 {args.json}")

    print(f"\n{'=' * 74}")
    if fails:
        print(f"[FAIL] 时间轴/台词表自检 {len(fails)} 项不通过：")
        for f in fails[:MAX_PRINT]:
            print(f"  - {f}")
        if len(fails) > MAX_PRINT:
            print(f"  ...（还有 {len(fails) - MAX_PRINT} 项）")
        return 2 if input_missing else 1
    print("[OK  ] 时间轴自洽、台词表不越界不重叠、全部场景都在场次表里")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
