# Online Compiler

一个 Skill 调用 OnlineCompilerEnyone 的三个编译服务。告诉助手要编译的工程和目标平台，助手会检查输入、提交 GitHub Actions、等待构建并取回固件或程序。本地只需 Python 3.9+，无需安装对应编译工具链。

| 你可以这样说 | 使用的服务与来源 |
| --- | --- |
| 用 `$online-compiler` 在线编译这个 PlatformIO 工程，给我 UNO 的 HEX 文件。 | [arduino-online-compiler](https://github.com/OnlineCompilerEnyone/arduino-online-compiler/blob/4ee23d7543180a2f77cc41dc29f763469aede9d5/skill/arduino-online-compiler/SKILL.md) |
| 用 `$online-compiler` 检查这个 ESP32-S3 工程能否用 IDF v6.0.2 远程编译，先别上传。 | [idf-online-compiler](https://github.com/OnlineCompilerEnyone/idf-online-compiler/blob/e870f10ed15947b15b19cf30a7dd8c3d12507cb7/skill/idf-online-compiler/SKILL.md) |
| 用 `$online-compiler` 把这个 Rust 源码包编译成 Ubuntu 和 Windows 两份程序。 | [online-compiler-server](https://github.com/OnlineCompilerEnyone/online-compiler-server/blob/9299f4ef3e0674d4f280e21cbdf4b01843ca869e/skills/online-compiler-server/SKILL.md)（也支持 CMake） |

## 安装

在 Codex 中发送下面的指令，安装后重启 Codex。

> 请用 $skill-installer 安装 https://github.com/OnlineCompilerEnyone/online-compiler-skill/tree/main/skills/online-compiler

也可以将整个 [skills/online-compiler](skills/online-compiler) 目录复制到 `~/.codex/skills/`。只需安装这一个目录，三个上游 Skill 无需另装。入口是 [SKILL.md](skills/online-compiler/SKILL.md)。

## 本地预检

在本仓库根目录执行，按实际情况替换工程路径。默认不联网，也不需要令牌。

```bash
python3 skills/online-compiler/scripts/online_compiler.py arduino ./blink
python3 skills/online-compiler/scripts/online_compiler.py idf ./sensor --target esp32s3
python3 skills/online-compiler/scripts/online_compiler.py server ./tool --os both
```

实际构建时追加 `--submit`，使用已登录的 GitHub CLI、环境变量 `GH_TOKEN` / `GITHUB_TOKEN`，或按[模板](skills/online-compiler/github_action_token.env.example)配置本地令牌。目标编译仓库需授予 Actions 读写权限。无权限时可用 `--repo OWNER/REPO` 指向已启用对应工作流的兼容 fork（分支为 `main`）。

**公开仓库只应接收适合公开的源码和参数。** 本地 CMake / Rust 工程会发布到临时 Git 分支，还需 `--publish-source` 和 Contents 读写权限。清理分支无法撤销已公开的内容。已有公开源码包直链时可以直接使用它，避免创建分支。

更多细节见[固件编译说明](skills/online-compiler/references/firmware.md)和[桌面程序编译说明](skills/online-compiler/references/server.md)。在仓库根目录运行 `python3 -m unittest discover -s tests -v` 可进行离线测试。

本仓库按上表链接所示提交汇总。源码打包和临时分支流程参考了 Server 的 [ocs.py](https://github.com/OnlineCompilerEnyone/online-compiler-server/blob/9299f4ef3e0674d4f280e21cbdf4b01843ca869e/skills/online-compiler-server/scripts/ocs.py)，许可声明见 [NOTICE](skills/online-compiler/NOTICE)。
