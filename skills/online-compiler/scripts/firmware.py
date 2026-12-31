"""Prepare the single-source inputs accepted by the two firmware workflows."""

import base64
import re
from pathlib import Path


TARGETS = ("esp32", "esp32s2", "esp32s3", "esp32c2", "esp32c3", "esp32c5",
           "esp32c6", "esp32c61", "esp32h2", "esp32p4")

_VERSIONS = {
    "arduino": r"[0-9]+\.[0-9]+(?:\.[0-9]+)?",
    "idf": r"v[0-9]+\.[0-9]+(?:\.[0-9]+)?(?:-(?:beta|rc|dev)[0-9]*)?|release-v[0-9]+\.[0-9]+|latest",
}


def validate_version(kind: str, value: str) -> None:
    if kind not in _VERSIONS or not re.fullmatch(_VERSIONS[kind], value):
        raise ValueError(f"{kind} 版本格式不正确")


def _check_ini(text):
    lines = [s for s in text.splitlines() if not s.lstrip().startswith((";", "#"))]
    if not any(re.match(r"\[env:[^\]]+\]", s) for s in lines):
        raise ValueError("platformio.ini 缺少 [env:名称] 段")
    if not any(re.match(r"\s*platform\s*=\s*[^\s;#]", s) for s in lines):
        raise ValueError("platformio.ini 缺少 platform")
    for line in lines:
        if re.search(r"^\s*(extra_scripts|platform_packages)\s*=|https?://", line, re.I):
            raise ValueError("默认工作流禁用 extra_scripts、platform_packages 和远程 URL")
        if re.match(r"\s*framework\s*=", line):
            if not re.search(r"\barduino\b", re.split(r"[;#]", line)[0], re.I):
                raise ValueError("framework 必须包含 arduino")


def _check_manifest(text):
    forbidden = r"""(?:^|[\s{,])['"]?(?:git|path|override_path|registry_url|service_url)['"]?\s*:|https?://"""
    for line in text.splitlines():
        if not line.lstrip().startswith("#") and re.search(forbidden, line, re.I):
            raise ValueError("idf_component.yml 只允许 ESP Component Registry 依赖")


def _check_cmake(files, main):
    # IDF regenerates both files. Only accept the ordinary single-source template.
    templates = {
        "CMakeLists.txt": (
            r"(?:cmake_minimum_required\s*\(\s*version\s+[0-9.]+\s*\)\s*)?"
            r"include\s*\(\s*\$env\{idf_path\}/tools/cmake/project\.cmake\s*\)\s*"
            r"project\s*\(\s*[\w.-]+\s*\)"
        ),
        "main/CMakeLists.txt": (
            r"idf_component_register\s*\(\s*srcs\s+" + re.escape(main)
            + r"(?:\s+include_dirs\s+\.)?\s*\)"
        ),
    }
    for name, pattern in templates.items():
        if name in files:
            text = files.pop(name).decode("utf-8-sig")
            compact = re.sub(r'#.*|"', "", text).strip()
            if not re.fullmatch(pattern, compact, re.I):
                raise ValueError(f"{name} 含自定义配置，请改用 project_url")


def _project_files(root, allowed):
    """Read only files sent to Actions and the two optionally checked CMake files."""
    ignored = {".git", ".github", ".vscode", ".idea", ".pio", "build", "dist", "docs"}
    files = {}

    def visit(folder):
        for path in folder.iterdir():
            name = path.relative_to(root).as_posix()
            if name in ignored or path.name in {".gitignore", ".gitkeep", ".DS_Store"}:
                continue
            if path.is_symlink():
                raise ValueError(f"不支持符号链接 {name}")
            if path.is_dir():
                visit(path)
            elif name in allowed and path.is_file():
                files[name] = path.read_bytes()
            elif not re.fullmatch(r"(README|LICENSE|CHANGELOG)(\.(md|txt|rst))?|.+\.md", path.name, re.I):
                raise ValueError(f"单文件模式无法包含 {name}，请改用 project_url")

    visit(root)
    return files


def local_inputs(kind: str, root: Path) -> dict:
    if root.is_symlink() or not root.is_dir():
        raise ValueError("请提供真实工程目录，不能使用符号链接")
    inputs = {}
    if kind == "arduino":
        fields = {"platformio.ini": "encoded_ini", "src/main.cpp": "encoded_sketch"}
        files = _project_files(root, fields)
        for name in fields:
            if not files.get(name):
                raise ValueError(f"缺少或空文件 {name}")
        _check_ini(files["platformio.ini"].decode("utf-8"))
    elif kind == "idf":
        fields = {"main/main.c": "encoded_main", "main/main.cpp": "encoded_main",
                  "sdkconfig.defaults": "encoded_sdkconfig",
                  "main/idf_component.yml": "encoded_manifest"}
        files = _project_files(root, {*fields, "CMakeLists.txt", "main/CMakeLists.txt"})
        sources = [name for name in ("main/main.c", "main/main.cpp") if name in files]
        if len(sources) != 1 or not files[sources[0]]:
            raise ValueError("需要唯一且非空的 main/main.c 或 main/main.cpp，多源文件请改用 project_url")
        inputs["main_file"] = Path(sources[0]).name
        _check_cmake(files, inputs["main_file"])
        _check_manifest(files.get("main/idf_component.yml", b"").decode("utf-8"))
    else:
        raise ValueError(f"不支持的固件类型 {kind}")
    for name, data in files.items():
        inputs[fields[name]] = base64.b64encode(data).decode("ascii")
    return inputs
