# koubo-animation-pipeline 代码审查（v0.4.1）

> 审查日期：2026-11-22
> 已读：README.md、SKILL.md（读到阶段 6 中途，后面没抓到）、meta.yaml、install.py、smoke_test.py、
> layout.py、check_layout.py、audit_timing.py、compose_final.py、cut.py、vision.py、仓库目录树
> 未读：check_text.py、audit_band.py、audit_canvas.py、audit_text_band.py、scene_kit.py、motion.py、
> render_scene.py、build_clips.py、_paths.py、transcribe.py、build_edl.py、build_cues.py、make_srt.py、
> outro_terminal.py、references/ 全部
> 结论只针对已读文件。

## 总评

工程化程度高：版式只有一个真源，时间口径统一，有冒烟测试，限制写得也坦白。
但有一个系统性问题：**文档承诺的"自动验收、全绿才出片"，在代码里有好几处其实没兜住。**
有的验收只打印、不报失败，有的会悄悄跳过，模板里还残留着上一集的数据，
冒烟测试能通过，恰恰是靠这些残留数据。

优先级：P0 = 会静默出错 / 丢数据；P1 = 和文档承诺不符；P2 = 小问题和清理。

---

## P0：会静默出错或丢数据

### 1. `audit_timing.py` 永远返回 0，第五道验收实际上不会失败

- `main()` 无论结果如何都 `return 0`，它只把"视觉事件"和"台词起点"并排打印出来给人看。
- 没有计算画面早于还是晚于台词，也没有检测 README 里说的"超过 1.2 秒静止即缺陷"。
- 这和"六道自动验收，不靠肉眼"直接矛盾。
- **建议**：对每条 cue，在 `[start - 0.3, start + 0.2]` 窗口内找最近的事件，找不到算 miss；
  再扫描连续静止时长，超过 1.2 秒就报 FAIL；任何一项超标时以非零退出。

### 2. 场景不在 `SCENE_SLOTS` 里时，节拍审计会静默跳过

- `audit_timing.py`：`if key not in slots: print("[注] ...跳过"); continue`，最后仍然返回 0。
- 新片如果没更新场次表，第五道验收的覆盖率是 0%，结果却显示通过。
- **建议**：只要有场景被跳过，就以非零退出，或者至少加一个 `--strict` 开关并默认打开。

### 3. 模板 `layout.py` 里带着 EP.01 的整套时间轴

- `SCHEDULE`、`SCENE_SLOTS` 是 EP.01 的 16 场数据（`s01_valuation_haircut` … `s16_close`）。
- `install.py` 每次新建项目都会把这份数据原样复制过去。
- `compose_final.py` 按 `SCENE_SLOTS` 找片段、按 `SCHEDULE` 决定全屏还是画中画。
- 新片如果忘了替换，会按 EP.01 的节奏切人物。
- **冒烟测试能通过，正是因为它的场景名 `s01_valuation_haircut`、时长 12.55 和 EP.01 的 S01 完全一致。**
  这说明冒烟测试依赖了残留数据，等于没测到"新片要替换场次表"这一步。
- **建议**：模板里 `SCHEDULE = []`、`SCENE_SLOTS = []`，
  单集数据挪到 `<项目>/03-动画/schedule.json`，由 `layout.py` 读取；
  冒烟测试自己写这份 json。

### 4. `install.py --force` 会覆盖项目数据

- `--force` 会重新复制整个模板目录，包括 `layout.py`（内含本片场次表）和
  `scene_kit.py`（内含本片 `TEXT` 标题文案）。
- 文档说"不会删你的场景"，但本片的时间轴和所有标题文案会被冲掉。
- **建议**：先完成第 3 条的数据拆分；`--force` 只覆盖纯工具文件，覆盖前把原文件备份成 `.bak`。

### 5. `install.py` 不加 `--force` 也会覆盖共享脚本

- 文档字符串写的是"已存在同名工程时默认不覆盖"，但第 1、2 步和生产手册是**无条件** `copyfile`：
  `管线/scripts/*.py`、`管线/组件/*`、`管线/生产手册.md`。
- `管线/scripts` 是所有项目共用的。为新片跑一次 install，旧项目的脚本也被换成了新版本。
  如果新旧版本的数据格式不兼容，旧项目会坏掉。
- **建议**：已存在的文件不覆盖，内容不同时打印 diff 提示；或者给脚本目录加版本号（如 `scripts/0.4.1/`）。

### 6. 场景片段缺失时，`compose_final.py` 会静默填空白背景

- `ClipReader` 打开不存在的 mp4 时，ffmpeg 报错退出，`read()` 返回 None，代码就用 `bg_static` 顶上。
- 结果：某一场没渲出来，成片里这一段就是空背景加圆头像，**没有任何报错**。
- **建议**：合成前检查 `SCENE_SLOTS` 里每个片段文件是否存在、时长是否不短于 DURATION，缺一个就直接退出。
  合成过程中如果片段提前读完，也打印警告。

---

## P1：和文档承诺不符

### 7. `check_layout.py` 的字幕带判定允许 299 像素

- `status = "OK" if worst == 0 and band_worst < 300`。
- 文档反复强调"字幕带一个像素都不许进"。实际允许 299 像素，大约相当于一个 17×17 的色块。
- **建议**：阈值改成 0，或者设为可配置参数并默认 0；如果是为了容忍抗锯齿，应写进文档，并说明数值依据。

### 8. `check_layout.py` 越出安全区只提示、不判失败

- `outside_px` 只拼进 `safe_note` 文字，不影响 OK / FAIL。
- README 说这道验收拦的是"内容越界"。
- **建议**：静止内容越出安全区判 FAIL；允许飞出镜头的动效，可以用场景级白名单（如 `ALLOW_OFFSCREEN = [(t0, t1)]`）。

### 9. `check_layout.py` 抽帧太稀，容易漏检

- 默认 `--step 0.5`，冒烟测试用 1.0。元素从内容区滑到圆头像位置的过程，可能正好落在两次抽帧之间。
- **建议**：默认按 10 fps 抽帧，或者在每个 `stage()` 关键时刻前后强制多抽几帧。

### 10. `drop_scrim()` 把整个顶部薄膜区域排除在检测之外

- 薄膜范围内的所有像素都不算"内容"。如果 `scrim_box` 覆盖了标题层，标题出界就只能靠 `audit_text_band` 兜底。
- 我没读 `scene_kit.scrim_box()`，没法确认覆盖范围，**请核实**。

### 11. README 提到的脚本不存在

- README"已知限制"写了 `measure_head.py` 在 OpenCV 5 上不可用，但目录树里的 `scripts/` 和模板目录下都没有这个文件。
- `layout.py` 注释写着 `BEATS = [] # 由 build_timeline.py 填充`，`build_timeline.py` 同样不存在。
- 0.4.0 的说明里说"删掉了只存在于文档里的名字"，这两个还没清理干净。
- **建议**：删掉这两处引用，或者把脚本补进仓库。

### 12. 冒烟测试覆盖的范围比宣传的小

- README 写的是"装工具链 → 写场景 → 六道验收 → 渲片段 → **剪片** → 出 cues/srt"。
- 实际情况：
  - 没跑 `transcribe.py`、`build_edl.py`、`cut.py`，ASR 结果和 timemap 都是手写的假数据；
  - `audit_timing` 用了 `--thresh 300`，而且它本来就不会失败（见第 1 条）；
  - 响度只打印 `ebur128` 的输出，没有断言 I ≈ −14、TP ≤ −1；
  - 往 `scene_kit.py` 注入 `TEXT` 用的是 `str.replace`，模板写法一变，注入就会静默失效。
- **建议**：
  - 用 `ffmpeg sine` 生成一段带静音的音频，跑通 `build_edl → cut`，并断言 timemap 时长；
  - 解析 `ebur128` 的输出，断言 I 和 TP 的数值；
  - 执行 replace 后断言字符串确实发生了变化。

### 13. 多处路径写着"Windows Only"，实际却混着三种终端写法

- 安装命令用 PowerShell 写法（`$env:USERPROFILE`），切换版式用 cmd 写法（`set LAYOUT_PROFILE=`），
  `vision.py` 的示例又是 PowerShell，SKILL.md 还说"换 `export` 同效"。
- 仓库简介写的是"五道自动验收"，其他地方都是"六道"。
- `pitfalls.md` 标注"34 条"，但更新说明已经引用到第 43–44 条。
- **建议**：统一写成"Windows 实测；macOS/Linux 未验证"，环境变量用 cmd、PowerShell、bash 三行并列给出。

---

## P2：小问题和清理

| 位置 | 问题 | 建议 |
|---|---|---|
| `cut.py` | `--dry-run` 号称"不动手"，却仍然写出 `timemap.json` | dry-run 时只打印 timemap |
| `cut.py` | 没检查 keep 段是否有序、有没有重叠 | 读入后先排序，发现重叠就报错 |
| `cut.py` | timemap 里的 `removed` 永远是 `[]` | 补算出来，或者从数据格式定义里删掉 |
| `cut.py` | 视频按帧边界裁切、音频按采样点裁切，剪点多了可能产生累计的音画偏移 | 用 ffprobe 对比粗剪成片的音轨和视频轨时长，偏差超过 1 帧就警告 |
| `compose_final.py` | `person_card()` 里第二个 `return card, (x0, y0)` 永远执行不到 | 删掉 |
| `compose_final.py` | 注释写"dest 220 方块 + radius 110"，实际直径是 280；"场景只覆盖到 244.85"是 EP.01 专属的说法 | 更新注释 |
| `compose_final.py` | 读 timemap 用 `utf-8`，其他脚本用 `utf-8-sig` | 统一用 `utf-8-sig`，避免 Windows 记事本保存带 BOM 的文件后读取报错 |
| `compose_final.py` | 人物母版比 timemap 短时直接 `break`，成片被截断却没有提示 | 实际写出的帧数少于预期时打印警告 |
| `install.py` | `--name` 没有校验，传入 `../xxx` 会把项目建到别的目录 | 禁止路径分隔符和 `..` |
| `install.py` | BRIEF 交付清单里有 `QA.md`，但没有任何工具生成它 | 让各道验收脚本汇总写出 `QA.md` |
| 模板目录 | `03-动画/版式规范.md` 和 `references/layout-rules.md` 两份文档内容可能重复 | 只保留一份，另一份改成链接 |
| `meta.yaml` | 文件带 BOM，每行末尾有空格 | 去掉，部分 YAML 解析器对此比较挑剔 |
| `vision.py` | 默认把截图发给 OpenAI，文档没提示这一点 | README 注明图片会上传到第三方，并说明这个脚本不属于六道验收 |
| 根目录 | 目录树里没看到 `requirements.txt`（目录树输出有截断） | 补上依赖清单，写明 pillow、numpy、faster-whisper 的版本范围 |

---

## 文档和结构（延续上次的意见）

- **SKILL.md 有 22.5 KB**，Agent 每次触发都要整份读入。建议只保留八条铁律、阶段总览和验收清单（约 6 KB），
  各阶段的具体命令挪到 `references/pipeline.md`。
- **字体版权**：README 教用户把 `msyh.ttc`、`bahnschrift.ttf` 复制到其他系统，这超出了微软字体的授权范围。
  建议在字体回退链里加入思源黑体 / Noto Sans CJK（SIL OFL 开源许可）。
- **铁律 7（删除前先复述）只靠文档约束**。建议在代码层面兜底：脚本里统一用 `send2trash`，
  或者移到 `_trash/` 目录，不直接删除。
- **Issue #1**：首屏放一段成片前后对比、发 0.4.1 Release、加一行 `npx skills add`，三条都建议做，
  其中前后对比最有价值。

---

## 建议的修复顺序

1. 拆出单集数据：`layout.py` 的场次表和 `scene_kit.TEXT` 挪到项目级 json（解决 P0-3、P0-4，也是 P1-12 的前提）
2. 把 `audit_timing` 改成真正会失败的验收（P0-1、P0-2）
3. `compose_final` 合成前检查片段是否齐全（P0-6）
4. `install.py` 改成默认不覆盖已有文件（P0-5）
5. 收紧 `check_layout` 的字幕带和安全区判定（P1-7、P1-8）
6. 冒烟测试补上剪辑、响度断言，并改用空场次表模板（P1-12）
7. 统一文档里的数字和终端写法，删掉不存在的脚本引用（P1-11、P1-13）

---

# 续查（第二轮）：未读的四道验收 + `scene_kit.py`

> 补读：`check_text.py`、`audit_band.py`、`audit_canvas.py`、`audit_text_band.py`、`scene_kit.py`、
> `_paths.py`、`layout.py`（PROFILES 段）。重点看**失败时会不会以非零退出**。

## 结论先说：六道验收的退出码

| 验收 | 失败时退出码 | 隐患 |
|---|---|---|
| ① `check_layout` | 1（`return 0 if bad_total == 0 else 1`） | 判据太松（P1-7/8） |
| ② `check_text` | 1（`total == 0` 才 0） | **帧异常被吞**，坏场景报 OK（N3） |
| ③ `audit_band` | 1（`bad == 0` 才 0） | 采样写死 0.5s，无参数（N4） |
| ④ `audit_canvas` | 1（`not narrow and not low`） | **0 场景 / 空场景 / 全屏底图都能过**（N1、N2） |
| ⑤ `audit_timing` | 永远 0 | 见 P0-1、P0-2 |
| ⑥ `audit_text_band` | 1（`bad == 0` 才 0） | 默认 1fps（N4） |

四道新读的里，②③⑥ 的退出码是对的，问题在"什么算失败"；④ 有两处会静默返回 0。

## 新增 P0

### N1. `audit_canvas.py` 一个场景都没匹配到时返回 0

- 其余三道都有 `if not files: print("[!] 没有匹配的场景文件"); return 1`，**只有 ④ 没有**。
- `python audit_canvas.py s99`，或 `scenes/` 为空、命名不合 `sNN_*.py` 规则时，`files` 为 `[]`，
  循环不执行，打印"宽度不足 0 场 -> 无 / 下沿不到 1150：0 场 -> 无"，然后 `return 0`。
- 冒烟测试 `(["audit_canvas.py"], 0)` 只断言 0，正好把这条掩盖。
- **建议**：补上和 ②③⑥ 一致的守卫；`keys` 没匹配到任何场景时也报错退出。

### N2. `audit_canvas.py` 空场景和"全屏底图"场景都能通过

- `if len(xs) < 50: print(f"[空  ] {p.name} 没画出任何内容"); continue`
  → 该场不进 `rows`，不参与 narrow / low 判定 → **一个什么都没画的场次算通过**。
- 更普遍：外接框是拿 `frame(t)` 和 `K.canvas(0)`（纯背景）逐像素差 `> 10` 求出来的。
  任何铺满全屏的层——`K.dim()` 压暗、照片底、整屏卡片——都会让差分覆盖整幅画面，
  外接框直接等于全画布：宽占 `1080/936 = 115%`、下沿 `1920`，**必然达标**。
- 也就是说这道验收在"用了全屏底图"的场次上恒真，而 README 承诺它拦的是"只用半边画布、下半屏空"。
- **建议**：改为统计"差分像素的分布"（按行/按列取分位数，取 2%/98% 分位而不是 min/max），
  并对全屏底图场景要求显式声明 `BG_FULLSCREEN = True` 后跳过这道（可审计），
  空场景（`xs < 50`）直接判 FAIL 而不是 continue。

### N3. `check_text.py` 吞掉帧异常，坏场景报"无文字重叠"

- `except Exception as exc: print(f"  [ERR] ..."); t += 1.0/fps; continue`
- 如果某场每一帧都抛异常（缺字体、缺素材、坐标 NaN），`hits` 为空 → 打印 `[OK ] 无文字重叠` → **exit 0**。
- 这是"打不开的场景算全绿"，和 ⑤ 的静默通过是同一类问题。
- **建议**：累计异常帧数，`> 0` 就计入 bad 并以非零退出；或者首次异常就中止该场并报 FAIL。

## 新增 P1

### N4. 六道验收的采样率各不相同，没有一道覆盖得住入场动画

- ② `check_text` 默认 `--fps 10`；① `check_layout` 默认 `--step 0.5`（=2fps）；
  ③ `audit_band` 写死 `0.5s`（=2fps，且没有参数）；⑥ `audit_text_band` 默认 `--fps 1`（docstring 自述"静置文字够用"）；
  ④ `audit_canvas` 每场固定 9 帧（`for i in range(9)`）。
- `scene_kit` 里的入场动效是 `stage()` 0.35–0.55s，标题层带 10px 位移、`headline` 18px 位移。
  1fps 采样 + 0.5s 步长，一次 0.4s 的入场完全可能整段落在两次采样之间。
- 结论：README 说六道验收"不靠肉眼"，但在动画过程中，五道里有四道没有采样保障。
- **建议**：统一采样口径（默认 ≥10fps，允许 `--fps` 覆盖）；③ 补 `--fps` 参数；
  ④ 改成按 fps 采样；并在 `stage()` 的 `t_in`/`t_in+dur` 两端各强制采一帧。

### N5. ① 和 ③ 对"文字进字幕带"给出互相矛盾的判据（P1-7 的证据补强）

- ③ `audit_band`：`if y1 > B0 and y0 < B1` 就算 hit，**1px 也 exit 1**。
- ① `check_layout`：`status = "OK" if worst == 0 and band_worst < 300`，**容忍 299px**。
- 图形（色块、卡片、图表）进字幕带只有 ① 管，所以"一个像素都不许进"的铁律，
  对图形实际容忍 299px；而同样的文字进带，在 ③ 里 1px 就红。
- **建议**：两条判据对齐到同一个阈值（默认 0），或都从 `layout.py` 读一个 `BAND_TOLERANCE`。

### N6. P1-10 的"请核实"：确认覆盖，而且比猜的更彻底；换版式后错位

- `scene_kit.scrim_box()` = `(0, 0, W, int(L.CONTENT[1] - 30))`，返回**满宽**矩形。
- `portrait/corner`（默认）：`CONTENT[1] = 400` → 排除区 `y 0–370`；而 `TITLE_BAND = (254, 360)`
  → **标题层整条落在排除区内**。①④ 对标题层完全瞎，能看见标题的只有 ⑥，而 ⑥ 默认 1fps。
- `portrait/cut`：`CONTENT[1] = 220` → 排除区 `y 0–190`；`TITLE_BAND = (140, 212)`
  → 标题层下沿 `190–212` 反而落在排除区**外**，这段 scrim 渐变会被 ①②④ 当成"这一场画的内容"。
- 说明这套排除是按 corner 调出来的，换版式就错位：要么漏检（corner 全长），要么误判（cut 底部一段）。
- **建议**：排除区不要用"满宽 + CONTENT[1]-30"，改成显式 `SCRIM_BOX = (0, 0, W, TITLE_BAND[1] + 10)`，
  并让 ⑥ 的默认 fps 跟上 N4。

### N7. `_paths.duration()` 静默兜底 10 秒

- `duration(mod, default=10.0)`：场景没写 `DURATION` 就当 10 秒。
- 验收按这个 10 秒采样，而 `build_clips.py` / `compose_final.py` 用的是 `SCENE_SLOTS` 里的真实时长。
  两边口径不一致时，验收采样覆盖的帧和真正渲出来的帧不是同一段。
- **建议**：`DURATION` 缺失直接报错；或者在 `install.py` 的场景模板里把它设成必填项。

## 新增 P2

### N8. P0-4 的措辞需要修正：模板里的 `TEXT` 是空的

- 模板 `scene_kit.py` 里是 `TEXT: dict[str, object] = {}`，只有一行注释掉的示例；
  **EP.01 的 16 条标题文案并不在模板里**。
- 所以 `--force` 的实际危害是"覆盖掉项目自己填的 `TEXT`"，不是"模板自带上一集文案"。
  危害成立（P0-4 保留），但修复方向要跟着改：真正要拆的是 `layout.py` 的 `SCHEDULE` / `SCENE_SLOTS`，
  `TEXT` 需要的是"已改过的文件不覆盖"（P0-5 同一条），不必挪成 json。
- 顺带：冒烟测试用 `text.replace('TEXT: dict[str, object] = {', ...)` 注入标题。
  一旦模板这一行改动，replace 静默失效 → `scene_head` 拿不到标题、直接 return →
  ②③⑥ 全都"无文字、无越界、全绿"。**P1-12 那条必须做**：replace 后断言字符串变了。

### N9. `audit_text_band` 把每一帧单独算"处"，报告数字被放大

- 每采到一个越界帧就 `worst.append(...)`，一个静止的越界标题在 20 帧里就是 20 处。
- ② `check_text` 有 merge（`t - t1 <= 1.2/fps` 合并成区间），⑥ 没有。
- **建议**：照 ② 的写法合并成时间区间再计数。

### N10. ⑥ 的判据可以被命令行随手放宽，没有留痕

- `--top / --bottom / --left / --right` 默认取 `layout.py`，但可以被 `--top 0` 之类改掉；
  冒烟测试和文档都没锁默认值。
- **建议**：非默认值运行时打印一行 `[WARN] 允许框被改过：...`，或直接只允许在 `layout.py` 里改。

## 对第一轮报告的更正与补充

1. **`measure_head.py` 的引用有 3 处，不是 2 处**：README:215、`references/pitfalls.md`:88、`SKILL.md`:421。
   删引用时要一起删，否则 pitfalls 里的"手动网格法"会指向一个不存在的脚本。
   `build_timeline.py` 确认只出现在 `layout.py:204` 的注释里。
2. **"五道自动验收"出现在 GitHub 仓库简介字段**，不在 README 正文（README 里那句是"这五件事"）。
   要改得用 `gh repo edit --description`。
3. **`pitfalls.md` 实际是 44 条**（最后一条 `44. Playwright 截图...`），标注"34 条"的地方在 `README.md:161` 的目录树注释。
4. **"六道"数字本身也对不上实际情况**：⑥ 是后加的，但 ⑤ 事实上不会失败，
   所以"六道全绿才出片"目前的真实强度是"四道有效 + 一道恒真 + 一道宽松"。

## 更新后的修复顺序

1. **先把六道验收改成真的会失败**（N1 ④ 的 0 场景守卫、N2 空场景/全屏底图、N3 ② 的异常帧、
   P0-1/P0-2 ⑤ 的判据）——这是所有后续工作的前提，否则改什么都验不出来
2. 拆出单集数据：`SCHEDULE` / `SCENE_SLOTS` 挪到项目级 json（P0-3，也是 P1-12 的前提）
3. `install.py` 默认不覆盖已有文件 + `--force` 备份 `.bak`（P0-4、P0-5）
4. `compose_final` 合成前检查片段齐全（P0-6）
5. 统一六道的采样口径与字幕带阈值（N4、N5、P1-7、P1-8）
6. 冒烟测试补剪辑链路、响度断言、replace 后置断言（P1-12、N8）
7. 文档清理：不存在的脚本（3 处）、五道/六道、34/44、终端写法（P1-11、P1-13）
