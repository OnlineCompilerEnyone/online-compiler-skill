#!/usr/bin/env python3
"""Prepare and optionally run the OnlineCompilerEnyone workflows."""
import argparse
import io
import json
import os
import re
import secrets
import sys
import urllib.parse
import zipfile
from contextlib import nullcontext
from pathlib import Path, PureWindowsPath

from firmware import TARGETS, local_inputs, validate_version
from github_actions import GitHub, dispatch, extract_zip, wait_for_artifact
from source_archive import pack, published

REPOS = {"arduino": "arduino-online-compiler", "idf": "idf-online-compiler",
         "server": "online-compiler-server"}
FIRMWARE = {"arduino": "pio-compile.yml", "idf": "idf-compile.yml"}


def arguments(argv):
    parser = argparse.ArgumentParser(description="默认离线预检。加 --submit 提交到 GitHub Actions 并取回产物。")
    sub = parser.add_subparsers(dest="kind", required=True)
    for kind, repo in REPOS.items():
        p = sub.add_parser(kind, help=repo)
        p.add_argument("source", help="工程根目录或 HTTP(S) 源码包直链")
        p.add_argument("--repo", default=f"OnlineCompilerEnyone/{repo}", help="目标仓库 OWNER/REPO，使用 main")
        p.add_argument("--out", type=Path, default=Path("dist"), help="本地结果根目录，默认 dist")
        p.add_argument("--submit", action="store_true", help="向目标仓库提交并等待结果")
        if kind == "arduino":
            p.add_argument("--pio-version", help="PlatformIO Core 版本")
        elif kind == "idf":
            p.add_argument("--target", choices=TARGETS)
            p.add_argument("--idf-version", help="espressif/idf 镜像标签")
        else:
            p.add_argument("--type", choices=["auto", "cmake", "rust"], default="auto")
            p.add_argument("--os", choices=["ubuntu", "windows", "both"], default="ubuntu")
            p.add_argument("--src-name", default="", help="远端下载时使用的文件名")
            p.add_argument("--build-args", default="", help="CMake 配置或 cargo build 额外参数")
            p.add_argument("--out-dir", default="", help="远端产物目录，相对工程根")
            p.add_argument("--publish-source", action="store_true", help="允许将本地包发布到临时 Git 分支")
            p.add_argument("--keep-branch", action="store_true", help="保留临时源码分支")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repo, re.ASCII) or ".." in args.repo:
        parser.error("--repo 应为 OWNER/REPO")
    return args


def source_url(source):
    if "://" not in source:
        return None
    url = urllib.parse.urlsplit(source)
    if url.scheme not in ("http", "https") or not url.hostname or url.username is not None:
        raise ValueError("需要不含登录信息的 HTTP(S) 源码包直链。")
    if url.fragment or any(c.isspace() for c in source):
        raise ValueError("请去掉 URL 片段并编码空白字符。")
    if any(re.search(r"token|secret|key|sig(nature)?$|password|credential", key, re.I)
           for key, _ in urllib.parse.parse_qsl(url.query)):
        raise ValueError("源码包地址会出现在运行信息中，请使用不含凭据的直链。")
    return source


def server_type(root, kind):
    markers = {"cmake": "CMakeLists.txt", "rust": "Cargo.toml"}
    found = [key for key, marker in markers.items() if (root / marker).is_file()]
    if kind == "auto" and len(found) == 2:
        raise ValueError("同时发现 CMake 和 Rust，请用 --type 指定。")
    if not found or (kind != "auto" and kind not in found):
        raise ValueError("请指定含 CMakeLists.txt 或 Cargo.toml 的工程根目录。")
    kind = found[0] if kind == "auto" else kind
    if kind == "cmake":
        cmake = root / markers[kind]
        if cmake.is_symlink():
            raise ValueError("工程入口不能是符号链接。")
        if "tools/cmake/project.cmake" in cmake.read_text(errors="replace"):
            raise ValueError("检测到 ESP-IDF 工程，请使用 idf 子命令。")
    return kind


def prepare(args, rid, url):
    """Produce one dispatch per platform, without contacting GitHub."""
    root = Path(args.source)
    if args.kind in FIRMWARE:
        fields = {"project_url": url} if url else local_inputs(args.kind, root)
        version = args.pio_version if args.kind == "arduino" else args.idf_version
        if version:
            validate_version(args.kind, version)
            fields["pio_version" if args.kind == "arduino" else "idf_version"] = version
        if args.kind == "idf" and args.target:
            fields["target"] = args.target
        fields.update(request_id=rid, artifact_password=secrets.token_hex(16))
        if len(json.dumps(fields)) > 65535:
            raise ValueError("编码后超出 Actions 输入限制，请改用 project_url。")
        return [("firmware", FIRMWARE[args.kind], fields)], None

    if args.src_name and not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]*", args.src_name):
        raise ValueError("--src-name 必须是简单的文件名。")
    out_dir = PureWindowsPath(args.out_dir)
    if out_dir.anchor or ".." in out_dir.parts or ":" in args.out_dir:
        raise ValueError("--out-dir 必须位于工程根目录内。")
    archive = None
    kind = args.type
    if not url:
        if root.is_symlink() or not root.is_dir():
            raise ValueError("请提供真实工程根目录。")
        kind = server_type(root, kind)
        archive = pack(root)
    platforms = ("ubuntu", "windows") if args.os == "both" else (args.os,)
    jobs = []
    for platform in platforms:
        inputs = dict(project_type=kind, request_id=f"{rid}-{platform}", src_name=args.src_name,
                      build_args=args.build_args, out_dir=args.out_dir, src_url=url or "")
        jobs.append((platform, f"compile-{platform}.yml", inputs))
    return jobs, archive


def run_job(api, platform, workflow, inputs, dest):
    rid = inputs["request_id"]
    if platform == "firmware":
        names = [f"firmware-{rid}"]
    else:
        types = ("cmake", "rust") if inputs["project_type"] == "auto" else [inputs["project_type"]]
        names = [f"output-{rid}-{platform}-{kind}" for kind in types]
    run_id = dispatch(api, workflow, inputs)
    artifact = wait_for_artifact(api, run_id, names)
    if platform == "firmware":
        api.download(artifact, dest / "archive")
        inner = dest / "archive" / f"firmware-{rid}-password.zip"
        extract_zip(inner, dest / platform, inputs["artifact_password"].encode())
    else:
        api.download(artifact, dest / platform)
    print(f"已下载并解压到 {dest / platform}")


def main(argv=None):
    args = arguments(argv)
    rid = secrets.token_hex(12)
    url = source_url(args.source)
    jobs, archive = prepare(args, rid, url)
    print(f"目标仓库 {args.repo} @ main")
    for platform, workflow, inputs in jobs:
        print(f"{workflow}  输入字段 {', '.join(inputs)}")
        if args.submit:
            print(f"request_id={inputs['request_id']}", flush=True)
    if args.kind == "idf":
        target = args.target or ("沿用工程配置" if url else "esp32")
        print(f"目标 {target}，ESP-IDF {args.idf_version or 'v6.0.2'}，"
              f"入口 {jobs[0][2].get('main_file', '完整工程包')}")
    elif args.kind == "arduino":
        print(f"PlatformIO Core {args.pio_version or '最新版'}，"
              f"输入 {'完整工程包' if url else 'platformio.ini + src/main.cpp'}")
    else:
        print(f"工程类型 {jobs[0][2]['project_type']}，平台 {args.os}")
    if archive:
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            print(f"源码包共 {len(z.namelist())} 个文件，{len(archive)} 字节。")
            if not args.submit:
                print("仅在指定 --submit --publish-source 后才会公开到临时分支。请核对文件清单。")
                for name in z.namelist():
                    print(f"  {name!r}")
    if not args.submit:
        if url:
            print("直链内容由 runner 在提交后检查。")
        print("仅本地预检，未联网、上传或触发工作流。")
        return 0
    if archive and not args.publish_source:
        raise ValueError("本地源码将公开到 Git 分支。得到明确授权后再加 --publish-source。")

    api = GitHub(args.repo)
    dest = args.out.resolve() / rid
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    if args.kind in FIRMWARE:
        password_path = dest / "artifact-password.txt"
        with open(password_path, "x", opener=lambda p, f: os.open(p, f, 0o600)) as f:
            f.write(jobs[0][2]["artifact_password"] + "\n")
        print(f"本次固件压缩包密码已存入 {password_path}")
    if archive:
        print(f"临时源码分支 ci-src-{rid}", flush=True)
    source = published(api, rid, archive, args.keep_branch) if archive else nullcontext(url)
    failed = False
    with source as link:
        for platform, workflow, inputs in jobs:
            if archive:
                inputs["src_url"] = link
            try:
                run_job(api, platform, workflow, inputs, dest)
            except (RuntimeError, OSError, ValueError, zipfile.BadZipFile) as error:
                print(f"{platform} 处理失败，{error}", file=sys.stderr)
                failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError, zipfile.BadZipFile) as error:
        sys.exit(f"错误，{error}")
