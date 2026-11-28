# MC 聊天朗读（网易版《我的世界》基岩客户端）

把游戏聊天栏里的消息用神经网络语音念出来，只念汉字、会念玩家名字、同一句 8 秒内不重复，制作和运行都不碰游戏本体。

> 适配对象：Windows 上的网易《我的世界》中国版基岩客户端（进程 `Minecraft.Windows`，聊天栏在屏幕**左上角**）。国际版基岩、Java 版聊天位置和取字方式不同，需要自己用 `校准.bat` 重新标定区域。

## 特性

- **不注入、不读内存、不改游戏文件**：只对屏幕上一小块区域做截图 + 本地 OCR，游戏检测不到异常
- **声音好听**：微软 Edge 神经网络语音（默认 `zh-CN-XiaoxiaoNeural` 晓晓），离线可降级到系统语音
- **只读汉字**：英文、数字、符号、方括号、指令、坐标一律丢弃；玩家名字里的英文/数字会保留读出
- **重复降频**：`dedup_seconds`（默认 8 秒）内同一句只念一次，近似重复、刷屏消息自动闭嘴
- **随游戏启动、不开机自启**：从桌面/开始菜单入口进游戏时朗读器自动起来；游戏退出 5 分钟后自己退出
- **低占用**：用「细小白色笔画」信号做变化检测，画面没变就不跑 OCR；进程与 OCR 线程优先级压到 `BELOW_NORMAL`；只在游戏前台工作

## 环境要求

- Windows 10/11（需要已安装「中文（简体）」OCR 语言包，`C:\Windows\OCR\zh-cn` 存在即可）
- Python 3.8+ 64 位

```bash
pip install edge-tts pygame rapidocr-onnxruntime pillow pycaw comtypes
```

可选（用系统 OCR 兜底时）：

```bash
pip install winrt-runtime winrt-Windows.Media.Ocr winrt-Windows.Globalization winrt-Windows.Graphics.Imaging winrt-Windows.Storage.Streams
```

## 快速开始

1. 装依赖（上面的 pip 命令）
2. 双击 `试听.bat "测试一下"` 确认有声音
3. 进游戏，双击 `启动朗读.bat`，聊天栏有人说话就会念
4. 想让朗读器跟着游戏自动起来：双击 `启用跟随启动.bat`
   - 会生成「我的世界（带朗读）」桌面快捷方式和改过的开始菜单入口，并**移除任何开机自启项**
   - 想还原：双击 `关闭跟随启动.bat`

## 文件说明

| 文件 | 作用 |
| --- | --- |
| `朗读主程序.py` | 主程序：抓屏 → 变化检测 → OCR → 清洗 → 去重 → 语音播报 |
| `校准聊天区域.py` / `校准.bat` | 聊天位置对不上时，用它看实际截图与识别结果，再改 `region` |
| `跟随启动.py` | 生成「先起朗读器、再起游戏」的启动入口 |
| `安装.py` | 兼容入口，等价于 `跟随启动.py` |
| `启动朗读.bat` / `停止朗读.bat` | 手动启停 |
| `诊断.bat` | 打印检测到的游戏、截取区域、当前能识别到什么 |
| `试听.bat` | 单独试听当前音色 |

运行后会自动生成：`config.json`（配置）、`logs/`（日志）、`cache_voice/`（语音缓存）、`run.pid`。

## 配置

改 `config.json` 保存即生效（程序热加载）。常用项：

| 键 | 说明 |
| --- | --- |
| `region` | 聊天栏相对游戏窗口的位置，默认左上角 `x 0%→46%`、`y 0%→32%` |
| `left_margin_ratio` | 只认从左边距起头的行，用来排除弹窗/表单文字（默认 0.10） |
| `game_exe` | 游戏进程名，默认 `Minecraft.Windows.exe` |
| `game_launcher` / `game_path` | 随游戏启动时先拉起哪个程序（启动器优先） |
| `ocr_backend` | `auto`（优先 RapidOCR）/ `rapid` / `win` |
| `upscale` | OCR 前放大倍数，默认 2 |
| `scan_interval_ms` / `ocr_min_interval_ms` | 截图间隔 / 两次 OCR 最小间隔 |
| `bright_pixel_min` / `signature_diff_threshold` | 变化检测阈值，调大更省 CPU、更迟钝 |
| `foreground_only` | 只在游戏前台工作，默认 `true` |
| `voice` | 音色，默认 `zh-CN-XiaoxiaoNeural`；可选 `XiaoyiNeural`、`YunxiNeural`、`YunjianNeural`、`YunyangNeural`、`YunxiaNeural` |
| `rate` / `volume` / `pitch` | 语速 / 音量 / 音调，如 `-5%`、`-25%`、`+0Hz` |
| `dedup_seconds` | 同一句多久内不重复念，默认 8 秒 |
| `read_player_names` | 是否念玩家名字，默认 `true` |
| `spam_window_seconds` / `spam_max_times` | 刷屏抑制窗口与次数上限 |
| `ignore_keywords` | 含这些词的整行不念 |
| `exit_after_game_gone_seconds` | 多久见不到游戏就自动退出，默认 300 秒 |

## 常见问题

**念不出来？** 先跑 `诊断.bat`，看三件事：① 有没有检测到游戏进程；② 截取区域里有没有字；③ 日志里是被识别到了但被过滤（`跳过(...)`），还是压根没命中。网易版聊天栏在左上角，如果你改过分辨率/窗口模式，用 `校准.bat` 重新标定 `region`。

**能不能直接读聊天日志文件？** 不能。这类客户端聊天内容不落盘（`debug.log`、`bin\logs\*.log` 里只有引擎和 CEF 日志），所以只能读屏 + OCR。

**系统音量被改小了？** 见 `朗读主程序.py` 里的 pycaw 调用，本项目默认不修改系统音量；如你的版本有调整，删掉对应代码即可。

**会不会影响帧数？** 设计目标是尽量不抢资源：只在游戏前台抓一小块屏幕、画面没变化就不跑 OCR、OCR 最小间隔 900ms、线程优先级压到 `BELOW_NORMAL`。实测稳态约 3% 单核、120MB（OCR 引擎加载后），游戏不在时约 50MB 并会自动释放引擎。

## 目录结构

```
朗读主程序.py               主程序
校准聊天区域.py         区域校准
跟随启动.py             随游戏启动的入口生成
安装.py                 兼容入口
使用说明.md             面向用户的中文说明
*.bat                   各种双击入口
配置示例.json     配置样例（首次运行会生成 config.json）
```

## 许可

MIT。仅供个人辅助阅读游戏聊天使用，请遵守游戏与平台的使用条款。


## 控制面板

双击桌面「朗读控制面板」或运行 打开控制面板.bat，会用默认浏览器打开本机面板（http://127.0.0.1:8765）。

- 启动 / 停止朗读、试听一句
- 跟随游戏启动开关（开启时会弹一次管理员授权，点 是 即可）
- 音量、语速、音调三个滑块
- 时间参数：扫描间隔、识别最短间隔、同一句多久可再念、刷屏窗口与次数、排队上限、屏幕文字扫描与去重、单次字数、没游戏多久自动退出
- 实时状态（朗读器 / 游戏 / 跟随启动）与最近日志

面板里的改动会自动写进 config.json，朗读器 1 秒内热加载，不用重启。
