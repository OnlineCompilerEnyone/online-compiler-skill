# 固件编译

下文的 `$SKILL_DIR` 表示安装后的 `online-compiler` 目录。示例只做离线检查。提交时加 `--submit`，Windows 可用 `py -3` 和脚本绝对路径。

## Arduino

`OnlineCompilerEnyone/arduino-online-compiler` 的 `pio-compile.yml` 在 Ubuntu 运行 `pio run`，作业限时 25 分钟。

```bash
python3 "$SKILL_DIR/scripts/online_compiler.py" arduino ./blink --pio-version 6.1.18
python3 "$SKILL_DIR/scripts/online_compiler.py" arduino https://example.org/robot.zip
```

- 单文件模式把 `platformio.ini` 和 `src/main.cpp` 编码成 `encoded_ini`、`encoded_sketch`。缺少板卡时先从用户的硬件信息确定 board ID。裸 `.ino` 需要准备 PlatformIO 工程，转成 C++ 时处理 `Arduino.h` 和函数声明。
- 例如经典 UNO 可用下面的环境。必须有 `[env:名称]` 和 `platform`，显式声明的 `framework` 必须包含 `arduino`。使用 Registry 依赖。保持 `allow_remote_platform` 默认关闭，工作流会拒绝 `extra_scripts`、`platform_packages` 和远程 URL。`--pio-version` 控制 PlatformIO Core，省略时安装最新版。
- 多文件、附带头文件、本地库、`data/` 或自定义板卡时，使用根目录含 `platformio.ini` 的[完整工程包](#完整工程包)。

```ini
[env:uno]
platform = atmelavr
board = uno
framework = arduino
```

## ESP-IDF

`OnlineCompilerEnyone/idf-online-compiler` 的 `idf-compile.yml` 使用 `espressif/idf` 镜像运行 `idf.py build`，作业限时 30 分钟。

```bash
python3 "$SKILL_DIR/scripts/online_compiler.py" idf ./blink --target esp32s3 --idf-version v6.0.2
python3 "$SKILL_DIR/scripts/online_compiler.py" idf https://example.org/sensor.tar.gz
```

- 单源文件使用 `main/main.c` 或 `main/main.cpp`。脚本设置 `main_file` 和 `encoded_main`，C++ 入口写作 `extern "C" void app_main(void)`。工作流生成两个 CMake 文件，项目名为 `firmware`。
- 可选 `sdkconfig.defaults` 和 `main/idf_component.yml` 分别传为 `encoded_sdkconfig` 和 `encoded_manifest`。单文件清单仅支持 ESP Component Registry，禁用 `git`、`path`、`override_path`、`registry_url`、`service_url` 与 HTTP(S) 地址。核对组件和 IDF 版本是否兼容。
- `--target` 支持 esp32、esp32s2、esp32s3、esp32c2、esp32c3、esp32c5、esp32c6、esp32c61、esp32h2、esp32p4。单文件省略时固定为 esp32。工程包省略时沿用项目配置，显式传值会执行 `idf.py set-target` 并重建 sdkconfig。
- `--idf-version` 默认 `v6.0.2`，另可用存在的镜像标签，如 `v5.4.1`、`release-v5.5`、`latest`。需确认该版本支持目标芯片。
- 保留自定义 CMake、`sdkconfig`、`components/`、分区表或多源文件时，使用[完整工程包](#完整工程包)。根目录的 `CMakeLists.txt` 必须有 `project(...)`。云端会清除包中的 `build/`。

## 完整工程包

本地输入可完整表达时优先用单文件模式。额外文件或编码后输入超过 65,535 字符时，使用用户提供或授权的可直接下载的 ZIP 或 tar.gz 链接。没有合适链接时，先整理本地工程包并说明还需何种直链，不丢弃依赖、截断代码或擅自上传。

- 优先 HTTPS。无需登录，不能是预览页或带凭据的地址。直链传给 `project_url`，工作流优先使用，失败不会回退到 Base64。
- 下载最多 50 MiB，展开最多 200 MiB，最多 10,000 个条目。只含普通文件和目录，移除绝对路径、`..`、链接、版本库、构建缓存和密钥。入口在包根，或在唯一一层顶级目录下。

## 取回和核对

两个工作流都以 `firmware-<request_id>` 命名产物，保留 1 天。每次提交生成独立的 `artifact_password`，保存在本地结果目录的 `artifact-password.txt`。外层是 Actions ZIP，内层 `archive/firmware-<request_id>-password.zip` 带密码。脚本自动解到 `firmware/`，手动恢复可用支持密码的 unzip 或 7-Zip。

检查 `BUILD-INFO.txt` 和 `build.log`。Arduino 按环境查看 `<env>/flash_args.txt` 与 `.bin`、`.hex` 或 `.uf2`。IDF 在根目录查看 `flash_args.txt`、应用镜像、bootloader 和分区表。只有当实际生成了 `merged-0x0.bin` 且芯片匹配时才建议按说明写到 `0x0`。缺少合并镜像时使用清单中的分段地址，切勿把应用镜像直接当作合并镜像。
