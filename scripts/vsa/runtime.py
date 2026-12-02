"""venera_cli 运行时管理: 构建、加载源、执行命令。

退出码契约(实测 2026-11-14):
  - 命令成功: exit 0, JSON 在 stdout
  - 链路 JS 异常: exit 1, 错误信息在 stderr
  - source load 语法错误: exit 1
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_RUNTIME = REPO_ROOT / "work/vsa/runtime/bundle/bin/venera"
DEFAULT_RUNNER = REPO_ROOT / "work/vsa/runtime/runner/bundle/bin/vsa_runner"
CLI_SRC = REPO_ROOT / "work/vsa/venera_cli_src"
RUNNER_SRC = REPO_ROOT / "scripts/vsa_dart"
CLI_REPO = "https://github.com/venera-app/venera_cli.git"
DEFAULT_DATA_DIR = REPO_ROOT / "work/vsa/data"

# 与 venera_core _Config.userAgent 保持一致的浏览器 UA(图片下载默认头)
RUNTIME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


@dataclass
class CmdResult:
    ok: bool
    exit_code: int
    stdout: str
    stderr: str
    elapsed_ms: int
    payload: dict = field(default_factory=dict)

    @property
    def json(self):
        if self.payload:
            return self.payload
        try:
            return json.loads(self.stdout)
        except (json.JSONDecodeError, ValueError):
            return None

    @property
    def err_brief(self) -> str:
        """取 stderr 中最有信息量的一行(优先含 Error/异常关键字的行, 过滤纯栈帧行)。"""
        lines = [l.strip() for l in self.stderr.strip().splitlines() if l.strip()]
        if not lines:
            return ""
        for line in lines:
            if not line.startswith("at ") and (
                "Error" in line or "error" in line or "at load" not in line
            ):
                return line[:200]
        return lines[0][:200]


class VsaRuntimeError(Exception):
    """运行时缺失/构建失败等框架级异常(→ ERROR, 不得记 PASS)。"""


class VeneraRuntime:
    def __init__(self, binary: Path | None = None, auto_build: bool = False,
                 home_dir: Path | None = None):
        self.binary = Path(binary or DEFAULT_RUNTIME)
        self.auto_build = auto_build
        self.home_dir = Path(home_dir) if home_dir else None
        self._version: str | None = None

    def ensure(self) -> Path:
        if self.binary.exists():
            return self.binary
        if self.auto_build:
            self.build()
            return self.binary
        raise VsaRuntimeError(
            f"venera 运行时不存在: {self.binary} (先用 --build 构建或 Dart 手动构建)"
        )

    def _env(self) -> dict:
        """独立 HOME 隔离 CLI 数据目录(源库/cookie), 避免加载历史源拖慢启动并保证可复现。"""
        env = os.environ.copy()
        if self.home_dir:
            home = Path(self.home_dir)
            home.mkdir(parents=True, exist_ok=True)
            env["HOME"] = str(home)
        return env

    def build(self) -> Path:
        """克隆(如缺)并构建 venera_cli + VSA Dart runner; 需要 PATH 中有 dart。

        VSA_CLI_PIN 环境变量可固定上游 CLI commit(可复现构建)。
        """
        if shutil.which("dart") is None:
            raise VsaRuntimeError("构建需要 Dart SDK (PATH 中找不到 dart)")
        if not CLI_SRC.exists():
            CLI_SRC.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                ["git", "clone", CLI_REPO, str(CLI_SRC)],
                check=True, capture_output=True,
            )
        pin = os.environ.get("VSA_CLI_PIN", "").strip()
        if not pin:
            pin_file = REPO_ROOT / "scripts/vsa/RUNTIME_PIN"
            if pin_file.exists():
                pin = pin_file.read_text().strip()
        if not pin:
            raise VsaRuntimeError("未提供 venera_cli pin: 设置 VSA_CLI_PIN 或 scripts/vsa/RUNTIME_PIN")
        if pin:
            subprocess.run(["git", "checkout", "--detach", pin], cwd=CLI_SRC, check=True, capture_output=True)
        subprocess.run(["dart", "pub", "get"], cwd=CLI_SRC, check=True, capture_output=True)
        out_dir = self.binary.parent.parent.parent  # .../runtime
        subprocess.run(
            ["dart", "build", "cli", "--target", "bin/venera.dart", "--output", str(out_dir)],
            cwd=CLI_SRC, check=True, capture_output=True,
        )
        if not self.binary.exists():
            raise VsaRuntimeError(f"构建完成但未找到产物: {self.binary}")
        self.build_runner()
        return self.binary

    def build_runner(self) -> Path:
        """构建 VSA Dart runner(运行时内取图验证)。"""
        if shutil.which("dart") is None:
            raise VsaRuntimeError("构建 runner 需要 Dart SDK (PATH 中找不到 dart)")
        subprocess.run(["dart", "pub", "get"], cwd=RUNNER_SRC, check=True, capture_output=True)
        out_dir = DEFAULT_RUNNER.parent.parent.parent  # .../runtime/runner
        subprocess.run(
            ["dart", "build", "cli", "--target", "bin/vsa_runner.dart", "--output", str(out_dir)],
            cwd=RUNNER_SRC, check=True, capture_output=True,
        )
        if not DEFAULT_RUNNER.exists():
            raise VsaRuntimeError(f"runner 构建完成但未找到产物: {DEFAULT_RUNNER}")
        return DEFAULT_RUNNER

    @property
    def version(self) -> str:
        if self._version is None:
            if not self.binary.exists():
                self._version = "not-used(full-link runner converted)"
            else:
                r = self.run(["-v"], timeout=30)
                self._version = r.stdout.strip() or "unknown"
        return self._version

    def run(self, args: list[str], timeout: int = 120) -> CmdResult:
        import time
        binary = self.ensure()
        t0 = time.time()
        try:
            proc = subprocess.run(
                [str(binary), *args],
                capture_output=True, text=True, timeout=timeout,
                env=self._env(),
            )
            return CmdResult(
                ok=proc.returncode == 0,
                exit_code=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
                elapsed_ms=int((time.time() - t0) * 1000),
            )
        except subprocess.TimeoutExpired:
            return CmdResult(ok=False, exit_code=124, stdout="", stderr=f"timeout after {timeout}s",
                             elapsed_ms=int(timeout * 1000))

    # ---- 高层操作 ----

    def load_source(self, js_path: Path, timeout: int = 60) -> CmdResult:
        r = self.run(["source", "load", "-f", str(js_path)], timeout=timeout)
        return r

    def parse_loaded(self, r: CmdResult) -> dict | None:
        """从 `Loaded <key> (<name>) <version>` 输出提取元数据。"""
        m = re.search(r"Loaded (\S+) \((.+?)\) (\S+)", r.stdout)
        if not m:
            return None
        return {"key": m.group(1), "name": m.group(2), "version": m.group(3)}

    def search(self, key: str, keyword: str, page: int = 1, timeout: int = 120) -> CmdResult:
        return self.run([key, "search", "--page", str(page), keyword], timeout=timeout)

    def explore(self, key: str, index: int = 0, timeout: int = 120) -> CmdResult:
        return self.run([key, "explore", str(index)], timeout=timeout)

    def info(self, key: str, comic_id: str, timeout: int = 120) -> CmdResult:
        return self.run([key, "info", comic_id], timeout=timeout)

    def pages(self, key: str, comic_id: str, ep_id: str, timeout: int = 120) -> CmdResult:
        return self.run([key, "pages", "--ep", ep_id, comic_id], timeout=timeout)

    @staticmethod
    def js_sha256(js_path: Path) -> str:
        return hashlib.sha256(js_path.read_bytes()).hexdigest()

    @staticmethod
    def build_id(src_dir: Path) -> str:
        """记录构建来源 commit(可复现性); 非 git 目录返回 unknown。"""
        try:
            r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=src_dir,
                               capture_output=True, text=True, timeout=10)
            return r.stdout.strip() or "unknown"
        except Exception:
            return "unknown"
