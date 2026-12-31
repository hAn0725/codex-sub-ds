# Codex Desktop 的 GPT 与 DeepSeek 协作

GPT 主会话使用原有模型和登录。全局规则让 GPT 在适合的任务上自主选择是否调用 ds_orchestrator。每个 DS 任务运行一个独立的官方 Codex CLI。默认最多同时运行两个。没有常驻端口，子任务会按需短暂启用一个仅绑定 127.0.0.1、使用随机访问令牌的协议转换服务。

## 首次安装

适用于 Windows 和 Python 3.12。需要 Codex Desktop、Git、官方 Codex CLI 和 OpenDesign Router 密钥。桌面应用使用自带的 CLI。安装检查优先查找环境变量 `CODEX_APP_RUNTIME_CLI_PATH`，其次查找本地 `cli.path` 中的可执行文件路径，最后使用 npm 全局安装的 Codex CLI。

1. 在 PowerShell 中克隆仓库，进入一个打算长期保留的目录。

   ```powershell
   git clone https://github.com/hAn0725/codex-sub-ds.git
   cd codex-sub-ds
   .\install.cmd
   ```

2. 安装脚本创建虚拟环境、安装锁定的依赖，并在缺少 OpenDesign 密钥时打开本机录入窗口。确认保存后，脚本会备份并更新当前用户的 Codex 配置和全局指令。安装会影响所有桌面项目，委派的文本会发送给模型服务商。
3. 默认允许有条件使用付费官方备用。若只使用 OpenDesign，双击 **官方备用开关.cmd** 选择关闭，然后重启 Codex Desktop。

## 开始使用

1. 保留安装文件夹及 .venv，MCP 从这里启动。首次注册后用新建的本地 Codex Desktop 对话测试。如果看不到 ds_health，保存工作并完全退出再打开桌面应用。不要在其他任务进行时重启。
2. 在新会话输入“检查 ds_health，报告 desktop、模型窗口和密钥状态，不发起模型请求”。应看到 desktop 为 true、window 为 1048576、effort 为 max。直接双击 status.cmd 时命令行不是桌面客户端，desktop 为 False 属正常。Registered 表示已写入配置。Last desktop MCP start 表示检测到桌面宿主启动服务。只有真实调用 ds_submit 并取得任务编号才算派单。
3. 自动调度测试可以在临时空文件夹提出“请分别实现一个温度转换模块和一个无依赖的字符串清洗模块，给两个模块各写测试并运行，最后报告实际分工”。检查工具事件、任务状态、变更和测试结果。简单问题允许 GPT 自行解答。项目规则、客户端工具权限和会话指令仍然生效。
4. 直接说“这次只用 GPT”“本会话关闭 DS”“此项目停用 DS”或“恢复此项目的 DS”。会话级停用以 MCP 连接为界。项目停用使用同一绝对目录名。全局停用优先。已经发出的请求无法撤回。

## 渠道、费用和密钥

**双击 [官方备用开关.cmd](官方备用开关.cmd)**，用“开启官方备用”或“关闭官方备用”保存选择。默认开启有条件备用。打开窗口不会改变选择。首次更新后完全重启 Codex Desktop，确认 ds_health 有 official_backup 字段。后续开关变化在新版服务的下一次请求前检查，无法撤回已经发出的请求。设置文件位于用户目录的 AppData/Local/CodexDS/official-backup.json。

| OpenDesign 情况 | 开启官方备用 | 关闭官方备用 |
| --- | --- | --- |
| 正常 | OpenDesign | OpenDesign |
| 明确的余额或额度耗尽、服务停止或维护信号 | 尚无副作用且官方密钥可用时切换 | 停止 DS 并交回 GPT |
| 限流、普通 5xx、超时、断流、缺少密钥、鉴权或模型不匹配 | 禁止切换 | 禁止切换 |

不根据模糊错误猜测停服。只识别 provider_policy.py 中列出的明确错误码和少数精确余额提示。没有明确信号的停机也不会触发官方付费。快速连接失败、普通 429 或 503 最多在 OpenDesign 重试一次。长请求超时或中途断流不自动重放。已有变更、申请过 GPT 操作时先由 GPT 复核。

- 主渠道使用本机 VS Code 对应的 OpenDesign Router 入口 amr-link.open-design.ai。双击 OpenDesign-key.cmd，在掩码框粘贴该入口的完整密钥，核对字符数后选择“验证并保存”。窗口会对同一入口发送空请求检查认证错误，并回读保存的凭据。凭据名称为 CodexDS:opendesign。可在 Windows 凭据管理器里移除。密钥不应放在聊天、项目文件、命令行参数或 Git 中。
- 备用渠道读取 CodexDS:official 或已有 DEEPSEEK_API_KEY。如需更换可运行 .venv\Scripts\python.exe credentials.py official。密钥只给本机转发层使用，子 CLI 使用随机临时令牌。默认不读取 VS Code 的私有凭据库。
- 官方接口另行计费。单任务上限 30 分钟、20 轮。允许备用且有官方密钥时，从中为官方预留 10 分钟，主渠道最多运行 20 分钟。单纯用完主渠道时间不会切换。关闭官方备用后 OpenDesign 可用全部 30 分钟。disable.cmd 停用整个调度服务。
- Responses API 使用流式读取。收到完整结束事件并核对模型与工具后再向 CLI 交付结果，期间发送保活消息。Chat Completions 兼容路径仍按非流式处理。ds_status 的 requests 记录脱敏请求耗时、数据块数和可用的异常类型。
- 主渠道请求 deepseek-v4.1-flash-1214，Responses 不兼容时尝试 Chat Completions 转换。官方渠道每次启动使用公开价格页核对 deepseek-flash 的版本映射，页面格式变化可能导致停止。两个渠道都要求 max，窗口 1,048,576，自动压缩阈值 940,000，实际剩余空间还受系统指令和工具影响。没有对服务商内部参数的证明。
- OpenDesign-key.cmd 的初步验证不代表模型调用一定成功。录入后运行 .venv\Scripts\python.exe live_test.py 验证合成任务，可能计费。输出 provider 为 opendesign 且随后没有 official 回退，三个工具均 completed，并看到 End-to-end virtual copy passed 才算主渠道通过。

## 权限和数据边界

当前采用批准的混合降级模式。MCP 无法可靠还原父会话实时权限。子代理可在私有文本副本中列出、读取、暂存文件并请求 GPT 操作。没有直接的宿主 Shell、主项目文件访问或自动合并。权限由 GPT 调用自己的原生工具时执行。GPT 应使用授权的当前文件快照，包括未提交修改，敏感内容必须在提交前排除。模型收到的指令与副本内容会发到所选服务商。没有自动扫描所有密钥的保证。

原始目录无论是否使用 Git 都不会由子代理直接操作。每次派单由 GPT 提供必要的文本文件，适合代码与文档。这里的隔离是独立的文件映射，不能在其中直接构建完整仓库。构建、二进制文件、删除、重命名等由 GPT 在当前授权内处理。GPT 审查时先核对基线摘要和目录状态，再在独立临时副本中验证，最后应用获准修改。相同文件发生冲突时需要 GPT 手动整合。回传补丁仅用于审阅，最终内容以 ds_changes 指定 path 的分页结果为准。

任务索引、脱敏事件和未合并副本位于 %LOCALAPPDATA%\CodexDS。文本副本按当前 Windows 账户权限以明文保存。调用 ds_finish 后清理任务副本。取消、失败、连接断开时保留材料供本机核查，不自动重放，旧任务不会授权给新连接。未完成任务可在该目录按任务编号查看 base.json、copy.json 和 result.json，请勿上传整个目录。

## 维护

- status.cmd 查看安装、凭据可用状态和任务数。enable.cmd 与 disable.cmd 控制全局开关。disable 也会取消排队和运行任务。
- uninstall.cmd 停止调度并移除全局托管区块。仅移除本次托管内容，保留其他设置、备份、凭据和未合并成果。手工改过托管区块时脚本会停止以免覆盖。彻底卸载时先确认没有需要保留的任务，再自行清理凭据和本地项目。
- install.cmd 可重新注册。需要 Windows、Python 3.12、Codex Desktop 和官方 CLI。全局配置在 %USERPROFILE%\.codex 的 config.toml 和 AGENTS.md。备份在 %LOCALAPPDATA%\CodexDS\backups。修改本项目代码可能影响所有新对话。
- 离线测试运行 .venv\Scripts\python.exe -m unittest discover。安装后可用 host_test.py 验证官方 CLI 加载工具。此项使用本机模拟模型，仅调用健康检查。真实测试见上方 live_test.py。review_live.py --live 会对本项目的四个源文件执行两项计费审查，仅在需要真实复测时运行。
- 详见 [验证说明](VERIFICATION.md)。
