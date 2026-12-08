# 学习通管理器 · 深度融合版

内核（`base/`）不再被复制，也不再靠“改 ini + 开黑框 + 读日志末尾两行”来驱动。
`base/agent.py` 把内核封装成**常驻进程 + JSON 事件流**，UI（`manager/`）通过命令/事件
直接掌控登录、课程、章节、学习、暂停、停止、答题，以及**考试**。

```
01源码/
├─ base/                  内核（Chaoxing API / 题库 / 刷课调度），保持原样
│  ├─ agent.py            ★ 内核代理（JSON 行协议 + 事件流 + 考试命令）
│  └─ exam.py             ★ 考试协议（exam-ans：列表 / examcheck / 逐题保存 / 交卷）
├─ manager/               ★ UI 层
│  ├─ paths.py            路径约定
│  ├─ profile.py          任务档案（唯一配置真相源）+ 校验 + ini 生成/迁移
│  ├─ task_store.py       任务仓库 + 运行状态机
│  ├─ agent_client.py     内核进程客户端（异步命令/事件）
│  └─ ui/
│     ├─ kit.py           ★ 自绘控件：卡片/按钮/复选框(✓)/开关/胶囊/进度条/标签页
│     ├─ pages.py         概览 / 课程 / 考试 / 日志 / 设置
│     ├─ dialogs.py       界面答题、内核输入桥、考试手动环节、使用说明
│     └─ app.py           深色侧栏 + 标签页 + 内核控制台
├─ roaming/<任务>/        任务运行目录（task.json / config.ini / cookies.txt / chaoxing.log）
├─ tools/                 截图等开发辅助
├─ 管理器.py              入口
└─ 自检.py                离线自检（160+ 项，离线运行）
```

## 启动

```bat
python 管理器.py
```

或双击 `启动.bat`（pythonw，无控制台）。首次启动若 `roaming/` 为空，会把根目录旧的
`config.ini` 自动导入为任务 `default`。

## 打包成 exe

```bat
打包.bat
```

等价于：

```bat
python -m PyInstaller --noconfirm --clean build_app.spec
copy dist\学习通管理器.exe %USERPROFILE%\Desktop\
```

产物：**桌面 `学习通管理器.exe`**（单文件、约 34 MB、无控制台窗口）。

要点：

- 界面和内核在同一个 exe 里：界面需要内核时用 `学习通管理器.exe --agent --workdir … --port …`
  重新拉起自己，不再依赖系统的 Python。
- 内核与界面之间改用 **127.0.0.1 回环 TCP**（JSON 行协议）。windowed 打包没有可靠的标准输入输出，
  TCP 在开发模式和 exe 模式下行为一致。
- **数据目录**：exe 旁边的 `学习通管理器数据\`（`roaming\<任务>\`、`template.json`、日志）。
  首次运行自动创建；换台电脑时把 exe 和这个文件夹一起带着就走。
- Python 3.14 自带的是 Tcl/Tk 9，脚本库打包在 zip 里，PyInstaller 默认收集不到会直接报
  `Tcl data directory ... not found`；`build_app.spec` 会在打包时把 `libtcl9.0.4.zip` /
  `libtk9.0.4.zip` 解开成 `_tcl_data` / `_tk_data`，避免这个坑。
- 单文件模式每次启动会解压到临时目录（约 2~3 秒），任务运行期间只启动一次内核，不影响使用。
- 未签名 exe 首次运行可能被 SmartScreen 提示，选择「更多信息 → 仍要运行」即可。

## 界面

界面截图未随源码发布，避免包含个人账号/任务信息；运行 `python 管理器.py` 可以直接看到。

## DeepSeek 与模型选择

新增内核 provider `DeepSeek`（`api/answer.py`），走官方 OpenAI 兼容协议
（`base_url = https://api.deepseek.com`，即 `POST /chat/completions`）：

| 模型 | 说明 |
| --- | --- |
| `deepseek-flash` | 默认，DeepSeek-V4.1-Flash-1017，快 |
| `deepseek-v4-pro` | 强推理档 |
| `deepseek-chat` / `deepseek-reasoner` | 旧名，仍可调用 |

设置页「题库与答题」里可以手动挑：

- **DeepSeek API Key / 模型**：下拉可选，也允许自填；Endpoint 默认
  `https://api.deepseek.com/chat/completions`，可换中转；温度可调。
- **启用思考模式**：勾选后请求带 `thinking: {"type": "enabled"}` 和
  `reasoning_effort: high|medium|low`（思考强度有单独下拉）。
  旧名 `deepseek-reasoner` 不再重复传参；若服务端 400/422 拒绝这些参数，
  内核会自动去掉 `thinking` / `reasoning_effort` 重试一次。
- **硅基流动模型**同样可选/可自填（V3.2、R1、Pro 版等）。
- **测试模型** 按钮：热加载题库配置并做一次真实连通性测试。
- 保存设置时如果内核在跑，会自动 `reload_tiku` 热切换模型，不需要重新登录。
- 顶栏胶囊实时显示当前作答模型，点一下跳到设置。

顺手修了内核一个既有 bug：`Tiku.query()` 缓存未命中时即便拿到答案也会返回 `None`
（`query_all` 不受影响，所以只有考试页的「题库/大模型作答」会永远空）。现在会正常返回并写缓存。

联调：DeepSeek 官方用占位 Key → 401 被优雅处理（返回空 + 日志，不崩）；
兼容端点实测 `thinking + reasoning_effort` 请求体、`query()`、连接检查都正常。

**Endpoint 自动补全（修 404）**：`deepseek_endpoint` 现在允许填三种写法，内核会统一成
`/chat/completions`：

| 你填的 | 实际请求 |
| --- | --- |
| `https://api.deepseek.com`（base_url） | `https://api.deepseek.com/chat/completions` |
| `https://api.deepseek.com/v1` | `https://api.deepseek.com/v1/chat/completions` |
| `https://api.deepseek.com/chat/completions` | 原样 |

如果第一个候选返回 404/405，会自动换 `/v1/chat/completions` 再试，成功后记住可用端点；
三种都 404 时日志会打印“已尝试: …”并提示检查 Endpoint。误填 Anthropic base_url
（`https://api.deepseek.com/anthropic`）也会回退到 OpenAI 兼容端点。
「测试模型」弹窗现在会显示实际使用的 题库 / 模型 / 端点。

## 批量应用与默认模板

设置页第二行：

- **应用到全部任务**：把当前表单内容批量写入所有任务。弹窗里勾选要同步的部分——
  题库与答题配置、学习参数、外部通知（默认勾选），以及「账号与密码」（默认不勾，
  勾了会覆盖所有任务的登录账号）。已在运行的任务会同时热更新（`push profile` + `reload_tiku`），
  不用重启。
- **设为默认模板**：把当前配置存成 `01源码/template.json`。
- **从模板载入**：用模板覆盖当前任务的题库 / 学习参数 / 通知（账号不受影响）。
- 新建任务时优先使用默认模板，并自动**清空账号字段**（模板通常是共享配置）；
  没有模板才沿用当前任务的配置。
- 侧栏「新建任务」之后会自动跳到设置页，并提示模板来源。

- **自绘控件**：圆角卡片、胶囊标签、滑块开关、进度条、深色侧栏全部用 `tk.Canvas` 画，
  复选框勾选态是 **✓**（不是容易误读的 ×），不再受 ttk 主题影响。
- **高 DPI**：启动时开启 per-monitor DPI 感知并按实际 DPI 设置 `tk scaling`，缩放下不发虚。
- **不卡顿**：事件泵 120ms 一次、页面刷新降到 ~360ms；每个页面都是**增量更新**：
  - 课程页左侧 33 门课只建一次行，之后只改进度条/百分比；
  - 章节表按“状态变化”逐行 `item()`，不再每次全量重建；
  - 日志页只 append 新行（超过 2500 行才裁头）；
  - 概览的指标/进度条只有值变了才 `configure`。
  实测：课程页首帧 88ms，稳定刷新 7ms/次；概览 0.6ms/次。
- **课程页**是“课程列表 + 章节表”的主从布局，避免把上千个章节塞进一棵树。

## 进度与快照（自动同步）

- **点选任务就会自动同步**：后台静默执行 登录 → 课程列表 → 章节列表，头像位显示真实姓名，
  课程页立刻能看到每门课的章节完成数，用来判断哪些刷完、哪些没刷。状态栏会提示
  「已同步 N 门课程 / M 个章节」。手动「登录 / 刷新课程」仍然可用。
- **快照持久化**：同步结果（账号名、课程、章节、每章完成状态、统计）写入任务目录的
  `snapshot.json`。下次启动时先读快照，所以即使还没联网/没登录，课程进度也直接显示；
  自动同步完成后再覆盖成最新数据。
- 账号卡：登录过显示真实姓名；未同步时显示「未登录 · 手机号」，不再把手机号当姓名展示。
- 课程页摘要会显示「上次同步 MM-DD HH:MM」，方便判断数据新鲜度。
- 修改设置后会清除该任务的自动同步标记，下次点选会重新同步。

## 章节检测自动提交

设置页「自动提交章节检测」开关会真正决定内核的 `pyFlag`：

- 开：`pyFlag=""` → 提交（答完即交卷），日志会打印「章节检测提交模式: 提交（题库覆盖率 x% / 阈值 y%）」。
- 关：`pyFlag=1` → 只保存答案不提交。

注意覆盖率门槛：即使开了提交，若本次题库覆盖率低于「最低题库覆盖率」，内核仍会按设计只保存
（日志写明「仅保存，不提交」并把覆盖率与阈值打出来）；把覆盖率阈值调低，或提高题库命中率即可。
登录/切换题库后日志里会有一行「章节检测自动提交: 开启/关闭」，可以用来确认开关是否生效。

> 修复记录：早期版本把 UI 的布尔值直接 `str()` 成 `"True"`，而内核用 `== 'true'` 精确比较，
> 导致开关明明打开、内核却按“仅保存”执行。现在配置在进入内核前统一归一成 `"true"/"false"`，
> 内核也改成大小写不敏感解析。

## 简答题与大模型作答

- 简答题（`【简答题】`）的系统提示改成「分点作答、30~300 字、写完整句子」，填空仍走简短答案提示。
- SiliconFlow 请求超时 30s → **90s**，`max_tokens` 4096；解析失败会自动**再试一次**并把
  `max_tokens` 翻倍到 8192、温度降到 0.3。
- 解析不再只认严格 JSON：支持 ```json 代码块、说明文字里夹带的 `{...}`、`Answer` 列表/字符串；
  简答题输出纯文本时会直接当答案用（去掉「答案：」前缀），选择题仍要求 JSON，避免乱选。
- 模型只给了 `reasoning_content`、`content` 为空时，会退回用 reasoning 解析。
- 同样的解析逻辑也接给了 `AI` 题库，避免换题库后又出现「无法解析大模型输出」。

## 阅读任务点（insertreadV2）

- 以前只处理 `job is None` 的阅读卡，带 `jobid` 的阅读卡（`job=True, property.read=True,
  module=insertreadV2`）会掉进「Unknown card type: read」被跳过，章节显示“空页面任务完成”。
- 现在 `decode` 对 `type=read` 一律解析成阅读任务，`knowledgeid` 从 `otherInfo` 的
  `nodeId_xxx` 提取；`study_read` 调 `ananas/job/readv2`，返回 `status=false/无效参数`
  时会明确警告；卡片若带阅读页地址会先访问一次再上报。
- 注意：readv2 必须用**该课程所属账号**的会话调用，换账号会返回“无效的请求参数”。

## 直播任务点

- 时长提交接口现在返回 JSON（`{"result":1,"legacy":"@success","data":{"accepted":true,...}}`），
  旧代码只认纯文本 `@success`，会每分钟都判失败重试；已兼容两种格式。
- **总时长以回放 m3u8 为准**：`liveinfo` 经常返回“当前最新一场直播”的数据（或拿不到 duration），
  导致 59 分钟的回放被当成 30 分钟。现在会打开直播回放页，找到 `record/live/...m3u8`，
  累加 `#EXTINF` 得到媒体真实长度（实测 3491 秒 / 58 分钟，和接口值一致）；
  纯直播没有分片时长时才退回接口 `duration`，两者都没有才按 30 分钟兜底。
- **倍速不参与直播折算**：以前按 `duration / speed` 算分钟数，倍速 2 时 58 分钟的直播只提交 30 次，
  平台仍按真实观看时间记账 → 永远刷不满。现在总分钟数 = `ceil(duration / 60)`，提交间隔固定 60 秒，
  与倍速配置无关（倍速只影响视频/文档，直播时长按墙上时间算）。
- 日志会打印「播放列表时长 X 秒，接口时长 Y 秒」和最终采用的来源（playlist/info）。

## 章节按需加载

- 登录 / 刷新课程 / 自动同步只拉**课程名**，不再一次性抓所有课程的章节。
- 课程页点某门课，或勾选课程，会自动补取这些课程的章节（防抖，6 秒内不重复请求）。
- 顶部「取选中章节」手动取勾选的课程；「取全部章节」才拉整学期的所有章节。
- 开始学习时，只预取本次要刷的课程章节，再下发学习任务；其它课程不碰。
- 未取过章节的课程在列表里显示「未加载章节」，已取的显示 `x/y 章节` 和进度条。

## 滑块验证码

- 登录时如果平台要求验证，会弹「登录验证」窗口：用本机 Chrome/Edge 打开登录页，
  **自动填好账号密码并点登录**；出现滑块后自动截屏找缺口、模拟拖动尝试通过。
- 考试验证窗口同理：先自动尝试一次滑块，失败就停在窗口里等你手动拖；
  你在窗口里拖完，工具照常抓 `captchavalidate` / `_signcode` / `enc` / cookie 并继续。
- 自动拖动是「尽力而为」：平台改版、缺口贴合度不够时会失败，此时窗口不会关闭，
  手动拖动即可；登录成功后工具自动导入 cookie 重试登录，不需要你复制任何东西。
- 自动尝试最多 2 次，不会无限重试；手动阶段最长等 5 分钟。

## 设置与保存

- 设置页在**没有任务**时也会显示一份默认表单，可以先填账号/题库再保存。
- 点「保存并应用」时如果当前没有任务，会先弹窗要求输入任务名称，自动创建任务后把表单内容存进去；
  取消则什么都不做。
- 保存成功会在设置页顶部留一行绿色「✓ 设置已保存到 …（时间）」，状态栏与日志里也有记录，
  不会出现“点了没反应”。
- 数据目录不可写（exe 放在 Program Files、受控文件夹访问等）时，会自动改存到
  `%APPDATA%\学习通管理器数据` 并弹一次提示；保存失败会明确弹窗给出异常和数据目录路径。
- 右上方按钮变灰有两个原因：正在执行内核操作（busy），或内核已退出但状态没清。
  现在内核退出会自动解锁；busy 超过 180 秒也会自动解锁并写日志。

## 多选与批量操作

- **任务列表（左侧）**：点=只选一个，`Ctrl+点`=加选/取消，`Shift+点`=区间选择；顶部显示
  「已选 N 个任务」。开始 / 暂停 / 继续 / 停止 / 删除 都对选中的任务批量生效。
  批量启动时，当前任务用课程页勾选的课程，其它任务按全部课程启动。
- **课程列表**：每门课左侧有 ✓，点行=只选这门，`Ctrl+点`=加选，`Shift+点`=区间；
  「全选 / 清空」一键操作；右侧按钮变成「学习选中 N 门」，点一次把多门课一起下发。
- **窗口默认 1500×920**（最小 1280×760），横向拉宽后侧栏、头部按钮、设置页工具栏不再互相遮挡。
- **界面答题**：题库链里选「界面答题」，章节检测题目会弹成卡片（选项点选 + 文本），
  内核里任何 `input()` 也会弹输入窗，不会把后台进程卡死。

## 考试（新增）

协议实现见 `base/exam.py`，与页面走同一套接口：

```
exam-ans/mooc2/exam/exam-list            考试列表（带 examEnc，解析 goTest 参数/状态/分数）
exam-ans/exam/test/examcode/examnotes    说明页：answerId、跳转地址、是否需要滑块
exam-ans/exam/test/examcheck             换 enc（可带 captchavalidate / _signcode）
exam-ans/exam/test/reVersionTestStartNew 渲染当前题 / getTheNextQuestion 翻题
exam-ans/exam/test/reVersionSubmitTestNew 逐题保存（tempSave=true）/ 交卷（false）
exam-ans/exam/test/look                  最终成绩、剩余重考次数
```

界面流程：选课程 → 刷新考试列表（状态/截止/分数）→ 选中考试 → 进入考试 →
逐题作答（可点「题库/大模型作答」自动给建议，可手改）→ 保存并下一题 → 交卷。

**答题卡 / 回退 / 自动答题**

- 答题卡：题目区右侧显示 1..N 题号，颜色区分 已答（绿）/ 跳过（黄）/ 失败（红）/
  当前（蓝）/ 未答（灰），顶部统计「已答 x / 未答 y / 当前第 z 题」，点题号直接跳转。
- 回退：底部「上一题」；跳转走同一接口 —— 请求 `start=target-1`（页面上的
  `getTheNextQuestion(-1)` 也是这条路），所以前进、回退、任意跳题都能用。
  回到已答过的题时会回填该题已保存的答案（来自题面隐藏域 `answer{qid}`）。
- 自动答题：按设定间隔（默认 3 秒/题，1~30 可调）逐题「题库/大模型作答 → 暂存 → 下一题」，
  进度实时显示在答题卡和状态行；可随时「停止自动」；可选「答完自动交卷」（默认关闭，会二次确认）。
  自动过程与章节小测同源：都用题库链（硅基流动 / DeepSeek / 题库站 / 手动）查询答案。

> 接口说明：`exam_open` 返回题量；新增命令 `exam_goto`（跳题）、`exam_auto`（启动自动答题）、
> `exam_auto_stop`；自动答题通过事件 `exam_auto` / `exam_question` / `exam_auto_done` 回报进度。

**内置验证窗口（自动抓字段）**

进入考试若需要滑块 / 人脸 / 诚信签名，会弹出「考试验证」窗口：

1. 点「打开验证窗口」——工具用本机 Chrome / Edge 以 `--app` 模式拉起考试说明页，
   窗口位置对齐主界面内容区，看起来就是内嵌页面；登录状态记在 `browser_profile/`，下次免登录。
2. 在里面手动完成登录、拖滑块、点诚信签名。
3. 工具通过 CDP 监听网络请求，自动抓取：
   - `captchavalidate`（examcheck 请求参数）
   - `_signcode`（诚信签名字段）
   - `enc`（examcheck 响应里的跳转令牌）
   - 登录 cookie（`Network.getAllCookies`，只取 chaoxing 域）
4. 抓到后自动关窗口、把值回填、导入 cookie，并直接继续进入考试（有 `enc` 时跳过 examcheck，
   避免验证码被浏览器用掉后二次校验失败）。
5. 抓不到也能在弹窗里手动粘贴，或用系统浏览器打开。

实现：`manager/ui/cdp.py` 是纯标准库的 WebSocket/DevTools 协议客户端（不引入第三方依赖，
打包无额外体积），`manager/ui/exam_browser.py` 负责启动、监听、抓字段与收尾。

- 平台限制“进入考试 10 分钟内不允许交卷”：交卷会返回剩余等待秒数，按提示重试。

已验证（真实账号，只读接口）：考试列表能拉到真实考试与分数；`look` 页能读出
`84.0 分 / 剩余重考 1 次`；进入已交卷场次会拿到平台的“交卷成功/允许重考”结果页并按
`ExamError` 原样提示；无效考试返回平台的“考试已删除”。

## 内核协议（base/agent.py）

stdin（每行一条）：

```json
{"id":1,"cmd":"login"}                       {"id":2,"cmd":"courses"}
{"id":3,"cmd":"chapters","args":{"course_ids":["267311512"]}}
{"id":4,"cmd":"start","args":{"course_ids":[],"mode":"study"}}
{"cmd":"pause"} {"cmd":"resume"} {"cmd":"stop"}
{"id":5,"cmd":"exams","args":{"course_ids":["267311512"]}}
{"id":6,"cmd":"exam_open","args":{"course_id":"...","exam_id":"...","validate":"","signcode":""}}
{"id":7,"cmd":"exam_answer","args":{"session_id":"...","answer":"ABD","next":true}}
{"id":8,"cmd":"exam_suggest","args":{"session_id":"..."}}
{"id":9,"cmd":"exam_submit","args":{"session_id":"...","answer":"ABD"}}
{"id":10,"cmd":"exam_result","args":{"course_id":"...","exam_id":"...","relation_id":"..."}}
{"cmd":"answer","args":{"token":3,"answers":["ABD","对",""]}}   {"cmd":"input","args":{"value":"..."}}
{"id":11,"cmd":"snapshot"} {"id":12,"cmd":"state"} {"cmd":"shutdown"}
```

stdout：`{"type":"event","ev":"log|state|chapters|chapter|progress|stats|ask|input|tick","data":{...}}`
与 `{"type":"reply","id":1,"ok":true,"data":{...}}`。

实现要点：`print`/loguru 全部事件化；`api.base.tqdm` 换成会发进度事件的 shim；
`PROVIDER_REGISTRY["UI"]` 复用内核答案校验；`builtins.input` 桥接到弹窗；
`Cancelled(BaseException)` 让「停止」能穿透内核的 `except Exception`；
导入期临时 `chdir` 到 `base/` 以保证 `resource/font_map_table.json` 正常加载，
之后切回任务目录做隔离。

## 自检

```bat
python 自检.py
```

覆盖：档案默认值与校验、task.json/ini 往返、任务仓库增删复制、内核进程启动与
ping/错误回执、五个页面渲染（含 ✓ 复选框绘制、课程主从列表、考试列表）、重复课程回归、
考试题面解析（questionId/题型/选项/题量/链路）、三个弹窗构建、DeepSeek 模型字段与
`Tiku.query()` 缓存未命中回归。不联网。