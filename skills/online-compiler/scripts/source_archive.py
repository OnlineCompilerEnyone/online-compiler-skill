"""Local Server projects. Adapted from online-compiler-server's ocs.py (see NOTICE)."""
import base64
import io
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from contextlib import contextmanager

SKIP = {".git", ".svn", ".hg", ".cache", ".pio", "__pycache__", ".venv",
        "node_modules", "build", "target", "dist", ".ssh", ".aws", ".gnupg"}
PRIVATE = {"github_action_token.env", "artifact-password.txt", ".npmrc", ".netrc",
           "id_rsa", "id_ed25519", "credentials", "credentials.toml", "secrets.yaml"}


def ignored_files(root):
    """Apply nested .gitignore rules even to projects without a Git repository."""
    if not shutil.which("git"):
        print("本机没有 Git，未应用 .gitignore，请逐项核对源码清单。", file=sys.stderr)
        return set()
    with tempfile.TemporaryDirectory() as scratch:
        # An isolated Git directory avoids changing the source tree or its index.
        subprocess.run(["git", "init", "-q", "--bare", "--template=", scratch], check=True)
        raw = subprocess.check_output([
            "git", f"--git-dir={scratch}", f"--work-tree={root.resolve()}",
            "ls-files", "--others", "--ignored", "--exclude-per-directory=.gitignore",
            "--directory", "-z",
        ])
    return {os.fsdecode(p).rstrip("/") for p in raw.split(b"\0") if p}


def pack(root):
    """Package a chosen project without following links."""
    try:
        ignored = ignored_files(root)
    except subprocess.CalledProcessError:
        raise ValueError("Git 无法核对 .gitignore，未打包，请检查工程目录。") from None
    buf = io.BytesIO()

    def add(folder):
        for path in sorted(folder.iterdir()):
            name = path.name.lower()
            rel = path.relative_to(root).as_posix()
            if rel in ignored or name in SKIP or name in PRIVATE or name.startswith(".env"):
                continue
            if path.suffix.lower() in {".pem", ".key", ".p12", ".pfx", ".env", ".pyc"}:
                continue
            if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
                raise ValueError(f"拒绝打包符号链接或联接点 {path}")
            if path.is_dir():
                add(path)
            elif path.is_file():
                z.write(path, rel)
                if buf.tell() > 100 * 1024 * 1024:
                    raise ValueError("源码包超过 100 MiB，请精简工程。")

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        add(root)
    if buf.tell() > 100 * 1024 * 1024:
        raise ValueError("源码包超过 100 MiB，请精简工程。")
    return buf.getvalue()


@contextmanager
def published(api, rid, data, keep=False):
    """Create a unique ref, and clean it up only if it still points at our commit."""
    branch = f"ci-src-{rid}"
    name = f".ci/{rid}.zip"
    parent = api.call("GET", "/git/ref/heads/main")["object"]["sha"]
    base = api.call("GET", f"/git/commits/{parent}")["tree"]["sha"]
    blob = api.call("POST", "/git/blobs", {
        "content": base64.b64encode(data).decode("ascii"), "encoding": "base64",
    })
    tree = api.call("POST", "/git/trees", {
        "base_tree": base,
        "tree": [{"path": name, "mode": "100644", "type": "blob", "sha": blob["sha"]}],
    })
    sha = api.call("POST", "/git/commits", {
        "message": f"ci: source upload for {rid}", "tree": tree["sha"], "parents": [parent],
    })["sha"]
    api.call("POST", "/git/refs", {"ref": f"refs/heads/{branch}", "sha": sha})
    try:
        yield f"https://raw.githubusercontent.com/{api.repo}/{sha}/{name}"
    finally:
        if keep:
            print(f"已按要求保留源码分支 {api.repo} / {branch}")
        else:
            try:
                head = api.call("GET", f"/git/ref/heads/{branch}")
                if head["object"]["sha"] == sha:
                    api.call("DELETE", f"/git/refs/heads/{branch}")
                    print(f"已删除临时分支 {branch}")
                else:
                    print(f"临时分支 {branch} 已变更，保留待核查。", file=sys.stderr)
            except (RuntimeError, OSError, ValueError) as error:
                print(f"请核查临时分支 {api.repo} / {branch}，清理失败，{error}", file=sys.stderr)
