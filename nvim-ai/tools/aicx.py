#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
aicx: generic GNU GLOBAL indexer + gtags/rg MCP server for nvim-ai.

设计目标:
  * 按工程结构自动识别内核、平台内核、Android 和普通 C 工程
  * 索引只写 ~/.cache/nvim-ai/index/<key>,不污染源码树
  * 建库/增量用 gtags;查询用 global;文本/兜底用 rg
  * 同一套逻辑同时服务 Neovim 和 MCP(Claude Code / Codex 等)

只用 Python 3.8 标准库。
"""

import argparse
import fnmatch
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

VERSION = 1
CACHE_ROOT = Path(os.environ.get("AIVIM_CACHE", str(Path.home() / ".cache" / "nvim-ai")))
INDEX_ROOT = CACHE_ROOT / "index"
ORPHAN_ROOT = CACHE_ROOT / "orphans"

KERNEL_EXTS = {".c", ".h", ".S", ".s"}
CPP_EXTS = {".c", ".h", ".S", ".s", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx", ".C", ".H", ".ipp"}

SKIP_DIRS = {
    ".git", ".repo", ".cache", ".idea", ".vscode", ".clangd", "CMakeFiles",
    "node_modules", "__pycache__", "out", "output", "prebuilts", "prebuilt",
    "prebuild", "generated", "build", ".deps", ".tmp",
}
KERNEL_SKIP_DIRS = {"Documentation", "tools", "samples", "selftests", "scripts", "rust", "build"}
ANDROID_SKIP_DIRS = {
    "cts", "test", "tests", "sdk", "development", "toolchain", "proprietary",
    "prebuilts", "prebuilt", "out", "build",
}

PLATFORM_KERNEL = "platform-kernel"
KERNEL_PROFILES = ("kernel", PLATFORM_KERNEL)
PROFILES = ("generic-c", "android-platform") + KERNEL_PROFILES
PLATFORM_COMMON = Path("kernel_platform/common")


def eprint(*a):
    print(*a, file=sys.stderr)


def posix_rel(path, root):
    return os.path.relpath(str(path), str(root)).replace(os.sep, "/")


def read_json(path, default=None):
    try:
        with open(str(path), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, data):
    tmp = str(path) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
    os.replace(tmp, str(path))


def which(name):
    return shutil.which(name)


# ───────────────────────────── workspace detection ─────────────────────────────

def is_kernel_root(d):
    d = Path(d)
    if not (d / "arch").is_dir():
        return False
    if not (d / "Kbuild").is_file():
        return False
    mk = d / "Makefile"
    if not mk.is_file():
        return False
    try:
        head = "\n".join(mk.read_text(errors="ignore").splitlines()[:8])
    except Exception:
        return False
    return ("VERSION" in head and "PATCHLEVEL" in head)


def detect_arch(kernel_dir, requested=None):
    if requested and requested != "auto":
        return requested
    env_arch = os.environ.get("ARCH")
    if env_arch:
        return env_arch
    d = Path(kernel_dir)
    for a in ("arm64", "x86", "arm", "riscv", "loongarch", "mips", "powerpc"):
        if (d / "arch" / a).is_dir():
            return a
    return "all"


def vendor_kernel_dir(directory, has_kbuild=None):
    """工作区识别和建库共用。遍历时复用 os.walk 的文件名，避免逐目录 stat。"""
    name = os.path.basename(directory)
    if name in ("kernel", "kernel_modules") or name.endswith("-kernel"):
        return True
    if has_kbuild is None:
        has_kbuild = os.path.isfile(os.path.join(directory, "Kbuild"))
    if has_kbuild:
        return True
    # 同一个模块的公共头文件可能和各个带 Kbuild 的子模块并列。
    if os.path.basename(os.path.dirname(directory)) == "opensource":
        return any(p.is_file() for p in Path(directory).glob("*/Kbuild"))
    return False


def platform_profile(root, path):
    parts = path.relative_to(root).parts
    if parts and parts[0] == PLATFORM_COMMON.parts[0]:
        return PLATFORM_KERNEL
    if parts and parts[0] == "vendor":
        directory = root / "vendor"
        for name in parts[1:]:
            if skip_dir(name, PLATFORM_KERNEL):
                break
            directory /= name
            if vendor_kernel_dir(directory):
                return PLATFORM_KERNEL
    return "android-platform"


def cache_key(root, profile, arch):
    raw = "%s|%s|%s" % (os.path.realpath(str(root)), profile, arch)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def cache_dir(root, profile, arch):
    return INDEX_ROOT / cache_key(root, profile, arch)


def db_files(cache):
    return [Path(cache) / "GTAGS", Path(cache) / "GRTAGS", Path(cache) / "GPATH"]


def db_ok(cache):
    for f in db_files(cache):
        try:
            if not f.is_file() or f.stat().st_size <= 0:
                return False
        except Exception:
            return False
    return True


def db_bytes(cache):
    total = 0
    for f in db_files(cache):
        try:
            total += f.stat().st_size
        except Exception:
            pass
    return total


def last_index_time(meta):
    return max(float(meta.get("built_at") or 0), float(meta.get("updated_at") or 0))


def make_info(root, profile, arch, requested_root=False):
    root = Path(root).resolve()
    arch = arch or "all"
    cache = cache_dir(root, profile, arch)
    meta = read_json(cache / "meta.json")
    indexed = db_ok(cache) and bool(meta)
    if meta and (meta.get("profile") != profile or meta.get("arch") != arch):
        indexed = False
    last = last_index_time(meta or {})
    stale = last and time.time() - last > 7 * 86400
    return {
        "root": str(root),
        "profile": profile,
        "arch": arch,
        "cache": str(cache),
        "indexed": bool(indexed),
        "stale": bool(stale),
        "meta": meta,
        "bytes": db_bytes(cache) if indexed else 0,
        "requested_root": bool(requested_root),
    }


def detect_workspace(path, profile=None, arch=None, root=None):
    p = Path(path).expanduser()
    try:
        p = p.resolve()
    except Exception:
        pass

    def workspace(directory, default, explicit=False):
        cfg = project_config(directory)
        prof = profile or cfg.get("profile") or default
        # 旧编辑器会话可能传入已废弃的名称，不能按普通 C 工程扫描整棵平台树。
        if prof not in PROFILES:
            raise ValueError("unknown profile %r, expected one of %s" % (prof, ", ".join(PROFILES)))
        a = arch or cfg.get("arch")
        if not a and prof in KERNEL_PROFILES:
            kernel = directory / PLATFORM_COMMON if prof == PLATFORM_KERNEL else directory
            a = detect_arch(kernel)
        return make_info(directory, prof, a, requested_root=explicit)

    if root:
        r = Path(root).expanduser().resolve()
        return workspace(r, PLATFORM_KERNEL if (r / PLATFORM_COMMON).is_dir() else "generic-c", True)

    start = p if p.is_dir() else p.parent

    # Pass 1: 平台和 repo 根优先于子模块的 Git 根，显式项目配置可单独定义工作区。
    cur = start
    while True:
        repo = (cur / ".repo").is_dir()
        if (cur / PLATFORM_COMMON).is_dir() and (repo or (cur / "vendor").is_dir()):
            return workspace(cur, platform_profile(cur, p))
        if repo or (cur / ".aivim-index.json").is_file():
            if is_kernel_root(cur):
                return workspace(cur, "kernel")
            android = repo or (cur / "build" / "soong").is_dir() or (cur / "Android.bp").is_file()
            return workspace(cur, "android-platform" if android else "generic-c")
        if cur.parent == cur:
            break
        cur = cur.parent

    # Pass 2: 普通 kernel / Android / 通用 C 工程。
    git_root = None
    cur = start
    while True:
        if is_kernel_root(cur):
            return workspace(cur, "kernel")
        if (cur / "build" / "soong").is_dir() or (cur / "Android.bp").is_file():
            return workspace(cur, "android-platform")
        if (cur / ".git").exists():
            if git_root is None:
                git_root = cur
            if any((cur / x).exists() for x in ("Makefile", "CMakeLists.txt", "compile_commands.json", "meson.build")):
                return workspace(cur, "generic-c")
        if cur.parent == cur:
            break
        cur = cur.parent

    base = git_root or start
    return workspace(base, "generic-c")


def project_config(root):
    cfg = read_json(Path(root) / ".aivim-index.json", {}) or {}
    if not isinstance(cfg, dict):
        cfg = {}
    return cfg


# ───────────────────────────── file selection ─────────────────────────────

def skip_dir(name, profile):
    if name in SKIP_DIRS:
        return True
    if name.startswith("."):
        return True
    if profile in KERNEL_PROFILES and name in KERNEL_SKIP_DIRS:
        return True
    if profile == "android-platform" and name in ANDROID_SKIP_DIRS:
        return True
    return False


def file_ok(name, exts):
    ext = os.path.splitext(name)[1]
    if ext not in exts:
        return False
    if name.endswith((".mod.c", ".mod.h", ".cmd", ".o", ".a", ".so", ".pyc")):
        return False
    return True


def walk_files(base, root, profile, arch, exts, skip_dirs, arch_base=None):
    base = Path(base)
    if not base.exists():
        return
    for dirpath, dirnames, filenames in os.walk(str(base), followlinks=False):
        rel_base = os.path.relpath(dirpath, str(base))
        parts_base = [] if rel_base == "." else rel_base.split(os.sep)

        if arch_base is not None and profile in KERNEL_PROFILES and arch != "all":
            if parts_base == ["arch"]:
                dirnames[:] = [d for d in dirnames if d == arch]
            elif parts_base and parts_base[0] == "arch":
                if len(parts_base) < 2 or parts_base[1] != arch:
                    dirnames[:] = []
                    continue

        dirnames[:] = [d for d in dirnames if d not in skip_dirs and not skip_dir(d, profile)]

        for fn in filenames:
            if fn.startswith("."):
                continue
            if not file_ok(fn, exts):
                continue
            full = os.path.join(dirpath, fn)
            if not os.path.isfile(full):
                continue
            yield posix_rel(full, root)


def vendor_kernel_dirs(base, skip_dirs):
    for directory, dirs, files in os.walk(str(base), followlinks=False):
        if vendor_kernel_dir(directory, "Kbuild" in files):
            dirs.clear()  # 子树交给 walk_files，避免重复扫描嵌套模块。
            yield Path(directory)
        else:
            dirs[:] = [d for d in dirs if d not in skip_dirs and not skip_dir(d, PLATFORM_KERNEL)]


def iter_files(root, profile, arch):
    root = Path(root)
    cfg = project_config(root)
    includes = cfg.get("include") or []
    excludes = cfg.get("exclude") or []
    skip_dirs = set(cfg.get("skip_dirs") or [])
    exts = set(cfg.get("extensions") or (KERNEL_EXTS if profile in KERNEL_PROFILES else CPP_EXTS))

    files = set()

    def skipped(directory):
        return not skip_dirs.isdisjoint(Path(posix_rel(directory, root)).parts)

    def add_walk(base, arch_base=None):
        if not skipped(base):
            files.update(walk_files(base, root, profile, arch, exts, skip_dirs, arch_base=arch_base))

    if includes:
        for inc in includes:
            p = (root / inc).resolve() if not Path(inc).is_absolute() else Path(inc)
            if p.is_file():
                if file_ok(p.name, exts) and not skipped(p.parent):
                    files.add(posix_rel(p, root))
            elif p.is_dir():
                add_walk(p)
    elif profile == PLATFORM_KERNEL:
        common = root / PLATFORM_COMMON
        add_walk(common, arch_base=common)
        # 部分平台把同一厂商的模块分放在平台内核树和 vendor 下。
        vendor = root / "vendor"
        if common.parent.is_dir() and not skipped(common.parent):
            for d in common.parent.iterdir():
                if d == common or skip_dir(d.name, profile) or d.is_symlink():
                    continue
                if d.is_dir() and (vendor / d.name).is_dir():
                    add_walk(d)
        if "vendor" not in skip_dirs:
            for d in vendor_kernel_dirs(vendor, skip_dirs):
                add_walk(d)
    elif profile == "kernel":
        add_walk(root, arch_base=root)
    elif profile == "android-platform":
        for sub in ("system", "hardware", "vendor", "frameworks/native"):
            p = root / sub
            if p.is_dir():
                add_walk(p)
    else:
        add_walk(root)

    # excludes: glob against relative path
    if excludes:
        files = {
            f for f in files
            if not any(fnmatch.fnmatch(f, pat) or fnmatch.fnmatch("/" + f, pat) for pat in excludes)
        }

    return sorted(files)


# ───────────────────────────── index build/update ─────────────────────────────

def cmd_index_files(args):
    """供 Neovim 的定义兜底和文本搜索共用。新文件要按同样的配置筛选。"""
    info = detect_workspace(args.path, args.profile, args.arch, args.root)
    root = Path(info["root"])
    try:
        files = (Path(info["cache"]) / "files.list").read_text(encoding="utf-8").splitlines()
    except OSError:
        files = []
    if not files and info["indexed"] and which("global"):
        # 旧版本完整构建没有保留 files.list，可直接从 GPATH 恢复候选路径。
        result = run_global(info, ["-P", ".*"])
        if result.returncode == 0:
            files = result.stdout.splitlines()
    current = posix_rel(Path(args.current).resolve(), root) if args.current else None
    config = root / ".aivim-index.json"
    changed = config.is_file() and config.stat().st_mtime > last_index_time(info["meta"] or {})
    if not files or changed or (current and current not in files):
        files = iter_files(root, info["profile"], info["arch"])
    for name in files:
        print(name)
    return 0


def move_orphans(root, key):
    root = Path(root)
    moved = []
    for name in ("GTAGS", "GRTAGS", "GPATH"):
        src = root / name
        if src.exists() and src.is_file():
            dst_dir = ORPHAN_ROOT / ("%s-%d" % (key, int(time.time())))
            dst_dir.mkdir(parents=True, exist_ok=True)
            dst = dst_dir / name
            try:
                shutil.move(str(src), str(dst))
                moved.append(str(dst))
            except Exception as e:
                eprint("warning: cannot move stray %s: %s" % (src, e))
    if moved:
        eprint("moved stray GTAGS files to: %s" % moved[0].rsplit("/", 1)[0])
    return moved


def write_index(info, incremental, lock_fd):
    root = Path(info["root"])
    cache = Path(info["cache"])
    started = time.time()
    files = iter_files(root, info["profile"], info["arch"])
    if not files:
        raise RuntimeError("no source files found (root=%s profile=%s)" % (root, info["profile"]))

    # 建库期间保留旧清单。成功后，完整库连同清单、元数据一起发布。
    with tempfile.TemporaryDirectory(dir=str(cache.parent), prefix=cache.name + ".tmp-") as tmp:
        stage = Path(tmp) / "index"
        stage.mkdir()
        paths = "\n".join(files)
        listing = stage / "files.list"
        listing.write_text(paths + "\n", encoding="utf-8")
        db = cache if incremental else stage
        meta = info["meta"] if incremental else {}
        if incremental:
            # GLOBAL 6.6 按整秒比较源码与 GTAGS 的 mtime。回看上次扫描开始的
            # 那一秒，覆盖同秒写入和扫描过程中已读取文件的再次修改。
            cutoff = meta.get("scan_started_at") or last_index_time(meta)
            tags = cache / "GTAGS"
            stat = tags.stat()
            if cutoff and stat.st_mtime >= int(cutoff):
                os.utime(tags, (stat.st_atime, int(cutoff) - 1))
        else:
            move_orphans(root, cache.name)

        env = dict(os.environ, GTAGSROOT=str(root), GTAGSDBPATH=str(db), LC_ALL="C")
        cmd = [which("gtags") or "gtags"]
        if incremental:
            cmd.append("-i")
        cmd.extend(["-f", str(listing), "-o", str(db)])
        t0 = time.time()
        proc = subprocess.run(cmd, cwd=str(root), env=env, text=True, pass_fds=(lock_fd,),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode != 0 or not db_ok(db):
            raise RuntimeError("gtags failed (%d): %s" % (proc.returncode, (proc.stderr or proc.stdout)[-2000:]))

        meta.update({
            "version": VERSION, "root": str(root), "profile": info["profile"], "arch": info["arch"],
            "files": len(files), "scan_started_at": started,
            "list_sha": hashlib.sha1(paths.encode("utf-8")).hexdigest(),
        })
        if incremental:
            meta.update(updated_at=time.time(), update_seconds=round(time.time() - started, 2))
            os.replace(listing, cache / "files.list")
            write_json(cache / "meta.json", meta)
        else:
            meta.update(built_at=time.time(), build_seconds=round(time.time() - t0, 2),
                        gtags_stderr_tail=(proc.stderr or "")[-2000:])
            write_json(stage / "meta.json", meta)
            old = Path(tmp) / "previous"
            if cache.exists():
                os.replace(cache, old)
            try:
                os.replace(stage, cache)
            except OSError:
                if old.exists():
                    os.replace(old, cache)
                raise
    return dict(make_info(root, info["profile"], info["arch"]), ok=True, busy=False,
                files=len(files), seconds=round(time.time() - started, 2))


def cmd_index_write(args):
    info = detect_workspace(args.path, args.profile, args.arch, args.root)
    cache = Path(info["cache"])
    cache.parent.mkdir(parents=True, exist_ok=True)
    # 锁放在被替换的目录外，多个 Neovim 进程的完整构建和增量更新共用。
    with cache.with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(json.dumps({"ok": True, "busy": True, "root": info["root"]}, ensure_ascii=False))
            return 0
        info = make_info(info["root"], info["profile"], info["arch"])
        if args.idx_cmd == "build" and info["indexed"] and not args.force:
            result = dict(info, ok=True, skipped=True)
        else:
            try:
                result = write_index(info, args.idx_cmd == "update" and info["indexed"], lock.fileno())
            except (OSError, RuntimeError) as exc:
                print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
                return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


def cmd_index_status(args):
    info = detect_workspace(args.path, args.profile, args.arch, args.root)
    out = dict(info)
    out["ok"] = True
    if args.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        m = info.get("meta") or {}
        print("root:    %s" % info["root"])
        print("profile: %s  arch: %s" % (info["profile"], info["arch"]))
        print("cache:   %s" % info["cache"])
        print("indexed: %s  stale: %s" % (info["indexed"], info.get("stale")))
        print("files:   %s" % m.get("files", "?"))
        print("size:    %.1f MB" % (info.get("bytes", 0) / 1048576.0))
        if m.get("built_at"):
            print("built:   %s" % time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(m["built_at"]))))
        if m.get("updated_at"):
            print("updated: %s" % time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(m["updated_at"]))))
    return 0


def cmd_index_clean(args):
    removed = []
    if args.all:
        if INDEX_ROOT.exists():
            for d in INDEX_ROOT.iterdir():
                if d.is_dir():
                    shutil.rmtree(str(d), ignore_errors=True)
                    removed.append(str(d))
    else:
        info = detect_workspace(args.path, args.profile, args.arch, getattr(args, "root", None))
        d = Path(info["cache"])
        if d.exists():
            shutil.rmtree(str(d), ignore_errors=True)
            removed.append(str(d))
    out = {"ok": True, "removed": removed}
    print(json.dumps(out, ensure_ascii=False))
    return 0


# ───────────────────────────── queries ─────────────────────────────

def run_global(info, args):
    env = os.environ.copy()
    env["GTAGSROOT"] = info["root"]
    env["GTAGSDBPATH"] = info["cache"]
    env["LC_ALL"] = "C"
    return subprocess.run([which("global") or "global"] + args, cwd=info["root"], env=env,
                          text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def query_flag(kind):
    return {
        "def": "-d", "definition": "-d",
        "refs": "-r", "references": "-r",
        "symbol": "-s", "text": "-g",
        "file": "-P",
    }.get(kind)


def cmd_query(args):
    info = detect_workspace(args.path or os.getcwd(), None, None, None)
    if not info["indexed"]:
        print("no index for %s; run: aicx index build %s" % (info["root"], info["root"]))
        return 1
    flag = query_flag(args.kind)
    if not flag:
        print("unknown query kind: %s" % args.kind)
        return 2
    argv = ["-a"]
    if flag != "-P":
        argv.append("--result=grep")
    argv.extend([flag, args.symbol])
    p = run_global(info, argv)
    if p.returncode != 0 and not p.stdout:
        print(p.stderr or "global failed", file=sys.stderr)
        return 1
    print(p.stdout, end="")
    return 0


# ───────────────────────────── MCP server ─────────────────────────────

def truncate(text, limit=200, max_bytes=60000):
    lines = text.splitlines()
    if len(lines) > limit:
        lines = lines[:limit] + ["... (%d more lines)" % (len(text.splitlines()) - limit)]
    out = "\n".join(lines)
    if len(out.encode("utf-8")) > max_bytes:
        out = out.encode("utf-8")[:max_bytes].decode("utf-8", "ignore") + "\n... (truncated)"
    return out


def rel_lines(out, root):
    lines = []
    for line in out.splitlines():
        # global -a --result=grep => /abs/path:line:text
        m = re.match(r"^(/[^:]+):(\d+):(.*)$", line)
        if m:
            try:
                rp = os.path.relpath(m.group(1), root)
            except Exception:
                rp = m.group(1)
            lines.append("%s:%s:%s" % (rp, m.group(2), m.group(3)))
        else:
            lines.append(line)
    return "\n".join(lines)


class McpError(Exception):
    pass


def rel_file_lines(out, root):
    lines = []
    for line in out.splitlines():
        p = line
        if os.path.isabs(p):
            try:
                p = os.path.relpath(p, root)
            except Exception:
                pass
        lines.append(p)
    return "\n".join(lines)


def info_for_mcp(path=None):
    p = path or os.getcwd()
    info = detect_workspace(p, None, None, None)
    if not info["indexed"]:
        raise McpError(
            "no gtags index for workspace %s (profile=%s). Run: aicx index build %s"
            % (info["root"], info["profile"], info["root"])
        )
    return info


def mcp_find(info, flag, symbol):
    argv = ["-a", "--result=grep", flag, symbol]
    p = run_global(info, argv)
    if p.returncode != 0 and not p.stdout:
        raise McpError((p.stderr or "global failed").strip())
    out = rel_lines(p.stdout or "", info["root"])
    if not out.strip():
        return "no results for '%s' (%s) in %s" % (symbol, flag, info["root"])
    return truncate(out)


def tool_workspace_info(args):
    info = detect_workspace(args.get("path") or os.getcwd(), None, None, None)
    return json.dumps(info, ensure_ascii=False, indent=2)


def tool_find_definition(args):
    return mcp_find(info_for_mcp(args.get("path")), "-d", args["symbol"])


def tool_find_references(args):
    return mcp_find(info_for_mcp(args.get("path")), "-r", args["symbol"])


def tool_find_symbol(args):
    return mcp_find(info_for_mcp(args.get("path")), "-s", args["pattern"])


def tool_search_text(args):
    info = detect_workspace(args.get("path") or os.getcwd(), None, None, None)
    glob = args.get("glob")
    if which("rg"):
        cmd = [which("rg"), "-n", "--no-heading", "--color", "never"]
        if glob:
            cmd.extend(["-g", glob])
        cmd.extend(["--", args["pattern"], info["root"]])
    else:
        # 无 ripgrep 时用 grep/ugrep;项目里已确认 grep 是 ugrep,支持 -r/-E/--include
        cmd = [which("grep") or "grep", "-rnI", "-E", "--color=never",
               "--exclude-dir=.git", "--exclude-dir=.repo", "--exclude-dir=out",
               "--exclude-dir=prebuilts", "--exclude-dir=build"]
        if glob:
            cmd.append("--include=" + glob)
        cmd.extend(["-e", args["pattern"], info["root"]])
    p = subprocess.run(cmd, cwd=info["root"], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode not in (0, 1):
        raise McpError((p.stderr or "search failed").strip())
    out = rel_lines(p.stdout or "", info["root"])
    return truncate(out) if out.strip() else "no matches for '%s'" % args["pattern"]


def tool_list_files(args):
    info = detect_workspace(args.get("path") or os.getcwd(), None, None, None)
    glob = args.get("glob")
    if which("rg"):
        cmd = [which("rg"), "--files", info["root"]]
        if glob:
            cmd.extend(["-g", glob])
        p = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if p.returncode not in (0, 1):
            raise McpError((p.stderr or "rg --files failed").strip())
        out = rel_file_lines(p.stdout or "", info["root"])
    else:
        prune = ["-name", ".git", "-o", "-name", ".repo", "-o", "-name", "out", "-o", "-name", "prebuilts", "-o", "-name", "build"]
        cmd = ["find", info["root"], "(", *prune, ")", "-prune", "-o", "-type", "f"]
        if glob:
            cmd.extend(["-name", glob])
        cmd.append("-print")
        p = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if p.returncode != 0:
            raise McpError((p.stderr or "find failed").strip())
        out = rel_file_lines(p.stdout or "", info["root"])
    return truncate(out) if out.strip() else "no files"


def safe_path(info, p):
    path = Path(p)
    if not path.is_absolute():
        path = Path(info["root"]) / path
    path = path.resolve()
    root = Path(info["root"]).resolve()
    try:
        path.relative_to(root)
    except Exception:
        raise McpError("path is outside workspace: %s" % path)
    return path


def tool_read_file(args):
    info = detect_workspace(args.get("path") or os.getcwd(), None, None, None)
    path = safe_path(info, args["file"])
    if not path.is_file():
        raise McpError("not a file: %s" % path)
    start = max(1, int(args.get("start_line") or 1))
    end = args.get("end_line")
    lines = path.read_text(errors="ignore").splitlines()
    if end is None:
        end = min(len(lines), start + 399)
    end = min(len(lines), int(end))
    body = "\n".join("%6d  %s" % (i + 1, lines[i]) for i in range(start - 1, end))
    return truncate(body, limit=500)


def tool_git_diff(args):
    info = detect_workspace(args.get("path") or os.getcwd(), None, None, None)
    cmd = ["git", "-C", info["root"], "diff", "--no-color"]
    if args.get("staged"):
        cmd.append("--cached")
    if args.get("file"):
        cmd.extend(["--", args["file"]])
    p = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode != 0:
        raise McpError((p.stderr or "git diff failed").strip())
    out = p.stdout or ""
    return truncate(out, limit=400) if out.strip() else "working tree is clean"


MCP_TOOLS = [
    {
        "name": "workspace_info",
        "description": "Detect the code workspace (root, profile, index status) for a path.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "File or directory path; defaults to cwd."}},
        },
    },
    {
        "name": "find_definition",
        "description": "Find the definition(s) of a C/C++ symbol using the GNU GLOBAL index.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "path": {"type": "string", "description": "File or directory in the workspace."},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "find_references",
        "description": "Find all references (uses) of a symbol using the GNU GLOBAL index.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "path": {"type": "string"},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "find_symbol",
        "description": "Search symbols by name/pattern (GNU GLOBAL -s).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "path": {"type": "string"},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "search_text",
        "description": "Fast text search (ripgrep) in the workspace; returns file:line:text.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "glob": {"type": "string", "description": "Optional ripgrep -g glob, e.g. '*.c'."},
                "path": {"type": "string"},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "list_files",
        "description": "List workspace files with ripgrep --files, optionally filtered by glob.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "glob": {"type": "string"},
                "path": {"type": "string"},
            },
        },
    },
    {
        "name": "read_file",
        "description": "Read a text file (or line range) inside the workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file": {"type": "string"},
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"},
                "path": {"type": "string"},
            },
            "required": ["file"],
        },
    },
    {
        "name": "git_diff",
        "description": "Show git diff for the workspace or a single file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file": {"type": "string"},
                "staged": {"type": "boolean"},
                "path": {"type": "string"},
            },
        },
    },
]

# 所有工具都是只读的;给 MCP 客户端(Codex/Claude 等)提供 annotations
for _t in MCP_TOOLS:
    _t.setdefault("annotations", {}).update({
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    })

MCP_HANDLERS = {
    "workspace_info": tool_workspace_info,
    "find_definition": tool_find_definition,
    "find_references": tool_find_references,
    "find_symbol": tool_find_symbol,
    "search_text": tool_search_text,
    "list_files": tool_list_files,
    "read_file": tool_read_file,
    "git_diff": tool_git_diff,
}


def mcp_response(req_id, result):
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def mcp_error(req_id, code, message):
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def handle_mcp(msg):
    if not isinstance(msg, dict):
        return mcp_error(None, -32600, "invalid request")
    method = msg.get("method")
    req_id = msg.get("id")
    if method == "initialize":
        return mcp_response(req_id, {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "aivim-gtags", "version": "0.1.0"},
        })
    if method == "notifications/initialized":
        return None
    if method == "ping":
        return mcp_response(req_id, {})
    if method == "tools/list":
        return mcp_response(req_id, {"tools": MCP_TOOLS})
    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        handler = MCP_HANDLERS.get(name)
        if not handler:
            return mcp_error(req_id, -32602, "unknown tool: %s" % name)
        try:
            text = handler(args)
            return mcp_response(req_id, {
                "content": [{"type": "text", "text": text}],
                "isError": False,
            })
        except McpError as e:
            return mcp_response(req_id, {
                "content": [{"type": "text", "text": str(e)}],
                "isError": True,
            })
        except Exception as e:
            return mcp_response(req_id, {
                "content": [{"type": "text", "text": "error: %s" % e}],
                "isError": True,
            })
    return mcp_error(req_id, -32601, "method not found: %s" % method)


def cmd_mcp(_args):
    eprint("aicx mcp: ready (stdio)")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception as e:
            print(json.dumps(mcp_error(None, -32700, "parse error: %s" % e)), flush=True)
            continue
        try:
            resp = handle_mcp(msg)
        except Exception as e:
            resp = mcp_error(msg.get("id") if isinstance(msg, dict) else None, -32603, str(e))
        if resp is not None:
            print(json.dumps(resp, ensure_ascii=False), flush=True)
    return 0


def cmd_mcp_config(_args):
    script = str(Path(__file__).resolve())
    py = which("python3") or "python3"
    data = {
        "claude_command": "claude mcp add --scope user aivim-gtags -- %s %s mcp" % (py, script),
        "codex_command": "codex mcp add aivim-gtags -- %s %s mcp" % (py, script),
        "json": {
            "mcpServers": {
                "aivim-gtags": {
                    "command": py,
                    "args": [script, "mcp"],
                }
            }
        },
        "toml": (
            "[mcp_servers.aivim-gtags]\n"
            'command = "%s"\n'
            'args = ["%s", "mcp"]\n' % (py, script)
        ),
    }
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


# ───────────────────────────── CLI ─────────────────────────────

def main(argv=None):
    ap = argparse.ArgumentParser(prog="aicx", description="generic gtags indexer + MCP server")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ws = sub.add_parser("workspace", help="workspace detection")
    ws_sub = ws.add_subparsers(dest="ws_cmd", required=True)
    wsd = ws_sub.add_parser("detect", help="detect workspace for a path")
    wsd.add_argument("path", nargs="?", default=".")
    wsd.add_argument("--json", action="store_true")
    wsd.add_argument("--profile")
    wsd.add_argument("--arch")
    wsd.add_argument("--root")

    idx = sub.add_parser("index", help="index management")
    idx_sub = idx.add_subparsers(dest="idx_cmd", required=True)

    b = idx_sub.add_parser("build", help="build index")
    b.add_argument("path", nargs="?", default=".")
    b.add_argument("--profile")
    b.add_argument("--arch")
    b.add_argument("--root")
    b.add_argument("--force", action="store_true")
    b.add_argument("--json", action="store_true")

    u = idx_sub.add_parser("update", help="incremental update")
    u.add_argument("path", nargs="?", default=".")
    u.add_argument("--profile")
    u.add_argument("--arch")
    u.add_argument("--root")
    u.add_argument("--json", action="store_true")

    f = idx_sub.add_parser("files", help="list search candidates relative to the workspace")
    f.add_argument("path", nargs="?", default=".")
    f.add_argument("--profile")
    f.add_argument("--arch")
    f.add_argument("--root")
    f.add_argument("--current", help="refresh candidates if the open file is missing")

    s = idx_sub.add_parser("status", help="index status")
    s.add_argument("path", nargs="?", default=".")
    s.add_argument("--profile")
    s.add_argument("--arch")
    s.add_argument("--root")
    s.add_argument("--json", action="store_true")

    c = idx_sub.add_parser("clean", help="clean index cache")
    c.add_argument("path", nargs="?", default=".")
    c.add_argument("--all", action="store_true")
    c.add_argument("--json", action="store_true")
    c.add_argument("--profile")
    c.add_argument("--arch")
    c.add_argument("--root")

    q = sub.add_parser("query", help="query the index")
    q.add_argument("kind", choices=["def", "definition", "refs", "references", "symbol", "text", "file"])
    q.add_argument("symbol")
    q.add_argument("--path", default=".")

    m = sub.add_parser("mcp", help="run MCP stdio server")
    mc = sub.add_parser("mcp-config", help="print MCP config snippets")

    args = ap.parse_args(argv)

    if args.cmd == "workspace":
        info = detect_workspace(args.path, args.profile, args.arch, args.root)
        if args.json:
            print(json.dumps(info, ensure_ascii=False))
        else:
            print("root:    %s" % info["root"])
            print("profile: %s" % info["profile"])
            print("arch:    %s" % info["arch"])
            print("cache:   %s" % info["cache"])
            print("indexed: %s  stale: %s" % (info["indexed"], info["stale"]))
        return 0
    if args.cmd == "index":
        if args.idx_cmd in ("build", "update"):
            return cmd_index_write(args)
        if args.idx_cmd == "files":
            return cmd_index_files(args)
        if args.idx_cmd == "status":
            return cmd_index_status(args)
        if args.idx_cmd == "clean":
            return cmd_index_clean(args)
    if args.cmd == "query":
        return cmd_query(args)
    if args.cmd == "mcp":
        return cmd_mcp(args)
    if args.cmd == "mcp-config":
        return cmd_mcp_config(args)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ValueError as exc:
        sys.exit("aicx: %s" % exc)
