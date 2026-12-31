"""GitHub Actions REST client shared by the compiler workflows."""
import json
import os
import shutil
import stat
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PureWindowsPath


def token():
    for key in ("GH_TOKEN", "GITHUB_TOKEN"):
        if os.environ.get(key):
            return os.environ[key].strip()
    env = Path(__file__).resolve().parents[1] / "github_action_token.env"
    if env.is_file():
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "GH_TOKEN" and value.strip():
                return value.strip()
    if shutil.which("gh"):
        result = subprocess.run(["gh", "auth", "token", "--hostname", "github.com"],
                                capture_output=True, text=True, timeout=15)
        if not result.returncode and result.stdout.strip():
            return result.stdout.strip()
    raise ValueError("未找到 GitHub 凭据，请在本地配置 GH_TOKEN 或登录 gh。")


class GitHub:
    def __init__(self, repo):
        self.repo = repo
        self._token = token()

    def _open(self, method, path, payload=None):
        url = f"https://api.github.com/repos/{self.repo}{path}"
        data = None if payload is None else json.dumps(payload).encode()
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "online-compiler-skill",
        })
        # Artifact downloads redirect to a signed URL. Never forward the token.
        req.add_unredirected_header("Authorization", f"Bearer {self._token}")
        try:
            return urllib.request.urlopen(req, timeout=120)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"GitHub HTTP {exc.code}，{method} {path}") from None
        except urllib.error.URLError:
            raise RuntimeError(f"GitHub 连接失败，{method} {path}") from None

    def call(self, method, path, payload=None):
        with self._open(method, path, payload) as response:
            body = response.read()
            return json.loads(body) if body else {}

    def download(self, artifact_id, dest):
        with self._open("GET", f"/actions/artifacts/{artifact_id}/zip") as src:
            with tempfile.TemporaryFile() as buf:
                shutil.copyfileobj(src, buf)
                extract_zip(buf, dest)


def extract_zip(source, dest, password=None):
    """Extract only regular files into a fresh directory, without overwriting."""
    with zipfile.ZipFile(source) as archive:
        dest.mkdir(parents=True, exist_ok=False)
        for item in archive.infolist():
            path = PureWindowsPath(item.filename)
            if (path.anchor or ".." in path.parts or ":" in item.filename
                    or "\\" in item.filename or stat.S_ISLNK(item.external_attr >> 16)):
                raise ValueError("产物中存在不安全路径或符号链接，已停止解压。")
            if item.is_dir():
                continue
            output = dest / item.filename
            output.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item, pwd=password) as src, output.open("xb") as target:
                shutil.copyfileobj(src, target)


def dispatch(api, workflow, inputs):
    """Dispatch once. Older API responses have no run ID, so match the exact ID."""
    path = f"/actions/workflows/{workflow}"
    response = api.call("POST", path + "/dispatches", {"ref": "main", "inputs": inputs})
    if response.get("workflow_run_id"):
        return response["workflow_run_id"]
    end = time.monotonic() + 120
    suffix = " • " + inputs["request_id"]
    while time.monotonic() < end:
        runs = api.call("GET", path + "/runs?event=workflow_dispatch&branch=main&per_page=100")
        for run in runs["workflow_runs"]:
            if (run.get("display_title") or "").endswith(suffix):
                return run["id"]
        time.sleep(6)
    raise RuntimeError("已提交，暂未找到对应运行。请按 request_id 核对 Actions，勿重复提交。")


def wait_for_artifact(api, run_id, names):
    end = time.monotonic() + 55 * 60
    path = f"/actions/runs/{run_id}"
    print(f"https://github.com/{api.repo}/actions/runs/{run_id}", flush=True)
    while time.monotonic() < end:
        run = api.call("GET", path)
        if run["status"] == "completed":
            if run["conclusion"] != "success":
                raise RuntimeError(f"构建结果为 {run['conclusion']}，请查看失败步骤。"
                                   f"可用 gh run view {run_id} -R {api.repo} --log-failed")
            break
        time.sleep(15)
    else:
        raise RuntimeError("等待运行超时，请在上面的运行页继续检查。")
    artifacts = api.call("GET", path + "/artifacts")["artifacts"]
    for artifact in artifacts:
        if artifact["name"] in names and not artifact["expired"]:
            return artifact["id"]
    raise RuntimeError("构建已成功，但对应产物缺失或过期。")
