#!/usr/bin/env python3
"""
CPA自助维护助手 (CPA Auto-Assistant)

用法:
    python cpa.py setup              - 交互式配置（首次使用前运行）
    python cpa.py add    [数量]      - 纯新增凭证
    python cpa.py clean              - 扫描盘点 + 清理死号
    python cpa.py auto   [阈值]      - 自动维护水位（清理 + 补差值）
    python cpa.py status             - 快速查看战力（只读盘点）
    python cpa.py export             - 导出有效凭证为本地 JSON

附加参数:
  --log                         - 打印 _core.py 的执行日志 (默认不打印)
"""

from __future__ import annotations

import json, os, random, sys, time, uuid, tempfile, math
from pathlib import Path
from curl_cffi import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _core import run as acquire, detect_network

KEY_CACHE = Path.home() / ".cliproxy_mgmt_key"
CONFIG_PATH = Path.home() / ".cpa_config.json"
TEST_URL = "https://chatgpt.com/backend-api/wham/usage"
INVALID_CODES = {"token_invalidated", "invalid_token", "token_expired", "token_revoked"}

USAGE = """\
╔═════════════════════════════════════════════╗
║  CPA自助维护助手 (CPA Auto-Assistant)       ║
╚═════════════════════════════════════════════╝
用法: python cpa.py <命令>

命令:
  setup          - 交互式配置（首次使用前运行）
  add    [数量]  - 纯新增凭证 (如: python cpa.py add 3)
  clean          - 扫描盘点 + 清理死号
  auto   [阈值]  - 自动维护水位 (如: python cpa.py auto 5)
  status         - 快速查看战力（只读盘点，不清理）
  export         - 导出有效凭证为本地 JSON 备份

参数:
  --log          - 打印 _core.py 日志"""


# ═══════════════════════════════════════════════════════════════════════════════
#  配置文件管理
# ═══════════════════════════════════════════════════════════════════════════════

def _is_interactive() -> bool:
    try:
        return os.isatty(sys.stdin.fileno())
    except Exception:
        return False

def _load_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}

def _save_config(cfg: dict):
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        CONFIG_PATH.chmod(0o600)
    except OSError:
        pass

def _get_setting(key: str, env_var: str, default: str | None = None) -> str | None:
    """优先级：环境变量 > 配置文件 > 默认值"""
    v = os.environ.get(env_var, "").strip()
    if v:
        return v
    cfg = _load_config()
    v = cfg.get(key, "")
    if isinstance(v, str):
        v = v.strip()
    if v:
        return v
    return default


# ═══════════════════════════════════════════════════════════════════════════════
#  配置与鉴权
# ═══════════════════════════════════════════════════════════════════════════════

def _load_key() -> str:
    try: return KEY_CACHE.read_text().strip()
    except Exception: return ""

def _save_key(key: str):
    try: KEY_CACHE.write_text(key); KEY_CACHE.chmod(0o600)
    except OSError: pass

def _prompt_key() -> str:
    if not _is_interactive():
        print("  ✗ 未配置管理密码。请先运行: python cpa.py setup")
        sys.exit(1)
    v = input("  管理密码: ").strip()
    if not v: print("  ✗ 不能为空"); sys.exit(1)
    _save_key(v); return v

def _ensure_key() -> str:
    # 1. 环境变量
    k = os.environ.get("CLI_PROXY_KEY", "").strip()
    if k: return k
    # 2. 配置文件
    cfg = _load_config()
    k = cfg.get("cli_proxy_key", "")
    if isinstance(k, str):
        k = k.strip()
    if k:
        hide = k[:3] + "***" + k[-3:] if len(k) > 6 else "***"
        print(f"  密码 [配置文件: {hide}]")
        _save_key(k)
        return k
    # 3. 本地缓存文件
    k = _load_key()
    if k:
        hide = k[:3] + "***" + k[-3:] if len(k) > 6 else "***"
        print(f"  密码 [已保存: {hide}]")
        return k
    # 4. 交互输入 / 报错
    return _prompt_key()

def _api(url: str, key: str, method: str = "GET", data: dict | None = None):
    try:
        r = requests.request(method, url, json=data,
                             headers={"Authorization": f"Bearer {key}"}, timeout=30)
        return r.json()
    except Exception:
        return None

def _api_with_retry(url: str, key: str, method: str = "GET", data: dict | None = None):
    resp = _api(url, key, method, data)
    is_invalid = False
    if isinstance(resp, dict) and resp.get("error"):
        err_msg = str(resp.get("error", ""))
        status = resp.get("status_code", 0)
        if status == 401 or "unauthorized" in err_msg.lower() or "invalid" in err_msg.lower():
            is_invalid = True
    if is_invalid:
        print("  ✗ 密码无效或无权访问")
        key = _prompt_key()
        resp = _api(url, key, method, data)
    return resp, key

def _get_base() -> str:
    # 环境变量 > 配置文件 > 交互/报错
    url = _get_setting("cli_proxy_url", "CLI_PROXY_URL")
    if url:
        return url.rstrip("/")
    if not _is_interactive():
        print("  ✗ 未配置 CLIProxy 地址。请先运行: python cpa.py setup")
        sys.exit(1)
    v = input("  CLIProxy 地址 [http://localhost:8317]: ").strip()
    url = v or "http://localhost:8317"
    return url.rstrip("/")

def _resolve_proxy() -> str | None:
    # 环境变量 > 配置文件
    net_proxy = _get_setting("network_proxy", "NETWORK_PROXY")
    if net_proxy:
        return net_proxy

    print("\n  检测网络...")
    loc, ip = detect_network()
    if loc in ("CN", "HK"):
        print(f"  ⚠ {loc} ({ip})，需要代理")
        if not _is_interactive():
            print("  ✗ 未配置 NETWORK_PROXY / network_proxy。请先配置当前机器可用的代理地址。")
            sys.exit(1)
        while True:
            v = input("  代理地址(当前机器可用，必填): ").strip()
            if v:
                return v
            print("  ✗ 代理地址不能为空，请重新输入。")
    elif loc:
        print(f"  ✓ {loc} ({ip})")
        if _is_interactive():
            if input("  使用代理? (y/N): ").strip().lower() == "y":
                return input("  代理地址: ").strip() or None
    return None


# ═══════════════════════════════════════════════════════════════════════════════
#  内部：逐个验证凭证健康度
# ═══════════════════════════════════════════════════════════════════════════════

def _check_token(base: str, name: str, key: str, auth_index: str, account_id: str) -> tuple[bool, str, int]:
    """验证单个凭证的有效性和剩余额度"""
    hdrs = {"Authorization": "Bearer " + "$" + "TOKEN" + "$", "Content-Type": "application/json",
            "User-Agent": "codex_cli_rs/0.76.0 (Debian 13.0.0; x86_64) WindowsTerminal"}
    if account_id: hdrs["Chatgpt-Account-Id"] = account_id

    resp = _api(f"{base}/v0/management/api-call", key, "POST", {
        "authIndex": auth_index, "method": "GET", "url": TEST_URL, "header": hdrs,
    })
    if not resp: return True, "跳过", 100

    inner = {}
    try: inner = json.loads(resp.get("body", ""))
    except Exception: pass

    err = inner.get("error") if isinstance(inner, dict) else None
    if isinstance(err, dict):
        code = str(err.get("code", "")).lower()
        if code in INVALID_CODES or "invalidated" in str(err.get("message", "")).lower():
            return False, code, 0

    if resp.get("status_code") == 401: return False, "401 Unauthorized", 0

    used_percent = 0
    try:
        if isinstance(inner, dict):
            pw = inner.get("rate_limit", {}).get("primary_window", {})
            if "used_percent" in pw: used_percent = int(pw['used_percent'])
    except Exception: pass

    remain = max(0, 100 - used_percent)
    if("team" in name):
        return True, f"team账号，额度剩余 {remain}%", remain
    elif remain < 20:
        return False, f"额度剩余 {remain}%", remain
    else:
        return True, f"额度剩余 {remain}%", remain


def _scan_pool(base: str, key: str) -> tuple[str, list, list, float]:
    """
    扫描代理池所有凭证，返回 (key, valid_names, invalid_list, equiv_full)
    invalid_list = [(name, reason), ...]
    """
    print("\n  获取凭证列表...")
    data, key = _api_with_retry(f"{base}/v0/management/auth-files", key)
    if not data or "files" not in data:
        print("  ✗ 无法获取列表"); return key, [], [], 0.0

    files = [f for f in data["files"] if not f.get("runtime_only")]
    if not files:
        print("  ✓ 代理池为空"); return key, [], [], 0.0

    print(f"  共 {len(files)} 个，逐个验证...\n{'─' * 47}")

    valid, invalid = [], []
    total_remain = 0
    for i, f in enumerate(files):
        idx = f.get("auth_index", "")
        name = f.get("name", "?")
        aid = str(f.get("id_token", {}).get("chatgpt_account_id", "")) if isinstance(f.get("id_token"), dict) else ""

        if not idx:
            print(f"  [{i+1}/{len(files)}] {name:<35} ⚠ 格式不支持，跳过"); valid.append(name); continue

        sys.stdout.write(f"  [{i+1}/{len(files)}] {name:<35} "); sys.stdout.flush()
        ok, reason, remain = _check_token(base, name, key, idx, aid)

        if ok:
            print(f"✓ {reason}"); valid.append(name); total_remain += remain
        else:
            print(f"✗ 死号 ({reason})"); invalid.append((name, reason))

        if i < len(files) - 1: time.sleep(random.uniform(2.0, 5.0))

    equiv_full = total_remain / 100.0
    avg_remain = (total_remain / len(valid)) if valid else 0.0

    print(f"\n╔═════════════════════════════════════════════╗")
    print(f"║  【代理池健康度盘点】                       ║")
    print(f"╟─────────────────────────────────────────────╢")
    print(f"║  ▶ 扫描总数: {len(files)} 号{' '*25}║")
    print(f"║  ▶ 死号数量: {len(invalid)} 个{' '*25}║")
    print(f"║  ▶ 存活有效: {len(valid)} 个{' '*25}║")
    print(f"║                                             ║")
    print(f"║  ▶ 平均单号剩余额度: {avg_remain:.1f}%{' '*19}║")
    print(f"║  ▶ 代理池总可用战力: 约合 {equiv_full:.1f} 个满血号{' '*7}║")
    print(f"╚═════════════════════════════════════════════╝\n")

    return key, valid, invalid, equiv_full


# ═══════════════════════════════════════════════════════════════════════════════
#  命令：setup（交互式配置）
# ═══════════════════════════════════════════════════════════════════════════════

def run_setup():
    print("\n  交互式配置向导\n" + "─" * 47)
    cfg = _load_config()

    # CLIProxy URL
    cur = cfg.get("cli_proxy_url", "")
    hint = f" [当前: {cur}]" if cur else " [如: http://192.168.1.100:8317]"
    v = input(f"  CLIProxy 地址{hint}: ").strip()
    if v:
        cfg["cli_proxy_url"] = v
    elif not cur:
        cfg["cli_proxy_url"] = "http://localhost:8317"
        print(f"    → 使用默认: {cfg['cli_proxy_url']}")

    # 管理密码
    cur = cfg.get("cli_proxy_key", "")
    hint = " [当前: ***，回车保持不变]" if cur else ""
    v = input(f"  管理密码{hint}: ").strip()
    if v:
        cfg["cli_proxy_key"] = v
        _save_key(v)

    # 网络代理
    cur = cfg.get("network_proxy", "")
    hint = f" [当前: {cur}]" if cur else " [留空=自动检测；CN/HK 环境会要求你输入当前机器可用代理]"
    v = input(f"  网络代理{hint}: ").strip()
    if v:
        cfg["network_proxy"] = v
    elif not cur:
        cfg["network_proxy"] = ""

    _save_config(cfg)
    print(f"\n  ✓ 配置已保存到 {CONFIG_PATH}")
    print(f"  后续命令将自动读取配置，无需再次输入。\n")


# ═══════════════════════════════════════════════════════════════════════════════
#  命令：add
# ═══════════════════════════════════════════════════════════════════════════════

def run_add(base: str, key: str, count: int, enable_log: bool = False) -> str:
    if count <= 0: return key
    proxy = _resolve_proxy()
    print(f"\n{'─' * 47}\n  开始获取 {count} 个新凭证 (代理: {proxy or '直连'})\n{'─' * 47}\n")

    ok, fail = 0, 0
    attempts = 0
    max_attempts = count * 3
    max_attempts_env = os.environ.get("CPA_MAX_ATTEMPTS", "").strip()
    if max_attempts_env.isdigit():
        max_attempts = max(count, int(max_attempts_env))

    while ok < count and attempts < max_attempts:
        attempts += 1
        print(f"[{ok+1}/{count}] (尝试 {attempts}) 获取凭证...")
        try:
            cred = acquire(proxy, enable_log=enable_log)
            email = cred.get("email", "?")
            print(f"  ✓ {email}")

            fname = f"{uuid.uuid4().hex}.json"
            tmp = os.path.join(tempfile.gettempdir(), fname)
            with open(tmp, "w") as f: json.dump(cred, f, ensure_ascii=False, indent=2)

            ep = f"{base}/v0/management/auth-files?name={fname}"
            resp, key = _api_with_retry(ep, key, "POST", cred)
            if resp and resp.get("status") == "ok":
                print(f"  ✓ 上传: {fname}")
                try: os.remove(tmp)
                except OSError: pass
                ok += 1
            else:
                print(f"  ✗ 上传失败, 保留: {tmp}"); fail += 1
        except Exception as e:
            err_msg = str(e).replace("\n", " ")
            if len(err_msg) > 150: err_msg = err_msg[:150] + "..."

            if "unsupported_email" in err_msg.lower() or "not supported" in err_msg.lower() or "invalid authorization step" in err_msg.lower():
                print(f"  ⚠ 不支持或会话失效，自动跳过")
            else:
                print(f"  ✗ {err_msg}")
                fail += 1
        print()

    print(f"{'═' * 47}\n  增加完毕: {ok}/{count} 成功  {fail} 失败\n{'═' * 47}")
    return key


# ═══════════════════════════════════════════════════════════════════════════════
#  命令：status（只读盘点）
# ═══════════════════════════════════════════════════════════════════════════════

def run_status(base: str, key: str):
    _scan_pool(base, key)


# ═══════════════════════════════════════════════════════════════════════════════
#  命令：clean（盘点 + 清理）
# ═══════════════════════════════════════════════════════════════════════════════

def run_clean(base: str, key: str, auto_confirm: bool = False) -> tuple[str, float]:
    """返回 (新key, 折合满血号数量)"""
    key, valid, invalid, equiv_full = _scan_pool(base, key)

    if not invalid: return key, equiv_full

    if not auto_confirm:
        if not _is_interactive():
            print(f"  非交互模式，自动确认删除 {len(invalid)} 个失效凭证")
        elif input(f"  确认删除这 {len(invalid)} 个失效凭证? (y/N): ").strip().lower() != "y":
            print("  取消清理"); return key, equiv_full

    d = 0
    for n, _ in invalid:
        r = _api(f"{base}/v0/management/auth-files?name={n}", key, "DELETE")
        if r and r.get("status") == "ok": d += 1
    print(f"  ✓ 成功删除 {d} 个失效凭证。")

    return key, equiv_full


# ═══════════════════════════════════════════════════════════════════════════════
#  命令：auto（自动维护水位）
# ═══════════════════════════════════════════════════════════════════════════════

def run_auto(base: str, key: str, target: float, enable_log: bool = False):
    print(f"\n  [自动维护模式] 目标总战力阈值: {target} 个满血号")
    key, equiv_full = run_clean(base, key, auto_confirm=True)

    if equiv_full >= target:
        print(f"\n  ✓ 当前总战力 ({equiv_full:.1f}) 达标。无需补充。")
    else:
        diff = target - equiv_full
        need_to_add = math.ceil(diff)
        print(f"\n  ⚠ 当前战力 ({equiv_full:.1f}) 低于阈值 ({target})。")
        print(f"  计算差值为 {diff:.1f}，准备向上取整自动补充 {need_to_add} 个新满血号...")
        time.sleep(2)
        run_add(base, key, need_to_add, enable_log=enable_log)


# ═══════════════════════════════════════════════════════════════════════════════
#  命令：export（导出备份）
# ═══════════════════════════════════════════════════════════════════════════════

def run_export(base: str, key: str):
    print("\n  获取凭证列表...")
    data, key = _api_with_retry(f"{base}/v0/management/auth-files", key)
    if not data or "files" not in data:
        print("  ✗ 无法获取列表"); return

    files = [f for f in data["files"] if not f.get("runtime_only")]
    if not files:
        print("  ✓ 代理池为空，无可导出内容"); return

    ts = time.strftime("%Y%m%d_%H%M%S")
    out_path = f"cpa_export_{ts}.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(files, f, ensure_ascii=False, indent=2)

    print(f"  ✓ 已导出 {len(files)} 个凭证 → {out_path}")


# ═══════════════════════════════════════════════════════════════════════════════
#  程序入口
# ═══════════════════════════════════════════════════════════════════════════════

def main():
    args = sys.argv[1:]

    enable_log = False
    if "--log" in args:
        enable_log = True
        args.remove("--log")

    if not args or args[0] not in ("add", "clean", "auto", "status", "export", "setup"):
        print(USAGE); sys.exit(0)

    cmd = args[0]
    # cmd='add'

    # setup 命令不需要 key/base
    if cmd == "setup":
        print("╔═════════════════════════════════════════════╗")
        print("║  CPA自助维护助手 (CPA Auto-Assistant)       ║")
        print("╚═════════════════════════════════════════════╝")
        run_setup()
        return

    print("╔═════════════════════════════════════════════╗")
    print("║  CPA自助维护助手 (CPA Auto-Assistant)       ║")
    print("╚═════════════════════════════════════════════╝")

    key = _ensure_key()
    base = _get_base()

    if cmd == "add":
        count = 1
        if len(args) > 1 and args[1].isdigit():
            count = int(args[1])
        elif _is_interactive():
            count = int(input("  新增数量 [1]: ").strip() or "1")
        # 非交互无参数时默认 1
        run_add(base, key, count, enable_log=enable_log)

    elif cmd == "clean":
        run_clean(base, key, auto_confirm=False)

    elif cmd == "auto":
        target = 0.0
        if len(args) > 1:
            try: target = float(args[1])
            except ValueError: pass
        if target <= 0:
            if _is_interactive():
                val = input("  动态设置满血号战力警戒线 (如输入 5.0): ").strip()
                try: target = float(val) if val else 5.0
                except ValueError: target = 5.0
            else:
                target = 5.0
                print(f"  非交互模式，使用默认阈值: {target}")
        run_auto(base, key, target, enable_log=enable_log)

    elif cmd == "status":
        run_status(base, key)

    elif cmd == "export":
        run_export(base, key)
    else:
        run_add(base, key, 1, enable_log=enable_log)


if __name__ == "__main__":
    main()
