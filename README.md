# <img src="assets/stressterm.png" width="48" height="48" align="center" alt="Icon" /> StressTerm

一个面向自动化脚本压测与长时间稳定性测试的桌面终端工具，基于 Python 与 Tkinter 构建（零第三方运行时依赖）。当前版本已支持异常自动保留、右下角实时运行时间与进度估算、自定义词条数值监控、词条实时过滤、退出自动暂停与断点续跑，以及独立设置窗口。

[GitHub Releases 下载最新版](https://github.com/sekior11/StressTerm/releases)

![StressTerm Screenshot](assets/screenshot-main.png)

## 简介

StressTerm 专为嵌入式联调、App 自动化压测（如 ADB/UiAutomator 稳定性脚本）、接口压力测试与长耗时批量脚本场景打造。常规终端在高速输出日志时，关键报错极易被瞬间刷屏淹没，且缺少指标统计与断点暂停能力。StressTerm 在同一界面中集成：

- 左侧主终端实时流式输出与 STDIN 交互
- 词条实时包含 / 排除过滤与视图快捷切换
- 右上角异常自动保留区（支持双击定位到主终端对应行）
- 右中部自定义词条监控面板（自动提取后置数值与阈值告警）
- 右下角实时运行计时器、进度条与 ETA 预估
- 系统级进程树暂停 / 恢复与退出断点续跑
- 独立设置窗口（含个人 GitHub 主页入口）

## 当前功能

### 异常自动保留

- 内置 `ERROR` / `EXCEPTION` / `TIMEOUT` / `CRASH` 及中文 `致命/异常` 等默认规则，并自动跟踪 Python 多行 `Traceback` 上下文及进程非零退出码（`EXIT_CODE`）
- 命中异常的日志自动携带时间戳、行号与规则标签保留至右侧「异常自动保留」面板，不被主终端高频滚屏冲走
- 双击右侧任意异常条目，左侧主终端自动跳转并高亮定位到对应行（即使该行当前被过滤隐藏，也会自动切回全部日志并定位）
- 支持通过「规则设置」弹窗增删、启用/禁用自定义文本或正则异常规则

### 实时运行时间与执行进度

- 右下角固定 `RUNTIME` 状态卡片，实时显示状态徽章、`HH:MM:SS.d` 高精度计时器、进度条、百分比与剩余时间预估（ETA）
- 自动解析脚本标准输出 / 错误输出中的多种进度标记，例如：
  - `[12/40]`、`(12/40)`、`[    1/50 | 总运行 00:00:05]`
  - `Step 3 of 10`、`Progress: 45.5%`、`75%|██████| 15/20`
- 支持顶部设置「循环轮次」，按已完成轮次与当前轮次进度实时汇总多轮压测总进度

### 自定义词条监控值

- 可在运行前或运行中动态添加监控词条（普通关键字或带捕获组的正则表达式）
- 添加普通关键字（如 `latency`、`qps`、`平均进入`）时，自动提取词条后的数值（兼容 `=`、`:` 或空格分隔）
- 实时统计每个词条的：**当前值、命中次数、最小值 / 最大值 / 均值**
- 支持配置告警阈值（如 `>150`、`<=10`、`!=0`），超限时自动标红提示
- 支持从左侧主终端划词右键直接「添加到词条监控」，也支持双击监控行快速过滤相关日志

### 词条过滤与终端交互

- 支持实时**包含过滤**与**排除过滤**（例如排除高频 `[DEBUG]` / `heartbeat` 心跳），支持正则表达式与忽略大小写
- 顶部提供分段视图切换：**全部日志 / 仅看异常 / 仅看监控**；过滤仅作用于视图层，不会丢弃底层日志缓冲区
- 支持「自动滚屏」开关、行号统计、选中文本右键复制或快捷过滤，以及底部 `STDIN ›` 向运行中的交互脚本发送输入

### 退出自动暂停与断点续跑

- 基于文件流尾随读取（`.stressterm_session/stdout.log`、`stderr.log`）与系统级进程树挂起（Windows `NtSuspendProcess` / `NtResumeProcess`）
- 顶部提供「⏸ 暂停 / ▶ 继续」控制；开启设置中的「退出应用时自动暂停」后，任务运行中直接关闭窗口会自动冻结整个子进程树并保存断点会话（`stressterm_session.json`）
- 下次重新打开应用时，自动恢复历史日志、异常保留记录、词条统计、已用时间与进度条，并唤醒原挂起进程继续执行
- 点击「⏹ 停止」可彻底终止运行中或暂停中的进程树并清理会话断点

### 设置与报告导出

- 独立设置窗口（`设置` 按钮或 `Ctrl + ,`）支持配置退出自动暂停开关、最大内存日志保留行数，以及展示 GitHub 图标与个人主页链接（支持浏览器跳转、一键复制与自定义链接）
- 支持「保存配置」与「导出报告」（导出包含运行时间、进度、词条监控汇总、异常保留列表与完整终端日志的 `.txt` 报告）

## 项目结构

```text
StressTerm/
├── main.py                  # 程序入口（支持 --cmd / --cwd / --autorun）
├── demo_stress_test.py      # 演示压测脚本（模拟进度、指标波动、高频心跳与异常）
├── build_exe.bat            # Windows 单文件 EXE 打包脚本
├── start_stressterm.bat     # Windows 快捷启动脚本
├── assets/
│   ├── stressterm.ico       # 应用图标
│   ├── stressterm.png       # README 展示图标
│   ├── github-icon.svg      # 设置窗口 GitHub 矢量图标
│   └── screenshot-main.png  # 主界面预览截图
├── stressterm/
│   ├── __init__.py
│   ├── engine.py            # 日志引擎、异常检测、词条监控、过滤与进程流控制
│   ├── proc_utils.py        # Windows 进程树挂起、恢复、句柄保活与终止工具
│   └── ui.py                # Graphite & Safety-Orange 深色桌面界面
└── tests/
    └── test_engine.py       # 核心引擎、进程挂起续跑与 UI 冒烟测试
```

## 本地运行

环境要求：Python 3.10+（推荐 Python 3.12+ / 3.15，内置 Tkinter，无需安装第三方运行库）。

```bash
python main.py
```

也支持通过命令行参数预填并自动启动目标脚本：

```bash
python main.py --cwd "C:\path\to\scripts" --cmd "python .\app_stress_test.py" --autorun
```

## 打包为 EXE

安装打包依赖：

```bash
pip install pyinstaller
```

运行打包脚本：

```bash
build_exe.bat
```

构建完成后会在 `dist/` 目录生成独立单文件可执行程序 `dist\StressTerm.exe`。

## 配置说明

程序会在同级目录自动读写配置与断点文件：

- `stressterm_config.json`：命令历史、工作目录、异常规则、自定义词条、过滤条件与个人设置
- `stressterm_session.json` & `.stressterm_session/`：暂停断点会话快照与输出流缓存（正常停止或执行完成后自动清理）

## 测试

运行全套单元测试与 UI 生命周期测试：

```bash
python -m unittest discover -s tests -v
```

## 适用场景

- Android / 嵌入式设备自动化稳定性压测（如 `adb` 长稳脚本）
- 需要从大量冗余日志中实时拎出 `ERROR` / `Traceback` 的脚本调试
- 需持续监控耗时、QPS、温度、内存等数值指标并设阈值告警的场景
- 需要临时退出终端并在之后无缝继续压测进度的长耗时任务

## License

MIT
