# ai_oni 项目约定

缺氧（Oxygen Not Included）mod：让大模型操控游戏。两种模式：操控玩家（下挖建指令、管理殖民地）、操控复制人（改写差事选择）。

## 结构

- `docs/PROTOCOL.md`：mod 与智能体之间的桥接协议，**唯一契约**。实现与它不一致时以它为准；要改行为先改它。
- `mod/`：游戏内 C# mod（.NET Framework 4.8，Harmony 2，`KMod.UserMod2`）。只做薄桥接：观测、动作、事件，不含任何大模型逻辑。
- `agent/`：外部 Python 进程。桥接客户端、模拟游戏服务、MCP 服务，以后还有决策循环。
- `tools/`：辅助工具。`dump_game_api.ps1` 在装有游戏的机器上把游戏类型的签名导出成文本。
- `.gameref/api/`（不入库）：从真实游戏程序集导出的类型签名，**游戏 API 的事实依据**。`types.txt` 是全部类型名，`<类型名>.txt` 是单个类型的完整成员签名。

## 硬性规则

- **主线程**：缺氧和 Unity 的 API 只能在游戏主线程调用。网络线程只做收发和排队，所有游戏读写通过主线程调度器执行。
- **游戏 API 隔离**：所有直接触碰游戏类型（`Grid`、`Components`、`SpeedControlScreen` 等）的代码只放在 `mod/src/GameApi/`。其余 C# 代码不得引用 `Assembly-CSharp`，这样游戏更新时只需改一处。
- **游戏 API 以签名文件为准**：写任何游戏调用之前，先在 `.gameref/api/` 里查到该类型和成员的真实签名，照着写。签名文件里没有的类型不要凭记忆写，在最终汇报里列出需要补充导出的类型名（加到 `tools/dump_game_api_types.list`）。
- **直接调用优先**：公开成员一律用强类型直接调用，让编译器把关。只有非公开成员才用反射或 Harmony，并且要缓存反射结果。
- **语义存疑要标注**：签名确认不了的语义（单位、是否从零开始、是否持久）在该行加 `// RUNTIME:` 注释，写明假设和在游戏里怎么验证。
- **mod 零第三方依赖**：只用 BCL、Unity、Harmony 以及游戏自带的 `Newtonsoft.Json`。
- **只监听回环地址**，不得绑定 `0.0.0.0`。
- **模拟服务与真实 mod 行为一致**：`agent/` 的测试全部跑在模拟游戏服务上，模拟服务必须严格按协议实现，包括错误码。

## Python

- Python 3.14，虚拟环境在 `agent/.venv`（依赖已装好：`mcp`、`pytest`、`pytest-asyncio`）。不要另建环境，沙箱里没有网络，不要尝试安装包。
- 运行测试：`agent/.venv/bin/python -m pytest agent/tests -q`
- 用 `asyncio`，带类型标注，标准库优先。
- `mcp` 包的 API 以 `agent/.venv` 里实际安装的版本为准，写之前先读它的源码确认，不要凭记忆。

## C#

- 目标框架是 `net48`：游戏自带的 `0Harmony.dll` 按 .NET Framework 4.8 编译，用 `net471` 会导致引用解析失败。
- 本机没有 dotnet 也没有游戏文件，**不能在本机编译**。编译在另一台装有游戏的 Windows 机器上由单独的步骤完成，编译结果会反馈回来。所以写的时候要逐个对照签名文件，不要依赖试错。
- 游戏在全局命名空间里定义了自己的 `Tuple<,>` 等类型，会压过 `System` 里的同名类型；用到 BCL 里容易重名的类型时写全名。
- 工程通过 MSBuild 属性 `GameLibsDir` 找游戏的 `Managed` 目录。

## 文档与语言

- 文档和面向用户的文字用中文，代码标识符和代码注释用英文。
- 不要提交 git，不要改 `docs/PROTOCOL.md`（发现协议有问题就在最终汇报里指出）。
