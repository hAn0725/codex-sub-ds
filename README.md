# codex-sub-ds

**让 Codex Desktop 里的 GPT 把独立的编程任务交给 DeepSeek，再由 GPT 审查、测试和合并。**

这是一个面向 Windows 的社区项目。你继续在 Codex Desktop 里和 GPT 对话。本地 MCP 服务负责排队、启动独立的官方 Codex CLI 进程，并把 DeepSeek 的修改建议交回主会话。默认最多同时运行两个任务。

[安装](#安装) · [验证](#验证) · [使用示例](#使用示例) · [费用与备用渠道](#费用与备用渠道) · [常见问题](#常见问题) · [更新与卸载](#更新与卸载)

> [!IMPORTANT]
> 安装会更新当前用户的全局 Codex 配置，所有本地桌面项目都可能触发委派。任务指令和选中的文件内容会发送给 OpenDesign，符合备用条件时也可能发送给 DeepSeek 官方 API。两条渠道都可能计费。请先确认项目允许外发代码，切勿提交密钥、个人信息或受限材料。

## 工作方式

例如，修复一个 CSV 导入问题时，GPT 可以让一个子代理修改解析器，另一个独立编写回归测试。两个子代理各自处理一份文本副本，不会互相覆盖。GPT 收到差异后检查原文件是否变化，再验证修复并决定是否合并。

```mermaid
flowchart TD
    A["Codex Desktop · GPT 拆分任务"] --> B["本地 MCP 调度服务"]
    B --> C["Codex CLI · DeepSeek A<br/>修改解析器"]
    B --> D["Codex CLI · DeepSeek B<br/>编写回归测试"]
    C --> E["GPT 审查差异与冲突"]
    D --> E
    E --> F["按当前权限运行测试并合并"]
```

| 能力 | 当前实现 |
| --- | --- |
| 主会话 | 保留 GPT 登录和主模型设置，是否派单由 GPT 判断 |
| 子代理 | 每个任务独立运行 Codex CLI，使用 DeepSeek V4.1 Flash 1214 |
| 模型参数 | 请求 `max`，每个实例声明 1,048,576 token 窗口，自动压缩阈值为 940,000 |
| 文件与命令 | 子代理读取和暂存 GPT 提供的文本副本，可向 GPT 请求验证。宿主命令、实际项目写入和合并由 GPT 处理 |
| 进度 | 在主会话查看 MCP 工具调用、任务编号和结果。没有独立的原生子代理标签页 |

窗口大小是客户端配置。工具定义和历史记录会占用上下文，未验证极限容量或服务端内部推理强度。项目使用虚拟文件映射，不会自动创建完整 Git worktree。

## 安装

准备 Windows、Git、带 Tkinter 的 Python 3.12、Codex Desktop、官方 Codex CLI，以及适用于 `amr-link.open-design.ai` 的 OpenDesign Router 密钥。DeepSeek 官方密钥可选。

在 PowerShell 中选择一个可以长期保留项目的目录，运行以下命令。

```powershell
git clone https://github.com/hAn0725/codex-sub-ds.git
cd codex-sub-ds
python --version
.\install.cmd
```

1. 安装脚本创建 `.venv` 并安装 [锁定的依赖](requirements.txt)。若缺少 OpenDesign 密钥，在弹出的掩码输入框粘贴完整密钥，点击“验证并保存”。也可预先设置 `OPENDESIGN_API_KEY`。
2. 脚本备份并更新 `%USERPROFILE%\.codex\config.toml` 和 `AGENTS.md`，注册 `ds_orchestrator` 并添加[调度规则](rules.md)。已有其他 MCP 和主模型设置会保留。
3. 如果只想使用 OpenDesign，双击安装目录中的 **官方备用开关.cmd**，选择“关闭官方备用”。
4. 保存进行中的工作，完全退出并重开 Codex Desktop，然后新建一个本地项目对话。

请保留安装目录和 `.venv`。MCP 从这里启动，修改目录内的代码会影响后续对话。移动目录前请先卸载。

## 验证

先在桌面对话里发送这句话，仅做本机检查，不向 DeepSeek 发起请求。

> 请调用 ds_health，报告桌面身份、凭据是否可用、模型配置和备用开关，不要派发任务。

| 返回字段 | 预期结果 |
| --- | --- |
| `desktop` | `true` |
| `credentials.opendesign` | `true`，表示本机能读取凭据，实际鉴权仍需真实调用 |
| `stream`、`parallel` | `true`、`2` |
| `effort`、`window` | `max`、`1048576` |
| `official_backup` | 与开关选择一致。缺少该字段时请重启并检查版本 |

接着可以用一个空项目试跑。此步骤可能产生 API 费用。

> 请分别实现一个温度转换模块和一个字符串清洗模块，各写一组测试。把两项任务并行交给 DeepSeek，最后核对修改、运行测试，报告实际使用的渠道和任务编号。

查看是否出现两次成功的 `ds_submit`、两个不同的任务编号，以及 `ds_status` 和 `ds_changes` 的返回结果。两个任务的运行时间有交集，才能确认并行执行。更多测试见[验证说明](VERIFICATION.md)。

## 使用示例

正常使用时无需每次点名 DeepSeek。简单问题可能由 GPT 直接完成。可以用下面的说法控制委派范围。

| 想做什么 | 在对话中输入 |
| --- | --- |
| 只跳过当前任务 | 这次只用 GPT，不要调用 DS。 |
| 暂停当前连接 | 本会话停用 DS。 |
| 对某个项目停用 | 此项目停用 DS，其他项目保持原样。 |
| 恢复项目调度 | 恢复此项目的 DS。 |
| 检查运行中的任务 | 查看当前 DS 任务的进度、渠道和已报告用量。 |

会话设置随 MCP 连接结束而失效，项目设置按绝对路径保存。全局停用优先。取消任务无法撤回已经发送的内容或费用。

## 费用与备用渠道

OpenDesign 始终优先。**官方备用默认有条件开启**，需要另行配置官方密钥。双击 `官方备用开关.cmd` 可随时切换，后续请求会重新检查设置。关闭备用不影响 OpenDesign。

| OpenDesign 返回情况 | 允许官方备用 | 关闭官方备用 |
| --- | --- | --- |
| 正常 | 继续使用 OpenDesign | 继续使用 OpenDesign |
| 明确报告额度耗尽、余额不足、服务停止或维护 | 有官方密钥且没有待复核的操作时可切换 | 停止委派，交回 GPT |
| 普通限流、超时、断流、鉴权失败、缺少密钥、模型不匹配或含义不明的错误 | 不切换 | 不切换 |

只有[渠道策略](provider_policy.py)识别的明确错误信号才会触发付费备用。即使发生实际停机，缺少明确信号也不会切换。快速连接失败、普通 429 或 503 最多在 OpenDesign 重试一次。长请求超时或断流不自动重放。

- 每个任务最多 30 分钟、20 轮。启用备用且有官方密钥时，为官方预留 10 分钟，OpenDesign 最多使用 20 分钟。单纯达到时间上限不会转到官方。时间和轮次限制不能保证费用上限。
- OpenDesign 请求 `deepseek-v4.1-flash-1214`，优先使用流式 Responses API。兼容路径使用非流式 Chat Completions。官方渠道核对 `deepseek-flash` 的版本映射，无法确认时停止。
- 双击 `OpenDesign-key.cmd` 更换主渠道密钥。可选的官方密钥可通过 `DEEPSEEK_API_KEY` 或以下命令配置。请在本机输入，不要把密钥写进聊天、命令参数或 Git。

```powershell
.\.venv\Scripts\python.exe credentials.py official
```

## 数据与权限

- GPT 选择需要委派的文本文件，可能包含尚未提交的修改。工具无法保证自动识别所有敏感信息。对禁止外发的项目，请在提供任何项目内容前停用 DS。
- 子代理不能直接使用宿主 Shell 或改写主目录。GPT 应核对基线、检查补丁和冲突，在当前授权范围内执行命令。构建、二进制文件、删除与重命名由主会话处理。
- 本地 MCP 使用标准输入输出。每个子任务临时启动绑定到 `127.0.0.1` 的协议桥，子 CLI 使用临时令牌。通过录入工具保存的密钥位于 Windows 凭据管理器，名称为 `CodexDS:opendesign` 和 `CodexDS:official`。
- `%LOCALAPPDATA%\CodexDS` 保存任务索引、事件、配置备份和**明文文件副本**。完成审查后，`ds_finish` 清理对应副本。失败、取消或断开连接后可能保留材料，请勿上传整个目录。

## 常见问题

| 现象 | 处理方式 |
| --- | --- |
| 安装找不到 CLI | 安装脚本依次检查 `CODEX_APP_RUNTIME_CLI_PATH`、仓库根目录的 `cli.path` 和 npm 全局安装目录。可将官方 `codex.exe` 的绝对路径单独写入 `cli.path`，不加引号 |
| 有全局 `AGENTS.override.md` | 安装会停止。先检查其中的规则及用途，避免直接覆盖原有配置 |
| `status.cmd` 显示 `desktop: False` | 普通终端下属于正常现象。检查 `Registered`，再到桌面对话调用 `ds_health` |
| 401 或密钥不可用 | 核对 OpenDesign Router 入口并重新运行 `OpenDesign-key.cmd`。VS Code 内部密钥引用不能直接使用 |
| 任务等待 GPT | 查看 `ds_status` 返回的请求，核对变更后由 GPT 用 `ds_reply` 回传结果 |
| 断流或任务中断 | 先检查暂存修改和已执行操作，再决定是否重试，避免重复执行或重复计费 |

## 更新与卸载

更新前等待任务结束，检查准备引入的代码。运行 `git pull --ff-only` 后重新执行 `install.cmd` 并重启桌面应用。重新安装会启用全局调度。

| 本地脚本 | 用途 |
| --- | --- |
| `status.cmd` | 查看注册、凭据可用性、任务数和全局状态 |
| `disable.cmd` / `enable.cmd` | 停用或恢复全部 DS 调度。停用时也取消排队及运行中的任务 |
| `官方备用开关.cmd` | 单独控制是否允许官方付费备用 |
| `uninstall.cmd` | 停止调度并移除本项目写入的托管配置 |

卸载会保留备份、凭据和未合并的成果。手工编辑过托管区块时，脚本可能停止以保护现有配置。确认没有需要保留的内容后，再删除安装目录、相关 Windows 凭据和本地任务数据。
