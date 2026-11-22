# -*- coding: utf-8 -*-
"""版式：按 (方向, 画中画模式) 取一整套坐标。唯一真源。

所有坐标都是「成片像素」。渲染、合成、验收全部引这里，改一处全对。

## 四种模式

    portrait / corner   竖屏 9:16 + 右下角圆头像        默认，口播-01 用这个（已验证）
    portrait / cut      竖屏 9:16 + 人与动画互切        几何已定，状态机待实现
    landscape / corner  横屏 16:9 + 右下角卡片          等模板
    landscape / cut     横屏 16:9 + 人与动画互切        等模板

切换：环境变量 `LAYOUT_PROFILE="portrait/cut"`，或 `layout.activate("portrait/cut")`。

> 默认值必须和重构前逐像素一致。改这里之前先跑基线帧比对。

## 竖屏 / 右下角（默认，已验证）

    圆头像 直径 280，圆心 (840,1555) -> 包围盒 [700,1415,980,1695]
    右边距 100，下边距 345；白边 2px，羽化 10，阴影 (0,10) 模糊 22
    头部实测（6 帧几乎不动）：头顶 29% / 下巴 49% / 左 33% / 右 61%
    裁剪框 520 @ (570,838) —— 覆盖全片最大偏移，换人必须重标

## 内容栅格

    CONTENT  936×890   x 72-1008, y 400-1290
    字幕带   y 1300-1460（用户后期烧，一个像素都不许进）

## 时间口径（只有一种写法，别再搞反）

    SYNC_LEAD = 0.12   画面比台词**早** 0.12 秒出现（视觉领先）

场景里想用就：

    def frame(t):
        ts = L.lead(t)      # == t + SYNC_LEAD，画面提前 0.12s
        ...

`t -= 0.12` 是反的（那是画面延后），旧文档写成那样是错的。

## 单集数据（装新片时整块替换）

    SCHEDULE / SCENE_SLOTS 是「这一支片子」的分段和场次表，不是版式参数。
    装新片时整块换掉；没换会导致验收脚本找不到场景、节拍表对不上。
    推荐写在 <项目>/03-动画/schedule.json（本模块优先读它，见 SCHEDULE 上方的格式），
    这样换片只改一个数据文件；文件里自带的两张表是 EP.01 的样例数据，只当格式示例。
    版式参数只管 PROFILES 里对应的那一块。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

# ============================================================ 时间口径

SYNC_LEAD = 0.12   # 画面领先台词的秒数（正向：画面更早出现）


def lead(t: float) -> float:
    """场景里统一用这个：把时间轴前移 SYNC_LEAD，让画面略领先台词。"""
    return t + SYNC_LEAD

# ============================================================ 模式表

PROFILES: dict[str, dict] = {
    # ---------------- 竖屏 + 右下角圆头像（已验证）
    "portrait/corner": dict(
        status="ready",
        mode="corner",
        size=(1080, 1920),
        safe=dict(top=140, right=72, bottom=460, left=60),
        content=(72, 400, 1008, 1290),
        title=(254, 360),          # 标题层允许区（内容区上方的空带）
        subtitle_band=(1300, 1460),
        pip=dict(cx=840, cy=1555, r=140, border=2, feather=10.0,
                 shadow=22, shadow_offset=(0, 10), shadow_alpha=120),
        head=dict(box=520, cx=570, cy=838),
        enter=0.70, exit=0.55, pop=0.40,
    ),

    # ---------------- 竖屏 + 人与动画互切（几何已定，状态机待实现）
    # 没有圆头像，动画出镜时能用满 y 220-1290（比 corner 高 300px）
    "portrait/cut": dict(
        status="geometry-ready",
        mode="cut",
        size=(1080, 1920),
        safe=dict(top=140, right=72, bottom=460, left=60),
        content=(72, 220, 1008, 1290),
        title=(140, 212),          # 互切模式没有圆头像，标题层可以更靠上
        subtitle_band=(1300, 1460),
        pip=None,
        head=dict(box=520, cx=570, cy=838),   # 互切时人物全屏，此值仅备用
        enter=0.0, exit=0.0, pop=0.0,
    ),

    # ---------------- 横屏 16:9（等用户给模板，参数留空）
    "landscape/corner": dict(
        status="todo", mode="corner", size=(1920, 1080),
        safe=None, content=None, title=None, subtitle_band=None,
        pip=None, head=None, enter=0.0, exit=0.0, pop=0.0,
    ),
    "landscape/cut": dict(
        status="todo", mode="cut", size=(1920, 1080),
        safe=None, content=None, title=None, subtitle_band=None,
        pip=None, head=None, enter=0.0, exit=0.0, pop=0.0,
    ),
}

DEFAULT_PROFILE = "portrait/corner"
ACTIVE_PROFILE = DEFAULT_PROFILE
MODE = "corner"


def available() -> list[str]:
    return [k for k, v in PROFILES.items() if v["status"] != "todo"]


def activate(name: str) -> None:
    """切换模式并重算全部模块级常量。"""
    global ACTIVE_PROFILE, MODE, W, H, SAFE, CONTENT, TITLE_BAND, SUBTITLE_BAND
    global CONTENT_TOP, CONTENT_BOTTOM, CONTENT_LEFT, CONTENT_RIGHT
    global PIP_CX, PIP_CY, PIP_R, PIP, PIP_W, PIP_H, PIP_RADIUS
    global PIP_BORDER, PIP_FEATHER, PIP_SHADOW, PIP_SHADOW_OFFSET, PIP_SHADOW_ALPHA
    global HEAD_BOX, HEAD_CX, HEAD_CY, PIP_ENTER, PIP_EXIT, PIP_POP

    key = name.replace(" ", "").replace("-", "/").lower()
    if key not in PROFILES:
        raise KeyError(f"未知版式 {name!r}；可选：{', '.join(PROFILES)}")
    p = PROFILES[key]
    if p["status"] == "todo":
        raise NotImplementedError(
            f"版式 {key} 参数还没定（等横屏模板）。当前可用：{', '.join(available())}")

    ACTIVE_PROFILE = key
    MODE = p["mode"]
    W, H = p["size"]
    SAFE = p["safe"]
    CONTENT = p["content"]
    if p["safe"] and p["content"]:
        TITLE_BAND = p["title"] or (p["safe"]["top"], p["content"][1] - 40)
    else:
        TITLE_BAND = (0, 0)
    SUBTITLE_BAND = p["subtitle_band"]
    CONTENT_LEFT, CONTENT_TOP, CONTENT_RIGHT, CONTENT_BOTTOM = CONTENT

    if p["pip"]:
        d = p["pip"]
        PIP_CX, PIP_CY, PIP_R = d["cx"], d["cy"], d["r"]
        PIP_BORDER = d["border"]
        PIP_FEATHER = d["feather"]
        PIP_SHADOW = d["shadow"]
        PIP_SHADOW_OFFSET = d["shadow_offset"]
        PIP_SHADOW_ALPHA = d["shadow_alpha"]
    else:
        PIP_CX = PIP_CY = PIP_R = 0
        PIP_BORDER = 0
        PIP_FEATHER = 0.0
        PIP_SHADOW = 0
        PIP_SHADOW_OFFSET = (0, 0)
        PIP_SHADOW_ALPHA = 0

    PIP = (PIP_CX - PIP_R, PIP_CY - PIP_R, PIP_CX + PIP_R, PIP_CY + PIP_R)
    PIP_W = PIP_H = 2 * PIP_R
    PIP_RADIUS = PIP_R

    h = p["head"]
    HEAD_BOX, HEAD_CX, HEAD_CY = (h["box"], h["cx"], h["cy"]) if h else (0, 0, 0)

    PIP_ENTER, PIP_EXIT, PIP_POP = p["enter"], p["exit"], p["pop"]


# ============================================================ 验收口径（六道共用）

# 采样帧率：六道验收**只在这里定义一次**，别在各自脚本里写死。
# 依据：`scene_kit` 的入场动效是 `stage()` 0.35–0.55s、标题层还带 10px 位移、
# headline 带 18px 位移。10fps = 每 100ms 一帧，一次 0.35s 的入场至少落 3 帧；
# 再稀（0.5s / 1fps）就会出现「整段入场落在两次采样之间」——肉眼看得见、验收看不见。
SAMPLE_FPS = 10.0

# 字幕带容忍像素数：0 = **一个像素都不许进**（README / 版式规范反复强调的那条铁律）。
# ① check_layout（图形，按像素数）和 ⑥ audit_text_band（文字，按文字框）都读这一个值，
# 两边判据必须一致——历史上 ① 容忍 299px、⑥ 1px 就红，同一块区域两套标准。
# 要改（比如为了容忍抗锯齿 1–2px），改这里，并且在文档里写明数值依据。
BAND_TOLERANCE = 0


def band_overlap(y0: float, y1: float) -> float:
    """一个 y 区间压进字幕带的像素数（0 = 没进）。③⑥ 用它，口径和 ① 的像素计数一致。"""
    b0, b1 = SUBTITLE_BAND
    return max(0.0, min(y1, b1) - max(y0, b0))


def band_limit() -> int:
    """文字/图形允许到达的最低 y（= 字幕带上沿 + 容忍度）。⑥ 用它约束文字框下沿。"""
    return int(SUBTITLE_BAND[0] + BAND_TOLERANCE)


# ============================================================ 时间轴（★ 单集数据，装新片整块替换）

# 段落状态：'full' 全屏 / 'pip' 缩角（cut 模式下语义不同，见 references/modes.md）
#
# ★★ 下面两张表是 **EP.01 的真实数据，只当格式示例**。新片必须换掉，否则
#    compose_final 会按 EP.01 的节奏切人物、audit_timing 找不到你的场次。
#    两种改法，任选一种：
#      1) **不动这个文件**，在 <项目>/03-动画/schedule.json 写（本模块优先读它）：
#           {"schedule":    [[0.0, 13.35, "full"], ...],
#            "scene_slots": [["S01", "s01_valuation_haircut", 0.0, 12.55, 12.55], ...]}
#      2) 直接改下面两张表。
#    `SCHEDULE_SOURCE` 会告诉验收脚本现在读的是哪一份（⑤ audit_timing 会打印出来）。
SCHEDULE = [
    (0.00, 13.35, "full"),       # 钩子1：807 亿
    (13.35, 25.90, "pip"),       # 钩子2：估值 2万亿→1.5万亿
    (25.90, 29.85, "full"),      # 片头口号，必须露脸
    (29.85, 107.05, "pip"),      # 片头引言 + 第一层
    (107.05, 111.00, "full"),    # 转场：再往深处拆
    (111.00, 156.60, "pip"),     # 第二层
    (156.60, 159.80, "full"),    # 转场：闭环露出来了
    (159.80, 244.85, "pip"),     # 闭环 + 第三层 + 收束
    (244.85, 264.36, "full"),    # 下期 + CTA
]

# 场景槽位：(编号, 文件名主干, 起, 止, DURATION)
SCENE_SLOTS = [
    ("S01", "s01_valuation_haircut", 13.35, 25.90, 12.55),
    ("S02", "s02_cutaway", 29.85, 38.70, 8.85),
    ("S03", "s03_ledger_807", 38.70, 45.35, 6.65),
    ("S04", "s04_smokescreen", 45.35, 55.10, 9.75),
    ("S05", "s05_tear_report", 55.10, 63.70, 8.60),
    ("S06", "s06_marginal_cost", 63.70, 72.20, 8.50),
    ("S07", "s07_55cents", 72.20, 85.10, 12.90),
    ("S08", "s08_39vs45", 85.10, 96.20, 11.10),
    ("S09", "s09_one_more_card", 96.20, 107.05, 10.85),
    ("S10", "s10_footnotes", 111.00, 122.50, 11.50),
    ("S11", "s11_contract", 122.50, 140.25, 17.75),
    ("S12", "s12_irrevocable", 140.25, 156.25, 16.00),
    ("S13", "s13_loop", 159.80, 177.20, 17.40),
    ("S14", "s14_pressure", 183.40, 202.65, 19.25),
    ("S15", "s15_dump", 202.65, 213.35, 10.70),
    ("S16", "s16_close", 213.35, 244.85, 31.50),
]

BEATS = []  # 由 build_timeline.py 填充


# ------------------------------------------------ 单集数据的外部真源（优先于上面的表）
SCHEDULE_FILE = Path(__file__).resolve().parent / "schedule.json"
SCHEDULE_SOURCE = "layout.py（EP.01 样例数据）"


def _load_schedule_file() -> None:
    """`<项目>/03-动画/schedule.json` 存在就覆盖上面的两张表。

    为什么要有它：`install.py` 每次建新片都原样复制模板，`layout.py` 里的 EP.01 时间轴
    会跟着过去；写在 json 里，换片只改一个数据文件，`--force` 也不会冲掉。
    json 写坏了直接抛异常（宁可装不上，也不要按上一集的节奏切人物）。
    """
    global SCHEDULE, SCENE_SLOTS, SCHEDULE_SOURCE
    if not SCHEDULE_FILE.exists():
        return
    data = json.loads(SCHEDULE_FILE.read_text(encoding="utf-8-sig"))
    sch, slots = data.get("schedule"), data.get("scene_slots")
    if sch is None or slots is None:
        raise ValueError(f"{SCHEDULE_FILE} 缺 schedule / scene_slots 字段"
                         "（格式见 layout.py 里 SCHEDULE 上方的注释）")
    SCHEDULE = [(float(a), float(b), str(s)) for a, b, s in sch]
    SCENE_SLOTS = [(str(sid), str(stem), float(t0), float(t1), float(dur))
                   for sid, stem, t0, t1, dur in slots]
    SCHEDULE_SOURCE = "schedule.json"


_load_schedule_file()


# ============================================================ 状态与几何

def state_at(t: float) -> tuple[str, float]:
    """返回 (状态, 该状态内的归一化进度)。过渡期返回渐变进度 0..1。"""
    for i, (a, b, s) in enumerate(SCHEDULE):
        if t < a:
            continue
        if t <= b:
            nxt = SCHEDULE[i + 1][2] if i + 1 < len(SCHEDULE) else s
            if s == "full" and nxt == "pip" and t > b - PIP_ENTER:
                return ("to_pip", (t - (b - PIP_ENTER)) / PIP_ENTER)
            if s == "pip" and nxt == "full" and t > b - PIP_EXIT:
                return ("to_full", (t - (b - PIP_EXIT)) / PIP_EXIT)
            return (s, 1.0)
    return ("full", 1.0)


def _ease(p: float) -> float:
    """先快后慢的缩退：位移和尺寸同步，避免"脸先跳过去"。"""
    p = max(0.0, min(1.0, p))
    return 1 - (1 - p) ** 3


def pip_rect(progress: float) -> tuple[float, float, float, float]:
    """0 = 全屏，1 = 圆头像。返回人物**落位**的矩形（浮点，允许超出画布）。"""
    e = _ease(progress)
    x0 = 0 + (PIP[0] - 0) * e
    y0 = 0 + (PIP[1] - 0) * e
    x1 = W + (PIP[2] - W) * e
    y1 = H + (PIP[3] - H) * e
    return (x0, y0, x1, y1)


def pip_crop(progress: float) -> tuple[float, float, float, float]:
    """0 = 全屏（整幅人物），1 = 圆头像（只裁头部 HEAD_BOX 见方）。"""
    e = _ease(progress)
    hb = HEAD_BOX / 2
    cx0, cy0 = HEAD_CX - hb, HEAD_CY - hb
    return (0 + cx0 * e, 0 + cy0 * e,
            W + (HEAD_CX + hb - W) * e, H + (HEAD_CY + hb - H) * e)


def pip_radius(progress: float) -> int:
    """0 = 直角（全屏），1 = 正圆。中间是圆角矩形，"圆慢慢长出来"。"""
    return int(round(PIP_R * _ease(progress)))


def pip_feather(progress: float) -> float:
    """羽化跟着圆角一起长出来，全屏时没有羽化。"""
    return PIP_FEATHER * _ease(progress)


def pip_params(progress: float):
    """一次拿齐 (裁切矩形, 落位矩形, 圆角, 羽化)。progress=1 就是圆头像。"""
    if MODE != "corner":
        raise NotImplementedError(
            f"当前模式 {ACTIVE_PROFILE} 不是画中画模式，没有 pip_params；"
            "互切模式请用 cut_params()（待实现）")
    return pip_crop(progress), pip_rect(progress), pip_radius(progress), pip_feather(progress)


def rect_hits_content(rect, pad=8) -> bool:
    """动画内容是否侵入人物框（含 pad）。验收用。"""
    x0, y0, x1, y1 = rect
    return not (x1 + pad < PIP[0] or x0 - pad > PIP[2] or y1 + pad < PIP[1] or y0 - pad > PIP[3])


def circle_hits(px: float, py: float, pad: float = 6) -> bool:
    """某个内容像素是否落进头像圆（含 pad）。验收用。"""
    if PIP_R <= 0:
        return False
    return (px - PIP_CX) ** 2 + (py - PIP_CY) ** 2 <= (PIP_R + pad) ** 2


# ============================================================ 启动时激活

activate(os.environ.get("LAYOUT_PROFILE", DEFAULT_PROFILE))
