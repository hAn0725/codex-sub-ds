# 验证说明

在 Windows 和 Python 3.12 上验证。运行下列离线测试不需要发送项目内容给模型。

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest discover
```

30 项测试覆盖配置的安装和还原、凭据读写模拟、并发隔离、取消与恢复、MCP 通信、模型强度、流式收包、错误分流和官方备用开关。安装和卸载演练使用临时目录。渠道故障使用模拟响应，不能覆盖服务商未来的错误格式。

## 实际调用

本项目的两项源文件审查使用官方 Codex CLI，通过 OpenDesign 请求 DeepSeek V4.1 Flash 1214 和 `max`。协议审查约 254 秒完成。调度审查首次断流，在确认没有副作用后手动补测，约 406 秒完成。两次成功审查都收到了修改建议。测试未验证完整的 1M 上下文容量或服务端内部推理强度。

如需复测，先阅读 README 中的数据边界和计费规则。以下命令会调用外部模型并可能收费。

```powershell
.\.venv\Scripts\python.exe live_test.py
.\.venv\Scripts\python.exe review_live.py --live
```

第一条使用合成代码。第二条发送本项目的 server.py、copytools.py、bridge.py 和 worker.py。运行前请确认文件中没有私密内容。独立脚本不能代替在桌面对话中检查实际工具事件。
