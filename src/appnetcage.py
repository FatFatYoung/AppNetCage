# -*- coding: utf-8 -*-

__version__ = "1.2.0"
"""
AppNetCage — 程序网络封禁工具（Web UI 中英双语版）
"""
import os, sys, re, json, glob, ctypes, threading, secrets, datetime, subprocess, webbrowser, winreg, time
from http.server import HTTPServer, SimpleHTTPRequestHandler
from socketserver import ThreadingMixIn

RULE_PREFIX = "AppBlock_"
PORT = 18765
EXIT_IDLE_SEC = int(os.environ.get("APPNETCAGE_EXIT_IDLE_SEC", "3600"))  # self-exit 60 min after the last client connection closes; env override for testing
EXIT_BYE_SEC = int(os.environ.get("APPNETCAGE_EXIT_BYE_SEC", "5"))  # exit this many seconds after the page says goodbye (tab close), unless a new request cancels; env override for testing

def is_admin():
    try: return ctypes.windll.shell32.IsUserAnAdmin()
    except: return False

def run_as_admin():
    if not is_admin():
        ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, f'"{sys.argv[0]}"', None, 1)
        sys.exit(0)

def run_cmd(cmd):
    r = subprocess.run(cmd, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    for enc in ["gbk", "utf-8", "cp936"]:
        try: return r.stdout.decode(enc)
        except: continue
    return r.stdout.decode("gbk", errors="replace")

def run_cmd2(cmd):
    """run_cmd + return code (for logging)."""
    r = subprocess.run(cmd, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    out = ""
    for enc in ["gbk", "utf-8", "cp936"]:
        try: out = r.stdout.decode(enc); break
        except: continue
    if not out: out = r.stdout.decode("gbk", errors="replace")
    return out, r.returncode

LOG_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "AppNetCage")
LOG_FILE = os.path.join(LOG_DIR, "appnetcage.log")

def log_action(action, program, rule_name, ok, detail=""):
    """Append-only action log. Self-check only, NOT tamper-proof (see README)."""
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"{ts}\t{action}\t{program}\t{rule_name}\t{'OK' if ok else 'FAIL'}\t{detail}\n")
    except: pass

def resolve_shortcut(lnk_path):
    try:
        import win32com.client
        shell = win32com.client.Dispatch("WScript.Shell")
        shortcut = shell.CreateShortCut(lnk_path)
        target = shortcut.Targetpath
        if target and os.path.exists(target): return target
    except: pass
    return None

def get_desktop_shortcuts():
    apps = {}
    for dp in [os.path.expanduser(r"~\Desktop"), r"C:\Users\Public\Desktop", os.path.expanduser(r"~\OneDrive\Desktop")]:
        if not os.path.isdir(dp): continue
        for lnk in glob.glob(os.path.join(dp, "*.lnk")):
            name = os.path.splitext(os.path.basename(lnk))[0]
            exe = resolve_shortcut(lnk)
            if exe and exe.lower().endswith(".exe") and os.path.exists(exe):
                apps[name] = exe
    return apps

def find_exe(display_icon, install_loc):
    if display_icon:
        path = display_icon.split(",")[0].strip().strip('"')
        if path.lower().endswith(".exe") and os.path.exists(path): return path
    if install_loc and os.path.isdir(install_loc):
        for f in glob.glob(os.path.join(install_loc, "*.exe")):
            if not any(k in os.path.basename(f).lower() for k in ["unins","setup","install","update","crash","report"]):
                return f
        for f in glob.glob(os.path.join(install_loc, "**", "*.exe"), recursive=True):
            if not any(k in os.path.basename(f).lower() for k in ["unins","setup","install","update","crash","report"]):
                return f
    if display_icon:
        d = os.path.dirname(display_icon.split(",")[0].strip().strip('"'))
        if os.path.isdir(d):
            for f in glob.glob(os.path.join(d, "*.exe")):
                if not any(k in os.path.basename(f).lower() for k in ["unins","setup","install","update","crash","report"]):
                    return f
    return None

_progs_cache = {"data": None, "time": 0}

def get_installed_programs():
    import time as _time
    if _progs_cache["data"] and _time.time() - _progs_cache["time"] < 60:
        return _progs_cache["data"]
    programs = {}
    for hkey, subkey in [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]:
        try:
            key = winreg.OpenKey(hkey, subkey)
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(key, i); i += 1
                    sk = winreg.OpenKey(key, sub)
                    try: name = winreg.QueryValueEx(sk, "DisplayName")[0]
                    except: winreg.CloseKey(sk); continue
                    if any(k in name.lower() for k in ["update","hotfix","security","kb","redistributable","runtime"]):
                        winreg.CloseKey(sk); continue
                    di = ""; il = ""
                    try: di = winreg.QueryValueEx(sk, "DisplayIcon")[0]
                    except: pass
                    try: il = winreg.QueryValueEx(sk, "InstallLocation")[0]
                    except: pass
                    exe = find_exe(di, il)
                    if exe and os.path.exists(exe): programs[name] = exe
                    winreg.CloseKey(sk)
                except OSError: break
            winreg.CloseKey(key)
        except: pass
    for name, exe in get_desktop_shortcuts().items():
        if name not in programs: programs[name] = exe
    result = dict(sorted(programs.items()))
    _progs_cache["data"] = result
    _progs_cache["time"] = _time.time()
    return result

_icon_cache = {}

def _frame_hicon(path, shil):
    # real frame from system image list: 4=SHIL_JUMBO(256px), 3=SHIL_EXTRALARGE(48px)
    try:
        import ctypes
        from ctypes import wintypes
        class _GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]
        class _SHFILEINFO(ctypes.Structure):
            _fields_ = [("hIcon", wintypes.HICON), ("iIcon", ctypes.c_int), ("dwAttributes", wintypes.DWORD), ("szDisplayName", wintypes.WCHAR * 260), ("szTypeName", wintypes.WCHAR * 80)]
        shell32 = ctypes.windll.shell32
        shell32.SHGetFileInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.UINT]
        shell32.SHGetFileInfoW.restype = wintypes.HANDLE
        shell32.SHGetImageList.argtypes = [ctypes.c_int, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
        shell32.SHGetImageList.restype = ctypes.c_long
        sfi = _SHFILEINFO()
        if not shell32.SHGetFileInfoW(path, 0, ctypes.byref(sfi), ctypes.sizeof(sfi), 0x4000): return None
        iid = _GUID(0x46EB5926, 0x582E, 0x4017, (0x9F, 0xDF, 0xE8, 0x99, 0x8D, 0xAA, 0x09, 0x50))
        himl = ctypes.c_void_p()
        if shell32.SHGetImageList(shil, ctypes.byref(iid), ctypes.byref(himl)) != 0 or not himl.value: return None
        c32 = ctypes.windll.comctl32
        c32.ImageList_GetIcon.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint]
        c32.ImageList_GetIcon.restype = wintypes.HICON
        return c32.ImageList_GetIcon(himl.value, sfi.iIcon, 1) or None
    except: return None

def _draw_icon_bmp(hicon, size):
    # consumes hicon; returns (bmp file bytes, content span y, content span x) on white canvas
    import win32gui, win32ui, win32con, win32api, tempfile, os
    hdc_screen = win32gui.GetDC(0)
    hdc = win32ui.CreateDCFromHandle(hdc_screen)
    bmp = win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(hdc, size, size)
    hdc2 = hdc.CreateCompatibleDC()
    hdc2.SelectObject(bmp)
    brush = win32gui.CreateSolidBrush(win32api.RGB(255,255,255))
    win32gui.FillRect(hdc2.GetHandleOutput(), (0,0,size,size), brush)
    win32gui.DeleteObject(brush)
    win32gui.DrawIconEx(hdc2.GetHandleOutput(), 0, 0, hicon, size, size, 0, None, win32con.DI_NORMAL)
    raw = bmp.GetBitmapBits(True)
    fd, bmp_path = tempfile.mkstemp(suffix=".bmp"); os.close(fd)
    bmp.SaveBitmapFile(hdc2, bmp_path)
    with open(bmp_path, "rb") as f: data = f.read()
    try: os.remove(bmp_path)
    except: pass
    win32gui.DestroyIcon(hicon)
    hdc2.DeleteDC(); hdc.DeleteDC(); win32gui.ReleaseDC(0, hdc_screen)
    span_y = span_x = 0
    try:
        stride = len(raw) // size; pp = max(3, stride // size)
        ff = b"\xff" * size
        rows = []; first = -1; last = -1
        for y in range(size):
            row = raw[y*stride:(y+1)*stride]
            if row[0::pp] == ff and row[1::pp] == ff and row[2::pp] == ff: continue
            if first < 0: first = y
            last = y; rows.append(row)
        span_y = (last - first + 1) if first >= 0 else 0
        if rows and span_y < size * 0.35:
            min_x = size; max_x = -1
            for row in rows:
                for x in range(size):
                    o = x * pp
                    if row[o] != 255 or row[o+1] != 255 or row[o+2] != 255:
                        if x < min_x: min_x = x
                        if x > max_x: max_x = x
            span_x = (max_x - min_x + 1) if max_x >= 0 else 0
    except: pass
    return data, span_y, span_x

def get_icon_base64(path):
    if path in _icon_cache: return _icon_cache[path]
    try:
        import base64, win32gui
        # best real frame first: jumbo 256 (sharp at any DPI), then extralarge 48 (true 48px);
        # degenerate frames (small icon pasted into a big canvas) are skipped via content-span guard
        for shil, size in ((4, 256), (3, 48)):
            hicon = _frame_hicon(path, shil)
            if not hicon: continue
            data, span_y, span_x = _draw_icon_bmp(hicon, size)
            if span_y >= size * 0.35 or span_x >= size * 0.35:
                _icon_cache[path] = base64.b64encode(data).decode()
                return _icon_cache[path]
        large, small = win32gui.ExtractIconEx(path, 0, 1)
        hicon = large[0] if large else None
        if not hicon: _icon_cache[path] = None; return None
        data, _sy, _sx = _draw_icon_bmp(hicon, 48)
        _icon_cache[path] = base64.b64encode(data).decode()
        return _icon_cache[path]
    except: _icon_cache[path] = None; return None

def find_all_exes(main_exe):
    if not main_exe or not os.path.exists(main_exe): return [main_exe] if main_exe else []
    main_dir = os.path.dirname(main_exe)
    skip = ["unins","setup","install","update","crash","report","helper","vcredist"]
    exes = set([main_exe])
    try:
        for f in glob.glob(os.path.join(main_dir, "*.exe")):
            if not any(k in os.path.basename(f).lower() for k in skip): exes.add(f)
        for f in glob.glob(os.path.join(main_dir, "*", "*.exe")):
            if not any(k in os.path.basename(f).lower() for k in skip): exes.add(f)
    except: pass
    return sorted(exes)[:20]

def ensure_firewall_on():
    for p in ["domainprofile","privateprofile","publicprofile"]:
        run_cmd(["netsh","advfirewall","set",p,"state","on"])
        run_cmd(["netsh","advfirewall","set",p,"firewallpolicy","allowinbound,allowoutbound"])

_RULE_TS_RE = re.compile(r"^AppBlock_(\d{8}T\d{6})_(.+)$")
_RULE_OLD_RE = re.compile(r"^AppBlock_(.+)$")

def rule_name_for(name):
    ts = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    return f"{RULE_PREFIX}{ts}_{name}"

def parse_rule_fields(rn):
    """Return (display_name, direction, exe_tag) for a rule name.
    New format: 'AppBlock_<ts>_<name>~<out|in>~<exe>'; legacy names yield ('', '') for dir/exe.
    '~' is used because '|' is illegal in netsh rule names; exe tags are sanitized
    to never contain '~', so rsplit('~', 2) recovers the three fields unambiguously."""
    base, direction, exe = rn, "", ""
    parts = rn.rsplit("~", 2)
    if len(parts) == 3 and parts[1] in ("out", "in") and parts[2].lower().endswith(".exe") and "~" not in parts[2]:
        base, direction, exe = parts
    m = _RULE_TS_RE.match(base)
    if m: return m.group(2), direction, exe
    m = _RULE_OLD_RE.match(base)
    if m: return m.group(1), direction, exe
    return base, direction, exe

def parse_rule_name(rn):
    """Return display name. Accepts 'AppBlock_<ts>_<name>[~<dir>~<exe>]' and legacy 'AppBlock_<name>'."""
    return parse_rule_fields(rn)[0]

def get_blocked_rules():
    """Return [(rule_name, display_name)] for all AppBlock_ rules."""
    out = run_cmd(["netsh","advfirewall","firewall","show","rule","name=all"])
    rules = []
    for line in out.splitlines():
        if RULE_PREFIX in line:
            rn = line[line.find(RULE_PREFIX):].strip()
            if rn: rules.append((rn, parse_rule_name(rn)))
    return rules

def block_program(name, exe_path):
    if not exe_path or not exe_path.lower().endswith(".exe") or not os.path.exists(exe_path):
        return False, [], 0
    all_exes = find_all_exes(exe_path)
    # drop any existing rules for this program (new or legacy naming) to stay idempotent
    for old_rn in sorted(set(r for r, disp in get_blocked_rules() if disp == name)):
        run_cmd(["netsh","advfirewall","firewall","delete","rule",f"name={old_rn}"])
    base = rule_name_for(name)  # AppBlock_<ts>_<name>, shared batch prefix
    ok_count = 0; blocked_exes = []; rc_last = -1; used_tags = set()
    for exe in all_exes:
        stem, ext = os.path.splitext(os.path.basename(exe))
        stem = stem.replace("~", "_"); ext = ext.replace("~", "_")
        tag = stem + ext; n = 2
        while tag in used_tags: tag = f"{stem}#{n}{ext}"; n += 1
        used_tags.add(tag)
        for d in ["out","in"]:
            rule_name = f"{base}~{d}~{tag}"
            out, rc = run_cmd2(["netsh","advfirewall","firewall","add","rule",
                f"name={rule_name}",f"dir={d}","action=block",
                f"program={exe}","enable=yes","profile=any"])
            rc_last = rc
            if "\u786e\u5b9a" in out or "ok" in out.lower(): ok_count += 1
        blocked_exes.append(exe)
    ok = ok_count > 0
    log_action("block", name, base, ok, f"rules_ok={ok_count} rc_last={rc_last} exe={exe_path}")
    return ok, blocked_exes, ok_count

def unblock_program(name):
    ok_any = False
    for rn in sorted(set(r for r, disp in get_blocked_rules() if disp == name)):
        out, rc = run_cmd2(["netsh","advfirewall","firewall","delete","rule",f"name={rn}"])
        ok = "\u786e\u5b9a" in out or "ok" in out.lower()
        log_action("unblock", name, rn, ok, f"rc={rc}")
        ok_any = ok_any or ok
    return ok_any

def get_blocked_programs():
    return set(disp for _, disp in get_blocked_rules())

HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>AppNetCage</title>
<style>
*{margin:0;padding:0;box-sizing:border-box}
.conn-banner{display:none;position:fixed;top:0;left:0;right:0;background:#d93025;color:#fff;text-align:center;padding:10px 16px;font-size:14px;font-weight:600;z-index:9999;box-shadow:0 2px 8px rgba(0,0,0,.25)}
.conn-banner.show{display:block}
body{font-family:"Microsoft YaHei","Segoe UI",sans-serif;background:#f0f2f5;color:#333;display:flex;height:100vh;overflow:hidden}
#main{flex:1;overflow-y:auto;min-width:0;padding:0}
.main-fixed{position:sticky;top:0;z-index:100;background:#f0f2f5;padding:20px 20px 12px;border-bottom:1px solid #e0e0e0}
.header-row{display:flex;align-items:center;justify-content:space-between;margin-bottom:16px}
.header-right{display:flex;align-items:center;gap:12px}
h1{font-size:20px;color:#1a1a2e}
.toolbar{display:flex;align-items:center;gap:10px;margin-bottom:16px;flex-wrap:wrap}
.search-box{padding:8px 14px;border:1px solid #d0d0d0;border-radius:8px;font-size:14px;width:220px;outline:none}
.search-box:focus{border-color:#4a9eda;box-shadow:0 0 0 2px rgba(74,158,218,0.2)}
.btn{padding:7px 16px;border:1px solid #d0d0d0;border-radius:8px;background:#fff;cursor:pointer;font-size:13px;transition:all 0.15s;white-space:nowrap}
.btn:hover{background:#e8f0fe;border-color:#4a9eda}
.btn-primary{background:#4a9eda;color:#fff;border-color:#4a9eda}
.btn-primary:hover{background:#3a8ac8}
.btn-upd{display:none;background:#fff3e0;border-color:#fb8c00;color:#e65100;font-size:12px;padding:7px 12px;text-decoration:none}
  .btn-upd:hover{background:#ffe0b2;border-color:#ef6c00;text-decoration:none}
  .btn-lang{background:#f5f5f5;border-color:#ccc;font-size:12px;padding:7px 12px}
.btn-lang:hover{background:#e8f0fe;border-color:#4a9eda}
.btn-sep{width:1px;height:28px;background:#d0d0d0;margin:0 4px}
.status{font-size:13px;color:#888}
.tabs{display:flex;gap:0;margin-bottom:16px;border-bottom:2px solid #e0e0e0}
.tab{padding:10px 24px;cursor:pointer;font-size:14px;border:1px solid transparent;border-bottom:none;border-radius:8px 8px 0 0;background:#f5f5f5;color:#666;transition:all 0.15s}
.tab.active{background:#fff;border-color:#e0e0e0;color:#1a1a2e;font-weight:bold}
.tab:hover{background:#e8f0fe}
.grid-wrap{padding:16px 20px 20px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(120px,1fr));gap:12px}
.card{background:#fff;border:2px solid #e8e8e8;border-radius:12px;padding:16px 8px 12px;text-align:center;cursor:pointer;transition:all 0.15s;position:relative}
.card:hover{border-color:#4a9eda;transform:translateY(-2px);box-shadow:0 4px 12px rgba(0,0,0,0.1)}
.card.selected{border-color:#4a9eda;background:#e8f0fe}
.card.blocked{border-color:#e74c3c;background:#fde8e8}
.card .icon{width:48px;height:48px;margin:0 auto 8px;border-radius:8px;display:flex;align-items:center;justify-content:center;overflow:hidden}
.card .icon img{width:48px;height:48px;object-fit:contain;image-rendering:-webkit-optimize-contrast}
.card .icon .placeholder{font-size:32px;color:#ccc}
.card .name{font-size:11px;color:#555;line-height:1.3;word-break:break-all;height:32px;overflow:hidden}
.card.blocked .name{color:#c0392b}
.card .badge{position:absolute;top:6px;right:8px;font-size:14px}
#toast-container{position:fixed;top:0;left:0;right:0;bottom:0;display:flex;align-items:center;justify-content:center;z-index:9999;pointer-events:none;margin-right:320px}
.toast{padding:18px 32px;border-radius:12px;font-size:15px;font-weight:bold;box-shadow:0 8px 30px rgba(0,0,0,0.2);animation:toastIn 0.3s ease,toastOut 0.3s ease 2.7s forwards;max-width:500px;word-break:break-all;pointer-events:auto;text-align:center}
.toast-success{background:#e8f5e9;color:#2e7d32;border:2px solid #4caf50}
.toast-error{background:#ffebee;color:#c62828;border:2px solid #f44336}
.toast-warning{background:#fff3e0;color:#e65100;border:2px solid #ff9800}
.toast-info{background:#e3f2fd;color:#1565c0;border:2px solid #2196f3}
@keyframes toastIn{from{opacity:0;transform:scale(0.8)}to{opacity:1;transform:scale(1)}}
@keyframes toastOut{from{opacity:1}to{opacity:0;transform:scale(0.8)}}
#sidebar{width:320px;min-width:40px;max-width:600px;background:#fff;border-left:1px solid #e0e0e0;display:flex;flex-direction:column;position:relative;transition:width 0.2s;flex-shrink:0;overflow:hidden}
#sidebar.collapsed{width:40px!important;min-width:40px!important}
#sidebar.collapsed .log-content,#sidebar.collapsed .log-header-text,#sidebar.collapsed .log-body{display:none}
#sidebar.collapsed .log-header{padding:12px 6px;justify-content:center}
#sidebar.collapsed .log-header #log-clear{display:none}
#sidebar-resize{position:absolute;left:0;top:0;width:5px;height:100%;cursor:col-resize;z-index:5}
#sidebar-resize:hover{background:#4a9eda44}
.log-header{padding:12px 14px;border-bottom:1px solid #eee;display:flex;align-items:center;gap:8px;min-height:48px;flex-shrink:0}
.log-header-title{font-size:13px;font-weight:bold;color:#333;flex:1}
#sidebar-toggle{width:28px;height:28px;border-radius:6px;background:#f0f0f0;color:#666;border:1px solid #ddd;cursor:pointer;font-size:13px;display:flex;align-items:center;justify-content:center;flex-shrink:0}
#sidebar-toggle:hover{background:#e8f0fe;border-color:#4a9eda;color:#4a9eda}
#log-clear{background:#f0f0f0;border:1px solid #ddd;color:#888;border-radius:6px;padding:4px 12px;cursor:pointer;font-size:11px}
#log-clear:hover{background:#e8f0fe;border-color:#4a9eda;color:#4a9eda}
.log-content{flex:1;overflow-y:auto;padding:10px 14px;font-family:Consolas,"Courier New",monospace;font-size:12px;line-height:1.8;color:#555;background:#fafafa;white-space:pre-wrap;word-break:break-all}
.log-line{padding:1px 0}
.log-ok{color:#2e7d32}.log-err{color:#c62828}.log-warn{color:#e65100}
.log-sep{color:#999;border-top:1px solid #e8e8e8;margin:8px 0;padding-top:8px;font-weight:bold}

#cleanup-modal{display:none;position:fixed;inset:0;background:rgba(0,0,0,.35);z-index:10000;align-items:center;justify-content:center}
.cleanup-box{background:#fff;border-radius:12px;width:540px;max-width:92vw;max-height:80vh;display:flex;flex-direction:column;box-shadow:0 12px 40px rgba(0,0,0,.25)}
.cleanup-head{padding:14px 18px;border-bottom:1px solid #eee;display:flex;justify-content:space-between;align-items:center;font-weight:bold}
.cleanup-head button{border:none;background:none;font-size:16px;cursor:pointer;color:#888}
#cleanup-list{flex:1;overflow-y:auto;padding:8px 18px}
.cleanup-item{display:flex;align-items:center;gap:10px;padding:7px 4px;border-bottom:1px solid #f2f2f2;font-size:13px;cursor:pointer}
.cleanup-item input{flex-shrink:0}
.ci-prog{flex:1;word-break:break-all;display:flex;flex-direction:column;line-height:1.35}
.ci-exe{color:#888;font-size:11px}
.ci-cnt{color:#e67e22;font-size:11px;flex-shrink:0}
.ci-ts{color:#999;font-family:Consolas,monospace;font-size:12px;flex-shrink:0}
.cleanup-empty{padding:24px;text-align:center;color:#999}
.cleanup-foot{padding:12px 18px;border-top:1px solid #eee;display:flex;gap:10px;justify-content:flex-end}
</style>
</head>
<body>
<div class="conn-banner" id="conn-banner"></div>
<div id="main">
  <div class="main-fixed">
    <div class="header-row">
      <h1 id="app-title"></h1>
      <div class="header-right">
        <a class="btn btn-upd" id="btn-upd" target="_blank" rel="noopener"></a>
        <button class="btn btn-lang" id="btn-lang" onclick="toggleLang()"></button>
        <span class="status" id="status"></span>
      </div>
    </div>
    <div class="toolbar">
      <input class="search-box" type="text" id="search" oninput="filterCards()">
      <button class="btn" id="btn-select-all" onclick="selectAll()"></button>
      <button class="btn" id="btn-select-none" onclick="selectNone()"></button>
      <div class="btn-sep"></div>
      <button class="btn btn-primary" id="btn-block" onclick="doBlock()"></button>
      <button class="btn" id="btn-unblock" onclick="doUnblock()"></button>
      <button class="btn" id="btn-cleanup" onclick="openCleanup()"></button>
      <div class="btn-sep"></div>
      <button class="btn" id="btn-shutdown" onclick="doShutdown()"></button>
    </div>
    <div class="tabs">
      <div class="tab active" id="tab-installed" onclick="switchTab('installed')"></div>
      <div class="tab" id="tab-desktop" onclick="switchTab('desktop')"></div>
    </div>
  </div>
  <div class="grid-wrap"><div class="grid" id="grid"></div></div>
</div>
<div id="cleanup-modal">
  <div class="cleanup-box">
    <div class="cleanup-head"><span id="cleanup-title"></span><button onclick="closeCleanup()">&#10005;</button></div>
    <div id="cleanup-list"></div>
    <div class="cleanup-foot">
      <button class="btn" id="cleanup-selall" onclick="cleanupSelAll()"></button>
      <button class="btn" id="cleanup-del" onclick="doCleanup(false)"></button>
      <button class="btn btn-primary" id="cleanup-delall" onclick="doCleanup(true)"></button>
    </div>
  </div>
</div>
<div id="toast-container"></div>
<div id="sidebar">
  <div id="sidebar-resize"></div>
  <div class="log-header">
    <button id="sidebar-toggle" onclick="toggleSidebar()" title="Toggle">&#9654;</button>
    <span class="log-header-text log-header-title" id="log-title"></span>
    <span class="log-header-text"><button id="log-clear" onclick="clearLog()"></button></span>
  </div>
  <div class="log-content log-body" id="log"></div>
</div>
<script>
let programs={},desktopApps={},selected=new Set(),blocked=new Set();
let currentTab='installed',lang=localStorage.getItem('lang')||'zh';
let SESSION_TOKEN=null;
function _sessGet(){try{return sessionStorage.getItem('anc_sess')}catch(e){return null}}
function _sessSet(v){try{v?sessionStorage.setItem('anc_sess',v):sessionStorage.removeItem('anc_sess')}catch(e){}}
async function initAuth(){
  SESSION_TOKEN=_sessGet();
  const m=location.hash.match(/token=([A-Za-z0-9_\-]+)/);
  if(m){
    history.replaceState(null,'',location.pathname);
    try{
      const r=await fetch('/api/session',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:m[1]})});
      if(r.ok){const d=await r.json();SESSION_TOKEN=d.session;_sessSet(SESSION_TOKEN);return true}
    }catch(e){}
  }
  if(SESSION_TOKEN){
    try{const r=await fetch('/api/programs',{headers:{'X-Token':SESSION_TOKEN}});if(r.ok)return true}catch(e){}
    _sessSet(null);
  }
  document.body.innerHTML='<h1 style="margin:40px;color:#888;">'+t('noToken')+'</h1>';
  return false;
}
function api(url,opts){opts=opts||{};opts.headers=Object.assign({},opts.headers||{},{'X-Token':SESSION_TOKEN});return fetch(url,opts)}
const API='';

const T={
zh:{cleanupBtn:'🧹 清理规则',rulesHint:n=>`检测到 ${n} 条现存封禁规则 · 查看`,rulesHint0:'✓ 无残留封禁规则',cleanupTitle:'封禁规则管理',cleanupNone:'没有封禁规则',cleanupSelectAll:'全选',cleanupDelete:'删除选中',cleanupDeleteAll:'全部清除',cleanupConfirm:n=>`确定删除 ${n} 条规则？相关程序的网络将恢复。`,cleanupDone:n=>`已删除 ${n} 条规则`,dirIn:' · 入站',dirOut:' · 出站',legacyRule:'旧规则（无明细）',noToken:'请从工具自动打开的浏览器窗口访问（无有效会话）',connLost:'⚠ 服务连接中断，正在自动重连…（长时间未恢复请重新打开工具）',connBack:'✓ 服务连接已恢复',title:'\u{1f6e1}\uFE0F AppNetCage',search:'\u641c\u7d22\u7a0b\u5e8f...',selectAll:'\u5168\u9009',selectNone:'\u5168\u4e0d\u9009',block:'\u{1f512} \u5c01\u7981\u9009\u4e2d',unblock:'\u{1f513} \u89e3\u9664\u5c01\u7981',shutdown:'\u274C \u5173\u95ed\u5de5\u5177',langBtn:'English',tabAll:'\u{1f4e6} \u5168\u90e8\u7a0b\u5e8f',tabDesktop:'\u{1f5a5}\uFE0F \u684c\u9762\u5feb\u6377\u65b9\u5f0f',logTitle:'\u{1f4cb} \u8fd0\u884c\u65e5\u5fd7',logClear:'\u6e05\u7a7a',ready:'\u5c31\u7eea',loaded:n=>`\u5df2\u52a0\u8f7d ${n} \u4e2a\u7a0b\u5e8f`,loadedDetail:(n,d,b)=>`\u5df2\u52a0\u8f7d ${n} \u4e2a\u7a0b\u5e8f\uff08\u684c\u9762: ${d}\uff09\uff0c${b} \u4e2a\u5df2\u5c01\u7981`,status:(s,b,t2)=>`\u5df2\u9009 ${s} \u4e2a | \u5df2\u5c01\u7981 ${b} \u4e2a | \u5171 ${t2} \u4e2a`,confirmShutdown:n=>`确定关闭工具？\n已封禁的 ${n} 条规则会保留，断网仍生效。`,shutdownMsg:'\u5de5\u5177\u5df2\u5173\u95ed\u3002',selectFirstBlock:'\u8bf7\u5148\u9009\u62e9\u8981\u5c01\u7981\u7684\u7a0b\u5e8f',selectFirstUnblock:'\u8bf7\u5148\u9009\u62e9\u8981\u89e3\u9664\u7684\u7a0b\u5e8f',blocking:'\u6b63\u5728\u5c01\u7981\uff0c\u8bf7\u7a0d\u5019...',unblocking:'\u6b63\u5728\u89e3\u9664\u5c01\u7981...',closing:'\u6b63\u5728\u5173\u95ed...',blockDone:n=>`\u5c01\u7981\u5b8c\u6210\uff1a\u6210\u529f ${n} \u6761\u89c4\u5219`,blockDoneFail:(o,f)=>`\u5c01\u7981\u5b8c\u6210\uff1a\u6210\u529f ${o}\uff0c\u5931\u8d25 ${f}`,blockDoneSkip:(o,s)=>`\u5c01\u7981\u5b8c\u6210\uff1a\u6210\u529f ${o}\uff0c\u8df3\u8fc7 ${s}\uff08\u5df2\u5c01\u7981\uff09`,unblockDone:n=>`\u89e3\u9664\u5b8c\u6210\uff1a\u6062\u590d ${n} \u6761\u89c4\u5219`,sepBlock:'\u2501\u2501\u2501 \u5f00\u59cb\u5c01\u7981 \u2501\u2501\u2501',sepUnblock:'\u2501\u2501\u2501 \u89e3\u9664\u5c01\u7981 \u2501\u2501\u2501',sepCleanup:'━━━ 清理规则 ━━━',fwOn:'\u2713 \u9632\u706b\u5899\u5df2\u5f00\u542f\uff0c\u9ed8\u8ba4\u7b56\u7565: \u5165\u7ad9\u5141\u8bb8+\u51fa\u7ad9\u5141\u8bb8',skipBlocked:(n,c)=>`\u23ED \u8df3\u8fc7\uff08\u5df2\u5c01\u7981\uff09: ${n}\uff08${c} \u6761\u89c4\u5219\uff09`,skipUnblocked:n=>`\u23ED \u8df3\u8fc7\uff08\u672a\u5c01\u7981\uff09: ${n}`,noPath:n=>`\u274C \u627e\u4e0d\u5230\u7a0b\u5e8f\u8def\u5f84: ${n}`,blockEntry:(n,c)=>`  \u5c01\u7981: ${n}\uff08${c} \u6761\u89c4\u5219\uff09`,blockExe:n=>`    \u251C\u2500 ${n}`,unblockExe:n=>`    \u251C\u2500 ${n}`,delEntry:(n,c)=>`  删除规则: ${n}（${c} 条规则）`,delExe:n=>`    ├─ ${n}`,okEntry:n=>`  \u2705 \u6210\u529f: ${n}`,okUnblock:(n,c)=>`  \u2705 \u5df2\u89e3\u9664: ${n}\uff08${c} \u6761\u89c4\u5219\uff09`,failEntry:n=>`  \u274C \u5931\u8d25: ${n}`,doneBlock:(o,s,f)=>`\u2501\u2501\u2501 \u5b8c\u6210: \u6210\u529f ${o} \u6761\u89c4\u5219, \u8df3\u8fc7 ${s} \u6761\u89c4\u5219, \u5931\u8d25 ${f} \u6761\u89c4\u5219 \u2501\u2501\u2501`,doneUnblock:(o,s,f)=>`\u2501\u2501\u2501 \u5b8c\u6210: \u6210\u529f ${o} \u6761\u89c4\u5219, \u8df3\u8fc7 ${s} \u6761\u89c4\u5219, \u5931\u8d25 ${f} \u6761\u89c4\u5219 \u2501\u2501\u2501`,doneCleanup:(o,f)=>`━━━ 完成: 成功 ${o} 条规则, 失败 ${f} 条规则 ━━━`},
en:{cleanupBtn:'🧹 Cleanup Rules',rulesHint:n=>`${n} block rule(s) active · View`,rulesHint0:'✓ No block rules',cleanupTitle:'Block Rules',cleanupNone:'No block rules',cleanupSelectAll:'Select All',cleanupDelete:'Delete Selected',cleanupDeleteAll:'Delete All',cleanupConfirm:n=>`Delete ${n} rule(s)? Network will be restored for those programs.`,cleanupDone:n=>`Deleted ${n} rule(s)`,dirIn:' (in)',dirOut:' (out)',legacyRule:'legacy rule (no detail)',noToken:'Please use the browser window opened by the tool (no valid session).',connLost:'⚠ Connection lost, reconnecting... (restart the tool if this persists)',connBack:'✓ Connection restored',title:'\u{1f6e1}\uFE0F AppNetCage',search:'Search programs...',selectAll:'Select All',selectNone:'Deselect All',block:'\u{1f512} Block Selected',unblock:'\u{1f513} Unblock',shutdown:'\u274C Close Tool',langBtn:'\u7b80\u4f53\u4e2d\u6587',tabAll:'\u{1f4e6} All Programs',tabDesktop:'\u{1f5a5}\uFE0F Desktop Shortcuts',logTitle:'\u{1f4cb} Activity Log',logClear:'Clear',ready:'Ready',loaded:n=>`Loaded ${n} programs`,loadedDetail:(n,d,b)=>`Loaded ${n} programs (desktop: ${d}), ${b} blocked`,status:(s,b,t2)=>`${s} selected | ${b} blocked | ${t2} total`,confirmShutdown:n=>`Close this tool?\n${n} block rule(s) will STAY active after closing.`,shutdownMsg:'Tool closed.',selectFirstBlock:'Please select programs to block first',selectFirstUnblock:'Please select programs to unblock first',blocking:'Blocking, please wait...',unblocking:'Unblocking...',closing:'Closing...',blockDone:n=>`Blocked: ${n} rules created`,blockDoneFail:(o,f)=>`Blocked: ${o} succeeded, ${f} failed`,blockDoneSkip:(o,s)=>`Blocked: ${o} succeeded, ${s} skipped`,unblockDone:n=>`Unblocked: ${n} rules removed`,sepBlock:'\u2501\u2501\u2501 Block \u2501\u2501\u2501',sepUnblock:'\u2501\u2501\u2501 Unblock \u2501\u2501\u2501',sepCleanup:'━━━ Cleanup ━━━',fwOn:'\u2713 Firewall enabled, default policy: allow in/out',skipBlocked:(n,c)=>`\u23ED Skipped (already blocked): ${n} (${c} rules)`,skipUnblocked:n=>`\u23ED Skipped (not blocked): ${n}`,noPath:n=>`\u274C Path not found: ${n}`,blockEntry:(n,c)=>`  Block: ${n} (${c} rules)`,blockExe:n=>`    \u251C\u2500 ${n}`,unblockExe:n=>`    \u251C\u2500 ${n}`,delEntry:(n,c)=>`  Delete rules: ${n} (${c} rules)`,delExe:n=>`    ├─ ${n}`,okEntry:n=>`  \u2705 Success: ${n}`,okUnblock:(n,c)=>`  \u2705 Unblocked: ${n} (${c} rules)`,failEntry:n=>`  \u274C Failed: ${n}`,doneBlock:(o,s,f)=>`\u2501\u2501\u2501 Done: ${o} rules OK, ${s} skipped, ${f} failed \u2501\u2501\u2501`,doneUnblock:(o,s,f)=>`\u2501\u2501\u2501 Done: ${o} rules OK, ${s} skipped, ${f} failed \u2501\u2501\u2501`,doneCleanup:(o,f)=>`━━━ Done: ${o} rules OK, ${f} failed ━━━`}
};

function t(key,...args){const fn=T[lang][key];return typeof fn==='function'?fn(...args):fn}

function applyLang(){
  document.documentElement.lang=lang==='zh'?'zh-CN':'en';
  const el=id=>document.getElementById(id);
  el('app-title').textContent=t('title');
  el('search').placeholder=t('search');
  el('btn-select-all').textContent=t('selectAll');
  el('btn-select-none').textContent=t('selectNone');
  el('btn-block').textContent=t('block');
  el('btn-unblock').textContent=t('unblock');
  el('btn-shutdown').textContent=t('shutdown');
  el('btn-lang').textContent=t('langBtn');
  el('tab-installed').textContent=t('tabAll');
  el('tab-desktop').textContent=t('tabDesktop');
  el('log-title').textContent=t('logTitle');
  el('log-clear').textContent=t('logClear');
  el('btn-cleanup').textContent=window._ruleCount?(t('cleanupBtn')+' ('+window._ruleCount+')'):t('cleanupBtn');
  el('cleanup-title').textContent=t('cleanupTitle');
  el('cleanup-selall').textContent=t('cleanupSelectAll');
  el('cleanup-del').textContent=t('cleanupDelete');
  el('cleanup-delall').textContent=t('cleanupDeleteAll');
  updateStatus();render();
}

function toggleLang(){
  lang=lang==='zh'?'en':'zh';
  localStorage.setItem('lang',lang);
  applyLang();
  showToast(lang==='zh'?'\u5df2\u5207\u6362\u5230\u4e2d\u6587':'Switched to English','info');
  log(lang==='zh'?'\u5df2\u5207\u6362\u5230\u4e2d\u6587':'Switched to English','sep');
}

function showToast(msg,type){
  const c=document.getElementById('toast-container');
  const d=document.createElement('div');
  d.className='toast toast-'+(type||'info');
  d.textContent=msg;c.appendChild(d);
  setTimeout(()=>d.remove(),3200);
}

async function checkUpdate(){
  try{
    const r=await api('/api/update-check');
    if(!r.ok)return;
    const d=await r.json();
    if(d.update&&d.url){
      const b=document.getElementById('btn-upd');
      if(!b)return;
      b.href=d.url;
      b.textContent=lang==='zh'?('\u2b06 \u53d1\u73b0\u65b0\u7248 v'+d.latest):('\u2b06 Update v'+d.latest);
      b.style.display='inline-block';
      log(lang==='zh'?('\u2b06 \u53d1\u73b0\u65b0\u7248\u672c v'+d.latest+'\uff08\u5f53\u524d v'+d.current+'\uff09'):('\u2b06 Update available: v'+d.latest+' (current v'+d.current+')'),'sep');
    }
  }catch(e){}
}
async function loadPrograms(){
  const res=await api('/api/programs');
  const data=await res.json();
  programs=data.all;desktopApps=data.desktop;blocked=new Set(data.blocked);
  const total=Object.keys(programs).length;
  log(t('loadedDetail',total,Object.keys(desktopApps).length,blocked.size));
  showToast(t('loaded',total),'info');
  render();
}

function getCurrentApps(){return currentTab==='installed'?programs:desktopApps}

function render(){
  const grid=document.getElementById('grid');
  const apps=getCurrentApps();
  const kw=document.getElementById('search').value.toLowerCase();
  let html='';
  for(const[name,info]of Object.entries(apps)){
    if(kw&&!name.toLowerCase().includes(kw))continue;
    const sel=selected.has(name),blk=blocked.has(name);
    const cls=sel?'selected':(blk?'blocked':'');
    const iconHtml=info.icon?`<img src="data:image/bmp;base64,${info.icon}">`:'<div class="placeholder">\u{1f4cb}</div>';
    html+=`<div class="card ${cls}" onclick="toggle('${name.replace(/'/g,"\\'")}')"><div class="badge">${blk?'\u{1f512}':''}</div><div class="icon">${iconHtml}</div><div class="name">${name}</div></div>`;
  }
  grid.innerHTML=html;updateStatus();
}

function filterCards(){render()}
function toggle(name){if(selected.has(name))selected.delete(name);else selected.add(name);render()}
function selectAll(){const kw=document.getElementById('search').value.toLowerCase();for(const name of Object.keys(getCurrentApps())){if(!kw||name.toLowerCase().includes(kw))selected.add(name)}render()}
function selectNone(){selected.clear();render()}
function switchTab(tab){currentTab=tab;document.getElementById('tab-installed').className='tab'+(tab==='installed'?' active':'');document.getElementById('tab-desktop').className='tab'+(tab==='desktop'?' active':'');selected.clear();render()}
function updateStatus(){const total=Object.keys(programs).length;document.getElementById('status').textContent=t('status',selected.size,blocked.size,total)}

function log(msg,type){
  const el=document.getElementById('log');
  const cls=type==='ok'?'log-ok':type==='err'?'log-err':type==='warn'?'log-warn':type==='sep'?'log-sep':'';
  el.innerHTML+=`<div class="log-line ${cls}">${msg}</div>`;el.scrollTop=el.scrollHeight;
}
function clearLog(){document.getElementById('log').innerHTML=t('ready')}

function toggleSidebar(){const sb=document.getElementById('sidebar');const c=sb.classList.toggle('collapsed');document.getElementById('sidebar-toggle').textContent=c?'\u25C0':'\u25B6'}

(function(){
  const sb=document.getElementById('sidebar');const h=document.getElementById('sidebar-resize');
  let sx,sw;
  h.addEventListener('mousedown',e=>{e.preventDefault();sx=e.clientX;sw=sb.offsetWidth;
    const mv=e=>{const nw=sw-(e.clientX-sx);if(nw>=220&&nw<=600)sb.style.width=nw+'px'};
    const up=()=>{document.removeEventListener('mousemove',mv);document.removeEventListener('mouseup',up)};
    document.addEventListener('mousemove',mv);document.addEventListener('mouseup',up);
  });
})();

function renderEvents(events){
  for(const ev of(events||[])){
    let msg='';
    switch(ev.key){
      case'fwOn':msg=t('fwOn');break;
      case'skipBlocked':msg=t('skipBlocked',ev.name,ev.count);break;
      case'skipUnblocked':msg=t('skipUnblocked',ev.name);break;
      case'noPath':msg=t('noPath',ev.name);break;
      case'blockEntry':msg=t('blockEntry',ev.name,ev.count);break;
      case'blockExe':msg=t('blockExe',ev.name);break;
      case'unblockExe':msg=t('unblockExe',ev.name);break;
      case'delEntry':msg=t('delEntry',ev.name,ev.count);break;
      case'delExe':msg=t('delExe',ev.name?ev.name+(ev.dir==='out'?t('dirOut'):(ev.dir==='in'?t('dirIn'):'')):(ev.rule||t('legacyRule')));break;
      case'okEntry':msg=t('okEntry',ev.name);break;
      case'okUnblock':msg=t('okUnblock',ev.name,ev.count);break;
      case'failEntry':msg=t('failEntry',ev.name);break;
      default:msg=ev.key;
    }
    log(msg,ev.type==='ok'?'ok':ev.type==='err'?'err':ev.type==='warn'?'warn':'');
  }
}

async function doBlock(){
  if(!selected.size){showToast(t('selectFirstBlock'),'warning');return}
  log(t('sepBlock'),'sep');showToast(t('blocking'),'info');
  try{
    const res=await api('/api/block',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({names:[...selected]})});
    const data=await res.json();
    renderEvents(data.events);
    log(t('doneBlock',data.rules_ok||0,data.rules_skip||0,data.rules_fail||0),'sep');
    data.results.forEach(r=>{if(r.ok)blocked.add(r.name)});
    const rok=data.rules_ok||0,rskip=data.rules_skip||0,rfail=data.rules_fail||0;
    if(rfail>0)showToast(t('blockDoneFail',rok,rfail),'error');
    else if(rskip>0)showToast(t('blockDoneSkip',rok,rskip),'warning');
    else showToast(t('blockDone',rok),'success');
  }catch(e){log('\u274C ERROR: '+e.message,'err');showToast('Error: '+e.message,'error')}
  selected.clear();render();
}

async function doUnblock(){
  if(!selected.size){showToast(t('selectFirstUnblock'),'warning');return}
  log(t('sepUnblock'),'sep');showToast(t('unblocking'),'info');
  try{
    const res=await api('/api/unblock',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({names:[...selected]})});
    const data=await res.json();
    renderEvents(data.events);
    log(t('doneUnblock',data.rules_ok||0,data.rules_skip||0,data.rules_fail||0),'sep');
    data.results.forEach(r=>{if(r.ok)blocked.delete(r.name)});
    showToast(t('unblockDone',data.rules_ok||0),'success');
  }catch(e){log('\u274C ERROR: '+e.message,'err');showToast('Error: '+e.message,'error')}
  selected.clear();render();
}


async function refreshRulesHint(){
  try{
    const r=await api('/api/rules');const d=await r.json();
    const n=(d.rules||[]).length;window._ruleCount=n;
    const b=document.getElementById('btn-cleanup');
    if(b){b.textContent=n?(t('cleanupBtn')+' ('+n+')'):t('cleanupBtn');b.style.borderColor=n?'#e67e22':'';b.style.color=n?'#e67e22':''}
  }catch(e){}
}
function _fmtTs(rn){
  const m=rn.match(/^AppBlock_(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})_/);
  return m?(m[1]+'-'+m[2]+'-'+m[3]+' '+m[4]+':'+m[5]+':'+m[6]):'-';
}
function renderCleanupList(list){
  const box=document.getElementById('cleanup-list');
  if(!list.length){box.innerHTML='<div class="cleanup-empty">'+t('cleanupNone')+'</div>';return}
  const groups=new Map();
  for(const r of list){
    if(!groups.has(r.rule_name))groups.set(r.rule_name,{rule_name:r.rule_name,program:r.program,dir:r.dir||'',exe:r.exe||'',count:0});
    groups.get(r.rule_name).count++;
  }
  box.innerHTML=[...groups.values()].map(g=>{
    const dirTxt=g.dir?(g.dir==='out'?t('dirOut'):t('dirIn')):'';
    const detail=g.exe?(g.exe+dirTxt):t('legacyRule');
    const cnt=g.count>1?('<span class="ci-cnt">\u00d7'+g.count+'</span>'):'';
    return '<label class="cleanup-item"><input type="checkbox" data-count="'+g.count+'" value="'+g.rule_name.replace(/"/g,'&quot;')+'" checked><span class="ci-prog"><span class="ci-name">'+g.program+'</span><span class="ci-exe">'+detail+'</span></span>'+cnt+'<span class="ci-ts">'+_fmtTs(g.rule_name)+'</span></label>';
  }).join('');
}
async function openCleanup(){
  try{
    const r=await api('/api/rules');const d=await r.json();
    window._rules=d.rules||[];
    if(!window._rules.length){showToast(t('cleanupNone'),'warning');return}
    renderCleanupList(window._rules);
    document.getElementById('cleanup-modal').style.display='flex';
  }catch(e){showToast('Error: '+e.message,'error')}
}
function closeCleanup(){document.getElementById('cleanup-modal').style.display='none'}
function cleanupSelAll(){document.querySelectorAll('#cleanup-list input').forEach(i=>i.checked=true)}
async function doCleanup(all){
  const boxes=[...document.querySelectorAll('#cleanup-list input:checked')];
  const realCount=boxes.reduce((s,i)=>s+(+i.dataset.count||1),0);
  let names=all?null:boxes.map(i=>i.value);
  if(!all&&!(names&&names.length)){showToast(t('cleanupNone'),'warning');return}
  if(!confirm(t('cleanupConfirm',all?(window._rules||[]).length:realCount)))return;
  log(t('sepCleanup'),'sep');
  try{
    const body=all?{all:true}:{rule_names:names};
    const r=await api('/api/cleanup',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const d=await r.json();
    renderEvents(d.events);
    log(t('doneCleanup',d.count||0,d.rules_fail||0),'sep');
    if(d.still_blocked)blocked=new Set(d.still_blocked);
    render();
    showToast(t('cleanupDone',d.count||0),'success');
    closeCleanup();refreshRulesHint();
  }catch(e){showToast('Error: '+e.message,'error')}
}
async function doShutdown(){
  if(!confirm(t('confirmShutdown',window._ruleCount||0)))return;
  showToast(t('closing'),'info');
  await api('/api/shutdown',{method:'POST'});
  document.body.innerHTML=`<h1 style="margin:40px;color:#888;">${t('shutdownMsg')}</h1>`;
}

(async()=>{if(await initAuth()){applyLang();loadPrograms();refreshRulesHint();beatLoop();checkUpdate()}})();
let _connDown=false;
function setConn(down){
  if(down===_connDown)return;
  _connDown=down;
  try{
    const b=document.getElementById('conn-banner');
    if(b){b.textContent=t(down?'connLost':'connBack');b.classList.toggle('show',down)}
    if(!down)log(t('connBack'),'ok');
  }catch(e){}
}
async function beatLoop(){
  while(true){
    try{
      const r=await api('/api/beat');
      if(r.ok){setConn(false);const rd=r.body.getReader();while(true){const s=await rd.read();if(s.done)break}}
    }catch(e){}
    setConn(true);
    await new Promise(res=>setTimeout(res,2000));
  }
}
// Tab close == "Close Tool": say goodbye on unload (keepalive fetch still
// delivers after the page starts tearing down); an F5 reload re-requests
// within a second and cancels the exit server-side. e.persisted means the
// page went to the back/forward cache and may come back — not a real unload.
window.addEventListener('pagehide',function(e){
  if(e.persisted)return;
  try{api('/api/bye',{method:'POST',keepalive:true})}catch(e){}
});
</script>
</body>
</html>"""

# ---- token auth (B): one-time URL token exchanged for a session token, memory only ----
URL_TOKEN = None      # one-time, from URL fragment; burned after first exchange
SESSION_TOKEN = None  # per-process session token, required on every /api call
BYE_AT = [None]       # set when the page announces unload (/api/bye); any new request clears it

def _issue_session():
    global SESSION_TOKEN
    SESSION_TOKEN = secrets.token_urlsafe(32)
    return SESSION_TOKEN

UPDATE_CACHE = {"at": 0.0, "data": None}


def update_check():
    # Check GitHub Releases for a newer version. Never raises, offline-safe.
    # Successful results are cached for one hour.
    import json as _json, re as _re, time as _time, urllib.request as _u
    if UPDATE_CACHE["data"] is not None and _time.time() - UPDATE_CACHE["at"] < 3600:
        return UPDATE_CACHE["data"]
    out = {"ok": True, "update": False, "current": __version__, "latest": __version__, "url": "", "checked": False}
    try:
        req = _u.Request(
            "https://api.github.com/repos/FatFatYoung/AppNetCage/releases/latest",
            headers={"User-Agent": "AppNetCage/" + __version__, "Accept": "application/vnd.github+json"})
        rel = _json.load(_u.urlopen(req, timeout=5))
        latest = (rel.get("tag_name") or "").lstrip("vV")
        def vt(s):
            nums = _re.findall(r"\d+", s)
            return tuple(int(x) for x in (nums + ["0"] * 4)[:4])
        out["checked"] = True
        if latest:
            out["latest"] = latest
            if vt(latest) > vt(__version__):
                out["update"] = True
                out["url"] = rel.get("html_url") or ""
        UPDATE_CACHE.update({"at": _time.time(), "data": out})
    except Exception:
        pass  # offline or API error: report checked=false, cache nothing
    return out


class Handler(SimpleHTTPRequestHandler):
    def _auth_ok(self):
        return SESSION_TOKEN is not None and self.headers.get("X-Token", "") == SESSION_TOKEN

    def _deny(self):
        self.send_response(401)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(b'{"error": "unauthorized"}')

    def do_GET(self):
        if self.path == "/" or self.path == "/index.html":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(HTML.encode("utf-8"))
        elif self.path.startswith("/api/"):
            if not self._auth_ok(): return self._deny()
            if self.path == "/api/programs":
                all_progs = get_installed_programs()
                desktop_names = set(get_desktop_shortcuts().keys())
                all_data = {}; desktop_data = {}
                for name, exe in all_progs.items():
                    icon = get_icon_base64(exe)
                    entry = {"exe": exe, "icon": icon}
                    all_data[name] = entry
                    if name in desktop_names: desktop_data[name] = entry
                blocked = sorted(get_blocked_programs())
                self._json({"all": all_data, "desktop": desktop_data, "blocked": blocked})
            elif self.path == "/api/rules":
                rules = []
                for rn, disp in get_blocked_rules():
                    _, rule_dir, rule_exe = parse_rule_fields(rn)
                    rules.append({"rule_name": rn, "program": disp, "dir": rule_dir, "exe": rule_exe})
                self._json({"rules": rules})
            elif self.path == "/api/update-check":
                self._json(update_check())
            elif self.path == "/api/beat":
                # Long-lived keepalive: an OPEN request IS the "browser page
                # is still here" signal for the watchdog. Background-tab timer
                # throttling and tab freeze cannot drop an established TCP
                # stream, so the service survives while the page is open.
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    while True:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                        time.sleep(2)  # quick dead-socket detection on tab close
                except Exception:
                    pass  # client went away: wrapper drops in_flight, watchdog starts grace
                return
            else:
                self.send_response(404); self.end_headers()
        else:
            self.send_response(404); self.end_headers()

    def do_POST(self):
        try: self._do_POST()
        except Exception as e:
            self._json({"error": str(e), "events": [{"type":"err","key":"failEntry","name":str(e)}], "results": []})

    def _do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode("utf-8")
        data = json.loads(body) if body else {}

        if self.path == "/api/session":
            global URL_TOKEN, SESSION_TOKEN
            if URL_TOKEN is not None and data.get("token") == URL_TOKEN:
                URL_TOKEN = None  # one-time: burn it
                self._json({"session": _issue_session()})
            elif self._auth_ok():
                self._json({"session": SESSION_TOKEN})
            else:
                self._deny()
            return

        if not self._auth_ok(): return self._deny()

        if self.path == "/api/bye":
            # The page is unloading (tab / window closed or navigating away):
            # same intent as the "Close Tool" button — exit shortly, keep the
            # rules. A new request within EXIT_BYE_SEC (e.g. an F5 reload)
            # clears this and the watchdog stays put.
            BYE_AT[0] = time.time()
            self._json({"ok": True})
            return

        if self.path == "/api/block":
            ensure_firewall_on()
            all_progs = get_installed_programs()
            results = []; events = []
            rules_ok = 0; rules_skip = 0; rules_fail = 0
            events.append({"type":"info","key":"fwOn"})
            for name in data.get("names", []):
                if name in get_blocked_programs():
                    skip_rules = len(find_all_exes(all_progs.get(name,""))) * 2
                    rules_skip += skip_rules
                    events.append({"type":"warn","key":"skipBlocked","name":name,"count":skip_rules})
                    continue
                exe = all_progs.get(name, "")
                if not exe:
                    rules_fail += 2
                    events.append({"type":"err","key":"noPath","name":name})
                    results.append({"name":name,"ok":False}); continue
                ok, blocked_exes, rule_count = block_program(name, exe)
                events.append({"type":"info","key":"blockEntry","name":name,"count":rule_count})
                for e in blocked_exes:
                    events.append({"type":"info","key":"blockExe","name":os.path.basename(e),"path":e})
                if ok:
                    rules_ok += rule_count
                    events.append({"type":"ok","key":"okEntry","name":name})
                else:
                    rules_fail += len(blocked_exes)*2
                    events.append({"type":"err","key":"failEntry","name":name})
                results.append({"name":name,"ok":ok})
            self._json({"results":results,"events":events,
                        "rules_ok":rules_ok,"rules_skip":rules_skip,"rules_fail":rules_fail})

        elif self.path == "/api/unblock":
            all_progs = get_installed_programs()
            results = []; events = []
            rules_ok = 0; rules_skip = 0; rules_fail = 0
            for name in data.get("names", []):
                if name not in get_blocked_programs():
                    rules_skip += 2
                    events.append({"type":"warn","key":"skipUnblocked","name":name})
                    continue
                exe = all_progs.get(name, "")
                rule_count = len(find_all_exes(exe))*2 if exe else 2
                ok = unblock_program(name)
                if ok:
                    rules_ok += rule_count
                    events.append({"type":"ok","key":"okUnblock","name":name,"count":rule_count})
                    for e in (find_all_exes(exe) if exe else []):
                        events.append({"type":"info","key":"unblockExe","name":os.path.basename(e),"path":e})
                else:
                    rules_fail += rule_count
                    events.append({"type":"err","key":"failEntry","name":name})
                results.append({"name":name,"ok":ok})
            self._json({"results":results,"events":events,
                        "rules_ok":rules_ok,"rules_skip":rules_skip,"rules_fail":rules_fail})

        elif self.path == "/api/cleanup":
            all_rules = get_blocked_rules()
            share = {}
            for rn, disp in all_rules: share[rn] = share.get(rn, 0) + 1
            rmap = dict(all_rules)
            if data.get("all"):
                targets = list(dict.fromkeys(rmap.keys()))
            else:
                targets = list(dict.fromkeys(rn for rn in data.get("rule_names", []) if rn in rmap))
            events = []; deleted = []; count = 0; rules_fail = 0
            groups = {}
            for rn in targets: groups.setdefault(rmap.get(rn, "?"), []).append(rn)
            for prog, rns in groups.items():
                events.append({"type":"info","key":"delEntry","name":prog,
                               "count":sum(share.get(rn, 1) for rn in rns)})
                ok_any = False
                for rn in rns:
                    _, rule_dir, rule_exe = parse_rule_fields(rn)
                    out, rc = run_cmd2(["netsh","advfirewall","firewall","delete","rule",f"name={rn}"])
                    ok = "\u786e\u5b9a" in out or "ok" in out.lower()
                    log_action("cleanup", rmap.get(rn, "?"), rn, ok, f"rc={rc}")
                    w = share.get(rn, 1)
                    if ok: deleted.append(rn); count += w; ok_any = True
                    else: rules_fail += w
                    events.append({"type":"ok" if ok else "err","key":"delExe",
                                   "name":rule_exe,"dir":rule_dir,"rule":rn})
                events.append({"type":"ok" if ok_any else "err",
                               "key":"okEntry" if ok_any else "failEntry","name":prog})
            self._json({"deleted": deleted, "count": count, "events": events,
                        "rules_ok": count, "rules_fail": rules_fail,
                        "still_blocked": sorted(get_blocked_programs())})

        elif self.path == "/api/shutdown":
            self._json({"ok": True})
            threading.Thread(target=lambda: os._exit(0), daemon=True).start()
        else:
            self.send_response(404); self.end_headers()

    def _json(self, data):
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def log_message(self, format, *args): pass

class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True

if __name__ == "__main__":
    if not is_admin(): run_as_admin()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)  # OS-assigned port (B)
    port = server.server_address[1]
    URL_TOKEN = secrets.token_urlsafe(32)  # one-time token, memory only
    threading.Thread(target=lambda: webbrowser.open(f"http://127.0.0.1:{port}/#token={URL_TOKEN}"), daemon=True).start()
    import time
    last_heartbeat = [time.time()]
    in_flight = [0]
    orig_GET = Handler.do_GET
    def _wg(self):
        BYE_AT[0] = None  # any live request means the page is still around
        last_heartbeat[0] = time.time(); in_flight[0] += 1
        try: orig_GET(self)
        finally: in_flight[0] -= 1; last_heartbeat[0] = time.time()
    Handler.do_GET = _wg
    orig_POST = Handler.do_POST
    def _wp(self):
        BYE_AT[0] = None  # any live request means the page is still around
        last_heartbeat[0] = time.time(); in_flight[0] += 1
        try: orig_POST(self)
        finally: in_flight[0] -= 1; last_heartbeat[0] = time.time()
    Handler.do_POST = _wp
    def watchdog():
        # Two self-exit paths, both keeping the firewall rules (same end state
        # as the page's "Close Tool" button):
        #  * the page said goodbye (/api/bye on tab close): exit after
        #    EXIT_BYE_SEC unless a new request arrives first (an F5 reload
        #    re-requests within a second and cancels the exit);
        #  * nothing connected at all for EXIT_IDLE_SEC (browser crashed): the
        #    long-lived /api/beat request doubles as the "page is here" signal
        #    (in_flight > 0), so this only fires once every connection is gone.
        # A large wall-clock jump means the system was suspended: restart the
        # grace periods so the browser can reconnect after resume.
        last_tick = time.time()
        while True:
            time.sleep(1)
            now = time.time()
            if now - last_tick > 30:
                last_heartbeat[0] = now  # system was suspended: restart grace
                BYE_AT[0] = None
            last_tick = now
            if (BYE_AT[0] is not None and in_flight[0] == 0
                    and now - BYE_AT[0] > EXIT_BYE_SEC
                    and now - last_heartbeat[0] > EXIT_BYE_SEC):
                os._exit(0)  # page closed: same as the Close Tool button
            if in_flight[0] == 0 and now - last_heartbeat[0] > EXIT_IDLE_SEC:
                os._exit(0)
    threading.Thread(target=watchdog, daemon=True).start()
    server.serve_forever()
