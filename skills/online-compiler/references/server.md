# CMake 和 Rust 编译

`OnlineCompilerEnyone/online-compiler-server` 使用 GitHub Actions 生成 Release 产物。只支持常规 CMake 工程和 Rust Cargo 工程。含 `IDF_PATH` 与 `project.cmake` 的工程走 [ESP-IDF](firmware.md#esp-idf)。

| `--os` | 工作流 | Runner | 作业时限 |
| --- | --- | --- | --- |
| `ubuntu`（默认） | `compile-ubuntu.yml` | ubuntu-24.04 | 40 分钟 |
| `windows` | `compile-windows.yml` | windows-2025 | 45 分钟 |
| `both` | 依次调用以上两个工作流 | 各自独立 | 分别计算 |

## 选择来源

以下命令的 `$SKILL_DIR` 是安装后的 `online-compiler` 目录。Windows 可用 `py -3` 和脚本绝对路径。示例默认仅预检。

```bash
python3 "$SKILL_DIR/scripts/online_compiler.py" server https://example.org/tool.zip --type rust --os both
python3 "$SKILL_DIR/scripts/online_compiler.py" server ./desktop --os windows --build-args="-A x64"
```

**已有直链**时优先使用用户授权的可公开下载的 ZIP、tar.gz 或 tar.xz，最大 100 MiB，提交追加 `--submit`。链接作为 `src_url` 会出现在日志中，不能带凭据。使用公开仓库的源码归档或可信对象存储，避免 Catbox / Litterbox，Server 上游报告过下载失败。建议让入口文件直接位于根目录或唯一一层顶级目录下。

**本地工程**要指向准确的工程根目录。预检会生成内存 ZIP 并显示文件清单。打包会跳过常见缓存、构建目录及部分敏感文件。装有 Git 时还会应用工程内各级 `.gitignore` 规则。未安装 Git 时会提示规则未生效。逐项检查，特别留意内部源码、密钥、私有依赖和无关文件。若需删减，先在独立目录准备可公开的副本。

只有获准把本地源码公开发布到目标仓库后，才可在本地工程命令追加 `--submit --publish-source`。脚本通过 GitHub Git API 创建 `ci-src-<id>` 分支，两个平台共用同一提交的 raw 直链。仓库需允许匿名下载。默认结束时清理本次创建的分支，删除后提交和缓存仍可能可见。只有用户要求保留时才加 `--keep-branch`。如遇清理告警或进程中断，核对本次分支和提交归属，避免清理其他任务的分支。

## 编译参数和产物

- `--type auto|cmake|rust` 对应 `project_type`。CMake 需要 `CMakeLists.txt`，Rust 需要 `Cargo.toml`。本地两者共存时显式选择。直链的 auto 由 runner 检测，优先匹配 CMake。多项目归档应先明确目标子项目。
- `--src-name project.zip` 对应 `src_name`，用于直链缺少合适的文件名时。`--build-args` 透传到 CMake 配置阶段或 `cargo build --release`，例如 `--build-args="--features cli"`。按空白拆分，避免依赖复杂引号。
- `--out-dir` 即远端 `out_dir`，指定要收集的相对工程路径，其内容直接放在产物根目录。`--out` 指定本地结果根目录。
- 每个平台的 request_id 为 `<id>-<os>`。产物名为 `output-<request_id>-<os>-<实际类型>`，如 `output-abc-ubuntu-ubuntu-rust`，保留 7 天。脚本将它们分别解至 `<out>/<id>/ubuntu/` 或 `<out>/<id>/windows/`。
- 核对 `BUILD-INFO.txt`、`build.log` 和实际目标文件。默认在 `bin/` 找可执行文件或库。Rust 收集 release 顶层文件，CMake 匹配不到目标时可能回退到 `build/`。只看到日志时不要宣称已经取得程序。Windows 部署另需核对运行库和 DLL。
