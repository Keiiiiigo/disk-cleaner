#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
小警报 · C盘清理小工具 - 轻量版
单文件，标准库 only，不用装任何依赖，不联网，不上传数据。
用法: 双击 启动.bat，或 python disk_cleaner.py
打包 exe: pip install pyinstaller  &&  pyinstaller --onefile --windowed --name 小警报清理 disk_cleaner.py

重点是先找到 C盘爆满的原因，再清理：
1. 顶部看 C盘用了多少、还剩多少
2. [分析] 页扫一遍 C盘，哪个文件夹最大一目了然
3. [清理] 页只清安全的临时/缓存，删之前先算大小、默认进回收站
4. [大文件] 页找 >100MB 的单个文件，游戏安装包、录屏、旧备份都在这

安全规则：
- 只删白名单里的缓存/临时目录，绝不碰 文档/桌面/图片/下载 里的个人文件
- 微信/QQ 只算缓存大小，默认不勾选，清之前会二次确认，且绝不删聊天数据库
- hiberfil.sys / pagefile.sys 只显示大小、不直接删，教你怎么关
- 所有删除默认进回收站，可恢复
"""
import os
import sys
import shutil
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path

VERSION = "1.0.0"
APP_NAME = "小警报 · C盘清理"

# ---------- 工具函数 ----------

def fmt_size(n):
    if n is None:
        return "-"
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if n < 1024:
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} PB"


def get_size(path, max_depth=6):
    """算一个文件夹的大小，遇到没权限的跳过。返回 (bytes, 文件数)"""
    total = 0
    count = 0
    if not path or not os.path.exists(path):
        return 0, 0
    if os.path.isfile(path):
        try:
            return os.path.getsize(path), 1
        except OSError:
            return 0, 0
    # 迭代栈，避免递归太深
    stack = [(str(path), 0)]
    seen = set()
    while stack:
        cur, depth = stack.pop()
        try:
            if os.path.islink(cur):
                continue
            with os.scandir(cur) as it:
                for e in it:
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_size
                            count += 1
                        elif e.is_dir(follow_symlinks=False) and depth < max_depth:
                            # 防止循环引用
                            try:
                                key = (e.stat(follow_symlinks=False).st_dev, e.stat(follow_symlinks=False).st_ino)
                            except OSError:
                                key = None
                            if key and key in seen:
                                continue
                            if key:
                                seen.add(key)
                            stack.append((e.path, depth + 1))
                    except (OSError, PermissionError):
                        continue
        except (OSError, PermissionError):
            continue
    return total, count


def send_to_recycle_bin(paths):
    """Windows: 删进回收站。可恢复。非 Windows: 直接删（仅测试用）。"""
    if not paths:
        return 0, []
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        # SHFileOperationW, FO_DELETE=3, FOF_ALLOWUNDO=0x40, FOF_NOCONFIRMATION=0x10, FOF_SILENT=0x4
        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [
                ("hwnd", wintypes.HWND),
                ("wFunc", wintypes.UINT),
                ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR),
                ("fFlags", wintypes.FILEOP_FLAGS),
                ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", wintypes.LPVOID),
                ("lpszProgressTitle", wintypes.LPCWSTR),
            ]
        # pFrom 需要双 \0 结尾的多字符串
        buf = "\0".join(os.path.abspath(p) for p in paths) + "\0\0"
        op = SHFILEOPSTRUCTW()
        op.hwnd = None
        op.wFunc = 3
        op.pFrom = buf
        op.pTo = None
        op.fFlags = 0x40 | 0x10 | 0x4
        op.fAnyOperationsAborted = False
        res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        if res != 0:
            return 0, [f"回收站操作失败，错误码 {res}，可能文件被占用"]
        return len(paths), []
    else:
        # 非 Windows：拒绝删除。清理功能仅限 Windows（回收站机制是
        # Windows 专用的 SHFileOperationW），在其他系统上只做分析，
        # 绝不在没有回收站保护的情况下真删文件。
        return 0, ["仅支持 Windows 清理：在非 Windows 系统上只可查看分析结果"]


def empty_recycle_bin():
    if os.name != "nt":
        return False
    try:
        import ctypes
        # SHEmptyRecycleBinW, 0 = 所有盘, None = 默认, 1+2 = 不确认+不弹进度
        return ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 1 | 2) == 0
    except Exception:
        return False


def expand(p):
    return os.path.expandvars(p)


# ---------- 清理项定义：只列安全可删的 ----------

def user_profile():
    return os.environ.get("USERPROFILE", str(Path.home()))

def local_appdata():
    return os.environ.get("LOCALAPPDATA", os.path.join(user_profile(), "AppData", "Local"))

def appdata():
    return os.environ.get("APPDATA", os.path.join(user_profile(), "AppData", "Roaming"))

def temp_dir():
    return os.environ.get("TEMP", os.path.join(local_appdata(), "Temp"))

# name, paths(list), desc, risk: safe / review, default_checked
CLEAN_CATEGORIES = [
    ("Windows 临时文件", [r"C:\Windows\Temp", temp_dir()], "系统和用户临时文件，重启后可再生", "safe", True),
    ("回收站", [], "清空回收站（会真正删除，不可恢复）", "review", False),
    ("Windows 更新缓存", [r"C:\Windows\SoftwareDistribution\Download"], "已安装更新的下载包，可删", "safe", True),
    ("传递优化文件", [r"C:\Windows\SoftwareDistribution\DeliveryOptimization"], "Windows 更新分发缓存", "safe", True),
    ("缩略图缓存", [os.path.join(local_appdata(), r"Microsoft\Windows\Explorer")], "只删 thumbcache_*.db，系统会自动重建", "safe", True),
    ("DirectX / GPU 着色器缓存", [
        os.path.join(local_appdata(), r"Microsoft\DirectX\ShaderCache"),
        os.path.join(local_appdata(), r"NVIDIA\DXCache"),
        os.path.join(local_appdata(), r"AMD\DxCache"),
        os.path.join(local_appdata(), r"D3DSCache"),
    ], "游戏着色器缓存，下次启动游戏会重建，首次加载会慢一点", "safe", True),
    ("Chrome 缓存", [
        os.path.join(local_appdata(), r"Google\Chrome\User Data\Default\Cache"),
        os.path.join(local_appdata(), r"Google\Chrome\User Data\Default\Code Cache"),
        os.path.join(local_appdata(), r"Google\Chrome\User Data\Default\GPUCache"),
    ], "只清缓存，不清书签/密码/历史", "safe", True),
    ("Edge 缓存", [
        os.path.join(local_appdata(), r"Microsoft\Edge\User Data\Default\Cache"),
        os.path.join(local_appdata(), r"Microsoft\Edge\User Data\Default\Code Cache"),
        os.path.join(local_appdata(), r"Microsoft\Edge\User Data\Default\GPUCache"),
    ], "只清缓存，不清书签/密码/历史", "safe", True),
    ("Steam 着色器缓存", [
        os.path.join(local_appdata(), r"Steam\htmlcache"),
        # steamapps/shadercache 需要找 Steam 安装盘，下面在扫描时动态补
    ], "Steam 自己的 shadercache 在游戏库盘里，[分析] 页能看到", "safe", False),
    ("Discord / QQ 浏览器缓存", [
        os.path.join(appdata(), r"discord\Cache"),
        os.path.join(appdata(), r"discord\Code Cache"),
        os.path.join(local_appdata(), r"Tencent\QQ\Cache"),
    ], "只清缓存，不动聊天记录", "safe", False),
    ("微信缓存（不删聊天记录）", [
        os.path.join(user_profile(), r"Documents\WeChat Files\All Users\config\cache"),
        # 真正的大头在 WeChat Files\<微信号>\FileStorage\Cache 和 Video
        # 路径因人而异，扫描时动态查找，只列出来让你手动确认
    ], "微信图片/视频缓存经常几十 GB。默认不勾选，点[分析]看具体大小再决定", "review", False),
    ("系统日志", [r"C:\Windows\Logs", r"C:\Windows\Panther"], ".log / .etl 日志文件", "safe", False),
    ("Prefetch 预读", [r"C:\Windows\Prefetch"], "系统预读文件，可删，重启后重建", "safe", False),
]

# C盘爆满常见元凶：只显示大小，不自动删
SUSPECTS = [
    ("休眠文件 hiberfil.sys", r"C:\hiberfil.sys", "关休眠可省几 GB 到十几 GB：管理员 CMD 运行 powercfg -h off"),
    ("虚拟内存 pagefile.sys", r"C:\pagefile.sys", "一般和内存一样大（16GB 内存约 16GB）。不建议删，可改到别的盘"),
    ("交换文件 swapfile.sys", r"C:\swapfile.sys", "系统交换文件，通常几百 MB"),
    ("Windows.old 旧系统", r"C:\Windows.old", "大版本更新后留下的旧系统，确认新系统没问题后可用磁盘清理删"),
    ("Windows 更新下载", r"C:\Windows\SoftwareDistribution\Download", "见[清理]页"),
    ("用户临时文件", None, "见[清理]页"),
    ("微信文件", None, "C:\\Users\\你\\Documents\\WeChat Files，图片视频缓存常是最大头"),
    ("Steam 游戏库", None, "默认 C:\\Program Files (x86)\\Steam\\steamapps，游戏本体 + shadercache"),
    ("桌面 / 下载", None, "很多人把大文件堆在桌面和下载里，[大文件]页能直接看到"),
]


# ---------- 主界面 ----------

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} v{VERSION}  ·  先分析，再清理")
        self.geometry("880x660")
        self.minsize(820, 600)
        try:
            self.iconbitmap(default="")
        except Exception:
            pass

        self.drive = tk.StringVar(value="C:\\")
        self.status = tk.StringVar(value="就绪。先点 [分析] 看看 C盘到底被什么占了。")
        self.scanning = False
        self.clean_sizes = {}  # name -> (size, file_count, paths_exist)
        self.clean_vars = {}

        self._build_top()
        self._build_notebook()
        self._build_statusbar()
        self.refresh_drive()

    # ----- 顶部：盘符 + 使用情况 -----
    def _build_top(self):
        top = ttk.Frame(self, padding=(12, 10, 12, 4))
        top.pack(fill="x")

        ttk.Label(top, text="磁盘：", font=("", 10, "bold")).pack(side="left")
        drives = self._list_drives()
        self.drive_combo = ttk.Combobox(top, textvariable=self.drive, values=drives, width=8, state="readonly")
        self.drive_combo.pack(side="left", padx=(0, 8))
        self.drive_combo.bind("<<ComboboxSelected>>", lambda e: self.refresh_drive())
        ttk.Button(top, text="刷新", command=self.refresh_drive).pack(side="left")
        ttk.Button(top, text="打开磁盘清理（系统自带）", command=self._open_system_cleanup).pack(side="left", padx=(8, 0))

        self.usage_label = ttk.Label(top, text="", font=("", 10))
        self.usage_label.pack(side="left", padx=(12, 0))

        bar_frame = ttk.Frame(self, padding=(12, 0, 12, 6))
        bar_frame.pack(fill="x")
        self.usage_bar = ttk.Progressbar(bar_frame, length=400, mode="determinate", maximum=100)
        self.usage_bar.pack(fill="x")

        hint = ttk.Label(
            self,
            text="C盘爆满最常见的原因：微信缓存、Steam 游戏+着色器、Windows 更新缓存、休眠文件、临时文件。别急着一键清，先在下面看清楚。",
            wraplength=840, foreground="#555555", padding=(12, 0, 12, 6),
        )
        hint.pack(fill="x")

    def _list_drives(self):
        if os.name == "nt":
            import string
            out = []
            for letter in string.ascii_uppercase:
                d = f"{letter}:\\"
                if os.path.exists(d):
                    out.append(d)
            return out or ["C:\\"]
        return ["/", str(Path.home())]

    def refresh_drive(self):
        d = self.drive.get()
        try:
            total, used, free = shutil.disk_usage(d)
            pct = used / total * 100 if total else 0
            self.usage_bar["value"] = pct
            self.usage_label.config(text=f"{d}  已用 {fmt_size(used)} / 共 {fmt_size(total)}  ·  剩余 {fmt_size(free)}（{pct:.0f}%）")
            if pct >= 90:
                self.status.set("⚠ 已用超过 90%，先做分析，别再往 C盘装东西了。")
            elif pct >= 80:
                self.status.set("已用超过 80%，建议这周清一次。")
        except Exception as e:
            self.usage_label.config(text=f"读不到 {d}：{e}")

    def _open_system_cleanup(self):
        if os.name == "nt":
            os.system("cleanmgr.exe /d C:")
            self.status.set("已打开系统自带的磁盘清理，记得勾上 Windows 更新清理、临时文件。")
        else:
            messagebox.showinfo("提示", "系统自带磁盘清理只在 Windows 上有。")

    # ----- Notebook -----
    def _build_notebook(self):
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=12, pady=4)

        self.tab_analyze = ttk.Frame(nb, padding=10)
        self.tab_clean = ttk.Frame(nb, padding=10)
        self.tab_big = ttk.Frame(nb, padding=10)
        nb.add(self.tab_analyze, text="  ① 分析：谁占了 C盘  ")
        nb.add(self.tab_clean, text="  ② 清理：安全的缓存  ")
        nb.add(self.tab_big, text="  ③ 大文件：>100MB  ")

        self._build_analyze()
        self._build_clean()
        self._build_big()

    # ----- 分析页 -----
    def _build_analyze(self):
        row = ttk.Frame(self.tab_analyze)
        row.pack(fill="x", pady=(0, 8))
        ttk.Button(row, text="扫描 C盘顶层文件夹", command=lambda: self.scan_top_folders()).pack(side="left")
        ttk.Button(row, text="扫描常见元凶", command=lambda: self.scan_suspects()).pack(side="left", padx=8)
        ttk.Label(row, text="扫描要 1-3 分钟，慢慢等，扫的时候别关。", foreground="#666").pack(side="left", padx=8)

        cols = ("文件夹", "大小", "占比", "说明")
        self.analyze_tree = ttk.Treeview(self.tab_analyze, columns=cols, show="headings", height=14)
        for c, w in zip(cols, (420, 110, 80, 200)):
            self.analyze_tree.heading(c, text=c)
            self.analyze_tree.column(c, width=w, anchor="w" if c in ("文件夹", "说明") else "e")
        self.analyze_tree.pack(fill="both", expand=True)
        self.analyze_tree.bind("<Double-1>", self._on_analyze_double)

        sb = ttk.Scrollbar(self.tab_analyze, orient="vertical", command=self.analyze_tree.yview)
        self.analyze_tree.configure(yscrollcommand=sb.set)

        tip = ttk.Label(
            self.tab_analyze,
            text="双击一行可打开该文件夹自己看。重点看：Users（微信/临时文件）、Program Files（游戏）、Windows（更新缓存）、ProgramData。",
            wraplength=820, foreground="#555",
        )
        tip.pack(fill="x", pady=(6, 0))

    def _on_analyze_double(self, event):
        sel = self.analyze_tree.selection()
        if not sel:
            return
        path = self.analyze_tree.item(sel[0], "values")[0]
        if os.path.exists(path) and os.name == "nt":
            os.startfile(path)  # type: ignore

    def scan_top_folders(self):
        if self.scanning:
            return
        drive = self.drive.get()
        self._set_scanning(True, f"正在扫描 {drive} 顶层文件夹…")
        for r in self.analyze_tree.get_children():
            self.analyze_tree.delete(r)

        def work():
            try:
                total, _, _ = shutil.disk_usage(drive)
                try:
                    entries = [e.path for e in os.scandir(drive) if e.is_dir(follow_symlinks=False)]
                except OSError:
                    entries = []
                rows = []
                for p in entries:
                    # 跳过系统卷信息这种扫不动的
                    if os.path.basename(p) in ("System Volume Information", "$Recycle.Bin", "Recovery"):
                        continue
                    sz, cnt = get_size(p, max_depth=8)
                    rows.append((p, sz, cnt))
                rows.sort(key=lambda x: -x[1])
                used_total = sum(s for _, s, _ in rows) or 1
                self.after(0, lambda: self._show_analyze(rows, total))
            except Exception as e:
                self.after(0, lambda: messagebox.showerror("扫描失败", str(e)))
            finally:
                self.after(0, lambda: self._set_scanning(False, "扫描完成。最大的那几个就是元凶。"))

        threading.Thread(target=work, daemon=True).start()

    def _show_analyze(self, rows, total):
        for p, sz, cnt in rows:
            pct = sz / total * 100 if total else 0
            note = ""
            name = os.path.basename(p)
            if name == "Users":
                note = "微信/临时/下载都在这"
            elif name in ("Program Files", "Program Files (x86)"):
                note = "软件和游戏"
            elif name == "Windows":
                note = "系统 + 更新缓存"
            elif name == "ProgramData":
                note = "软件数据"
            self.analyze_tree.insert("", "end", values=(p, fmt_size(sz), f"{pct:.1f}%", note))

    def scan_suspects(self):
        if self.scanning:
            return
        self._set_scanning(True, "正在检查常见元凶…")
        for r in self.analyze_tree.get_children():
            self.analyze_tree.delete(r)

        def work():
            rows = []
            # 固定文件
            for name, path, note in SUSPECTS:
                if path and os.path.exists(path):
                    if os.path.isfile(path):
                        sz = os.path.getsize(path)
                    else:
                        sz, _ = get_size(path, max_depth=3)
                    rows.append((f"{name}  ·  {path}", sz, note))
            # 动态：微信、Steam、用户 Temp
            wechat_root = os.path.join(user_profile(), r"Documents\WeChat Files")
            if os.path.exists(wechat_root):
                sz, _ = get_size(wechat_root, max_depth=4)
                rows.append((f"微信文件  ·  {wechat_root}", sz, "图片/视频缓存常是最大头，只清 Cache/Video 子目录"))
            steam_apps = r"C:\Program Files (x86)\Steam\steamapps"
            if os.path.exists(steam_apps):
                sz, _ = get_size(steam_apps, max_depth=3)
                rows.append((f"Steam 游戏库  ·  {steam_apps}", sz, "游戏本体 + shadercache"))
            t = temp_dir()
            if os.path.exists(t):
                sz, _ = get_size(t, max_depth=2)
                rows.append((f"用户临时文件  ·  {t}", sz, "可安全清理"))
            rows.sort(key=lambda x: -x[1])
            self.after(0, lambda: self._show_suspects(rows))
            self.after(0, lambda: self._set_scanning(False, "检查完成。排第一的通常就是 C盘爆满的原因。"))

        threading.Thread(target=work, daemon=True).start()

    def _show_suspects(self, rows):
        for label, sz, note in rows:
            self.analyze_tree.insert("", "end", values=(label, fmt_size(sz), "", note))

    # ----- 清理页 -----
    def _build_clean(self):
        row = ttk.Frame(self.tab_clean)
        row.pack(fill="x", pady=(0, 8))
        ttk.Button(row, text="① 先算能清多少", command=self.calc_clean_sizes).pack(side="left")
        ttk.Button(row, text="② 清理已勾选的", command=self.do_clean).pack(side="left", padx=8)
        self.clean_total_label = ttk.Label(row, text="还没算", font=("", 10, "bold"))
        self.clean_total_label.pack(side="left", padx=12)

        cols = ("清理项", "大小", "风险", "说明")
        self.clean_tree = ttk.Treeview(self.tab_clean, columns=cols, show="headings", height=13, selectmode="none")
        for c, w in zip(cols, (180, 100, 60, 420)):
            self.clean_tree.heading(c, text=c)
            self.clean_tree.column(c, width=w, anchor="w" if c in ("清理项", "说明") else "center")
        self.clean_tree.pack(fill="both", expand=True)

        # 用 Checkbutton 列表放在 Treeview 上方太挤，改用：点击行切换勾选
        self.clean_tree.bind("<Button-1>", self._on_clean_click)

        for name, paths, desc, risk, default in CLEAN_CATEGORIES:
            var = tk.BooleanVar(value=default)
            self.clean_vars[name] = var
            tag = "checked" if default else ""
            self.clean_tree.insert("", "end", values=(("☑ " if default else "☐ ") + name, "未计算", "安全" if risk == "safe" else "需确认", desc), tags=(tag,))

        warn = ttk.Label(
            self.tab_clean,
            text="默认只勾安全的。微信缓存、回收站默认不勾，需要你手动确认。清理默认进回收站（回收站那项除外），删错了还能还原。清理前请关掉 Chrome / Edge / 微信 / Steam，不然正在用的缓存删不掉。",
            wraplength=820, foreground="#a33", padding=(6, 0),
        )
        warn.pack(fill="x", pady=(6, 0))

    def _on_clean_click(self, event):
        item = self.clean_tree.identify_row(event.y)
        if not item:
            return
        vals = list(self.clean_tree.item(item, "values"))
        name = vals[0][2:]  # 去掉 ☑/☐
        var = self.clean_vars.get(name)
        if var is None:
            return
        var.set(not var.get())
        vals[0] = ("☑ " if var.get() else "☐ ") + name
        self.clean_tree.item(item, values=vals)

    def calc_clean_sizes(self):
        if self.scanning:
            return
        self._set_scanning(True, "正在算每个清理项的大小…")
        self.clean_total_label.config(text="计算中…")

        def work():
            total = 0
            results = {}
            for name, paths, desc, risk, default in CLEAN_CATEGORIES:
                if name == "回收站":
                    # 回收站大小用系统 API 太麻烦，先显示 -，清理时直接清空
                    results[name] = (None, 0)
                    continue
                sz = 0
                cnt = 0
                for p in paths:
                    if p and os.path.exists(p):
                        s, c = get_size(p, max_depth=5)
                        sz += s
                        cnt += c
                # Steam shadercache 动态补
                if name == "Steam 着色器缓存":
                    for cand in [
                        r"C:\Program Files (x86)\Steam\steamapps\shadercache",
                        r"C:\Program Files\Steam\steamapps\shadercache",
                    ]:
                        if os.path.exists(cand):
                            s, c = get_size(cand, max_depth=2)
                            sz += s
                            cnt += c
                results[name] = (sz, cnt)
                if self.clean_vars[name].get():
                    total += sz
            self.after(0, lambda: self._show_clean_sizes(results, total))
            self.after(0, lambda: self._set_scanning(False, "算完了。勾选的项合计在上面，确认没问题再点清理。"))

        threading.Thread(target=work, daemon=True).start()

    def _show_clean_sizes(self, results, total):
        for item in self.clean_tree.get_children():
            vals = list(self.clean_tree.item(item, "values"))
            name = vals[0][2:]
            sz, cnt = results.get(name, (0, 0))
            vals[1] = fmt_size(sz) if sz is not None else "清空回收站"
            self.clean_tree.item(item, values=vals)
        self.clean_total_label.config(text=f"已勾选合计可清：{fmt_size(total)}")

    def do_clean(self):
        # 先确认
        selected = [n for n, v in self.clean_vars.items() if v.get()]
        if not selected:
            messagebox.showinfo("提示", "还没勾任何清理项。")
            return
        # 危险项二次确认
        if "回收站" in selected:
            if not messagebox.askyesno("确认", "清空回收站会真正删除、不可恢复。确定吗？"):
                return
        if "微信缓存（不删聊天记录）" in selected:
            if not messagebox.askyesno("确认", "只会清微信的 Cache / 图片视频缓存，不删聊天数据库。\n但微信要先完全退出，不然删不干净。确定继续吗？"):
                return
        if not messagebox.askyesno("确认清理", f"将清理 {len(selected)} 项：\n" + "\n".join(f"· {n}" for n in selected) + "\n\n默认进回收站，可恢复。确定吗？"):
            return

        self._set_scanning(True, "正在清理…")
        def work():
            to_delete = []
            errs = []
            for name, paths, desc, risk, default in CLEAN_CATEGORIES:
                if not self.clean_vars[name].get():
                    continue
                if name == "回收站":
                    ok = empty_recycle_bin()
                    if not ok:
                        errs.append("回收站清空失败，可能需要管理员权限")
                    continue
                for p in paths:
                    if not p or not os.path.exists(p):
                        continue
                    # 缩略图只删 thumbcache 文件
                    if "Explorer" in p and "thumbcache" not in p:
                        try:
                            for f in os.listdir(p):
                                if f.lower().startswith("thumbcache") and f.lower().endswith(".db"):
                                    to_delete.append(os.path.join(p, f))
                        except OSError:
                            pass
                        continue
                    # 文件夹里的内容全删，但保留文件夹本身
                    try:
                        for entry in os.scandir(p):
                            to_delete.append(entry.path)
                    except OSError as e:
                        errs.append(f"{p}: {e}")
            # Steam shadercache 动态
            if self.clean_vars.get("Steam 着色器缓存", tk.BooleanVar(value=False)).get():
                for cand in [r"C:\Program Files (x86)\Steam\steamapps\shadercache", r"C:\Program Files\Steam\steamapps\shadercache"]:
                    if os.path.exists(cand):
                        try:
                            for entry in os.scandir(cand):
                                to_delete.append(entry.path)
                        except OSError:
                            pass
            # 分批进回收站，避免一次太多失败
            done = 0
            batch = 200
            for i in range(0, len(to_delete), batch):
                n, e = send_to_recycle_bin(to_delete[i:i+batch])
                done += n
                errs.extend(e)
            msg = f"清理完成：{done} 个项目已移入回收站。"
            if errs:
                msg += "\n有 " + str(len(errs)) + " 项失败（可能文件正被占用，先关掉相关软件再试）：\n" + "\n".join(errs[:5])
            self.after(0, lambda: self._set_scanning(False, msg))
            self.after(0, lambda: messagebox.showinfo("完成", msg))
            self.after(0, self.refresh_drive)
            self.after(0, self.calc_clean_sizes)

        threading.Thread(target=work, daemon=True).start()

    # ----- 大文件页 -----
    def _build_big(self):
        row = ttk.Frame(self.tab_big)
        row.pack(fill="x", pady=(0, 8))
        ttk.Label(row, text="只找大于").pack(side="left")
        self.big_threshold = tk.StringVar(value="100 MB")
        ttk.Combobox(row, textvariable=self.big_threshold, values=["50 MB", "100 MB", "500 MB", "1 GB"], width=10, state="readonly").pack(side="left", padx=4)
        ttk.Label(row, text="的文件，范围：").pack(side="left")
        self.big_scope = tk.StringVar(value="C:\\Users")
        ttk.Combobox(row, textvariable=self.big_scope, values=["C:\\Users", "C:\\", "D:\\", "桌面", "下载"], width=16).pack(side="left", padx=4)
        ttk.Button(row, text="开始找", command=self.scan_big_files).pack(side="left", padx=8)
        ttk.Button(row, text="删选中的（进回收站）", command=self.delete_big_selected).pack(side="left")

        cols = ("文件", "大小", "修改时间")
        self.big_tree = ttk.Treeview(self.tab_big, columns=cols, show="headings", height=14)
        for c, w in zip(cols, (520, 110, 160)):
            self.big_tree.heading(c, text=c)
            self.big_tree.column(c, width=w, anchor="w" if c == "文件" else "e")
        self.big_tree.pack(fill="both", expand=True)
        self.big_tree.bind("<Double-1>", self._on_big_double)

        tip = ttk.Label(self.tab_big, text="默认只扫 C:\\Users，最快也最准。游戏安装包、录屏、旧备份、虚拟机文件一般都在这里。双击可打开所在文件夹。", wraplength=820, foreground="#555")
        tip.pack(fill="x", pady=(6, 0))

    def _on_big_double(self, event):
        sel = self.big_tree.selection()
        if not sel:
            return
        path = self.big_tree.item(sel[0], "values")[0]
        folder = os.path.dirname(path)
        if os.path.exists(folder) and os.name == "nt":
            os.startfile(folder)  # type: ignore

    def scan_big_files(self):
        if self.scanning:
            return
        thr_map = {"50 MB": 50*1024*1024, "100 MB": 100*1024*1024, "500 MB": 500*1024*1024, "1 GB": 1024*1024*1024}
        thr = thr_map.get(self.big_threshold.get(), 100*1024*1024)
        scope = self.big_scope.get()
        if scope == "桌面":
            scope = os.path.join(user_profile(), "Desktop")
        elif scope == "下载":
            scope = os.path.join(user_profile(), "Downloads")
        if not os.path.exists(scope):
            messagebox.showinfo("提示", f"找不到 {scope}")
            return
        self._set_scanning(True, f"正在找 {scope} 里大于 {self.big_threshold.get()} 的文件…")
        for r in self.big_tree.get_children():
            self.big_tree.delete(r)

        def work():
            found = []
            stack = [scope]
            # 跳过这些巨坑目录，避免扫几个小时
            skip_names = {"Windows", "Program Files", "Program Files (x86)", "ProgramData", "$Recycle.Bin", "System Volume Information", "node_modules", ".git"}
            while stack:
                cur = stack.pop()
                try:
                    with os.scandir(cur) as it:
                        for e in it:
                            try:
                                if e.is_symlink():
                                    continue
                                if e.is_dir(follow_symlinks=False):
                                    if e.name in skip_names and cur == scope and scope == "C:\\":
                                        continue
                                    # 在 C:\Users 下也跳过 AppData 的深层缓存，只看顶层大文件逻辑太慢，保留 AppData 但限深
                                    stack.append(e.path)
                                elif e.is_file(follow_symlinks=False):
                                    try:
                                        st = e.stat(follow_symlinks=False)
                                    except OSError:
                                        continue
                                    if st.st_size >= thr:
                                        found.append((e.path, st.st_size, st.st_mtime))
                            except (OSError, PermissionError):
                                continue
                except (OSError, PermissionError):
                    continue
                if len(found) > 500:
                    break
            found.sort(key=lambda x: -x[1])
            found = found[:200]
            import datetime
            rows = [(p, fmt_size(s), datetime.datetime.fromtimestamp(m).strftime("%Y-%m-%d %H:%M")) for p, s, m in found]
            self.after(0, lambda: self._show_big(rows))
            self.after(0, lambda: self._set_scanning(False, f"找到 {len(rows)} 个大文件。先看最大的几个，删之前确认不是游戏本体/重要备份。"))

        threading.Thread(target=work, daemon=True).start()

    def _show_big(self, rows):
        for p, sz, mt in rows:
            self.big_tree.insert("", "end", values=(p, sz, mt))

    def delete_big_selected(self):
        sel = self.big_tree.selection()
        if not sel:
            messagebox.showinfo("提示", "先在列表里选中要删的文件。")
            return
        paths = [self.big_tree.item(i, "values")[0] for i in sel]
        if not messagebox.askyesno("确认", f"将 {len(paths)} 个文件移入回收站：\n" + "\n".join(paths[:5]) + ("\n…" if len(paths) > 5 else "") + "\n\n确定吗？"):
            return
        n, errs = send_to_recycle_bin(paths)
        for i in sel:
            self.big_tree.delete(i)
        self.refresh_drive()
        messagebox.showinfo("完成", f"已移入回收站 {n} 个。" + (f"\n失败：{errs[0]}" if errs else ""))

    # ----- 状态栏 -----
    def _build_statusbar(self):
        bar = ttk.Label(self, textvariable=self.status, relief="sunken", anchor="w", padding=(8, 4))
        bar.pack(fill="x", side="bottom")

    def _set_scanning(self, busy, msg=""):
        self.scanning = busy
        if msg:
            self.status.set(msg)
        self.config(cursor="watch" if busy else "")


def main():
    if os.name != "nt":
        print("提示：这是在 Windows 上用的工具，在 Linux/Mac 上只能看界面、测逻辑，清理功能不会真的删 Windows 文件。")
    try:
        app = App()
        app.mainloop()
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        # 写日志，方便排查闪退原因
        try:
            with open("error.log", "w", encoding="utf-8") as f:
                f.write(tb)
        except Exception:
            pass
        print(tb)
        # 尽量弹个窗告诉用户，别静默闪退
        try:
            import tkinter.messagebox as mb
            root = tk.Tk()
            root.withdraw()
            mb.showerror("启动失败", f"程序闪退了，原因：\n{e}\n\n详细错误已写到同文件夹的 error.log，截图发给小警报。")
            root.destroy()
        except Exception:
            pass
        # 控制台启动时停住，别一闪而过
        try:
            input("按回车退出…")
        except Exception:
            pass


if __name__ == "__main__":
    main()
