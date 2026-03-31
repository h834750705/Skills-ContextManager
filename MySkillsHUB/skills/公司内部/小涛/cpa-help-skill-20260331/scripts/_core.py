"""
凭证获取核心模块 - Generator.email 自动获取版
所有 HTTP 请求统一走 curl_cffi Session（代理 + TLS 指纹伪装）
邮箱和验证码通过 Generator.email 网页解析自动获取
"""

from __future__ import annotations

import json
import re
import time
import secrets
import hashlib
import base64
import urllib.parse
import random
import string
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

from curl_cffi import requests

# ═══════════════════════════════════════════════════════════════════════════════
#  常量 & 配置
# ═══════════════════════════════════════════════════════════════════════════════

AUTH_URL = "https://auth.openai.com/oauth/authorize"
TOKEN_URL = "https://auth.openai.com/oauth/token"
CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
DEFAULT_REDIRECT_URI = "http://localhost:1455/auth/callback"
DEFAULT_SCOPE = "openid email profile offline_access"

IMPERSONATE_TARGET = "chrome"

# Generator.email 配置
GENERATOR_EMAIL_BASE = "https://generator.email"
GENERATOR_EMAIL_POLL_INTERVAL = 6
GENERATOR_EMAIL_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/110.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
_LAST_OTP_CODE_BY_EMAIL: Dict[str, str] = {}

# OpenAI API 端点
OPENAI_API_ENDPOINTS = {
    "sentinel": "https://sentinel.openai.com/backend-api/sentinel/req",
    "signup": "https://auth.openai.com/api/accounts/authorize/continue",
    "register": "https://auth.openai.com/api/accounts/user/register",
    "password_verify": "https://auth.openai.com/api/accounts/password/verify",
    "send_otp": "https://auth.openai.com/api/accounts/email-otp/send",
    "validate_otp": "https://auth.openai.com/api/accounts/email-otp/validate",
    "create_account": "https://auth.openai.com/api/accounts/create_account",
    "select_workspace": "https://auth.openai.com/api/accounts/workspace/select",
}

# 验证码匹配正则
OTP_CODE_PATTERN = r"(?<!\d)(\d{6})(?!\d)"

# 随机用户名
FIRST_NAMES = [
    "James", "John", "Robert", "Michael", "William", "David", "Richard",
    "Emma", "Olivia", "Ava", "Isabella", "Sophia", "Mia", "Charlotte",
    "Alex", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Jamie",
    "Liam", "Noah", "Ethan", "Lucas", "Mason", "Oliver", "Elijah",
    "Grace", "Lily", "Chloe", "Zoey", "Nora", "Aria", "Hazel",
]

# ═══════════════════════════════════════════════════════════════════════════════
#  基础工具函数
# ═══════════════════════════════════════════════════════════════════════════════

def _b64url_no_pad(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

def _sha256_b64url(s: str) -> str:
    return _b64url_no_pad(hashlib.sha256(s.encode("ascii")).digest())

def _pkce_verifier() -> str:
    return secrets.token_urlsafe(64)

def _resp_summary(resp, label: str = "") -> str:
    url = str(resp.url) if hasattr(resp, "url") else "?"
    short_url = url if len(url) <= 80 else url[:77] + "..."
    body_preview = ""
    try:
        if resp.text: body_preview = resp.text[:200].replace("\n", " ")
    except Exception:
        pass
    prefix = f"[{label}] " if label else ""
    method = resp.request.method if hasattr(resp, 'request') else ''
    return f"{prefix}{resp.status_code} {method} {short_url} | {body_preview}"

def _check(resp, label: str, log_func: Callable[[str], None], *, allow: tuple[int, ...] = (200,)) -> None:
    if resp.status_code not in allow:
        msg = _resp_summary(resp, label)
        log_func(f"✗ {label} 请求失败: {msg}")
        raise RuntimeError(f"{label} 请求失败 (HTTP {resp.status_code}): {resp.text[:300]}")

def _parse_callback_url(url: str) -> Dict[str, str]:
    c = url.strip()
    if not c: return {"code": "", "state": "", "error": "", "error_description": ""}
    if "://" not in c:
        c = f"http://localhost/?{c}" if "=" in c else f"http://{c}"
    parsed = urllib.parse.urlparse(c)
    q = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    frag = urllib.parse.parse_qs(parsed.fragment, keep_blank_values=True)
    for k, v in frag.items():
        if k not in q: q[k] = v
    def g(k): return (q.get(k, [""])[0] or "").strip()
    code, state = g("code"), g("state")
    if code and not state and "#" in code: code, state = code.split("#", 1)
    return {"code": code, "state": state, "error": g("error"), "error_description": g("error_description")}

def _jwt_claims(id_token: str) -> Dict[str, Any]:
    if not id_token or id_token.count(".") < 2: return {}
    pb64 = id_token.split(".")[1]
    pad = "=" * ((4 - len(pb64) % 4) % 4)
    try: return json.loads(base64.urlsafe_b64decode(pb64 + pad).decode("utf-8"))
    except Exception: return {}


def _extract_workspace_id_from_auth_cookie(auth_cookie: str | None) -> str | None:
    """从 oai-client-auth-session cookie 提取 workspace_id。"""
    raw = str(auth_cookie or "").strip()
    if not raw:
        return None

    segments = raw.split(".")
    if not segments:
        return None

    for idx in range(len(segments)):
        segment = segments[idx]
        if not segment:
            continue
        try:
            pad = "=" * ((4 - (len(segment) % 4)) % 4)
            decoded = json.loads(
                base64.urlsafe_b64decode((segment + pad).encode("ascii")).decode("utf-8")
            )
        except Exception:
            continue
        if not isinstance(decoded, dict):
            continue

        workspaces = decoded.get("workspaces") or []
        if isinstance(workspaces, list) and workspaces:
            workspace_id = str((workspaces[0] or {}).get("id") or "").strip()
            if workspace_id:
                return workspace_id

        auth_claims = decoded.get("https://api.openai.com/auth") or {}
        if isinstance(auth_claims, dict):
            for key in ("chatgpt_workspace_id", "workspace_id", "default_workspace_id"):
                workspace_id = str(auth_claims.get(key) or "").strip()
                if workspace_id:
                    return workspace_id
    return None

def _generate_password(length=14) -> str:
    lower, upper, digits, special = string.ascii_lowercase, string.ascii_uppercase, string.digits, "!@#$%&*"
    pwd = [random.choice(lower), random.choice(upper), random.choice(digits), random.choice(special)]
    all_chars = lower + upper + digits + special
    pwd += [random.choice(all_chars) for _ in range(length - 4)]
    random.shuffle(pwd)
    return "".join(pwd)

def _generate_random_user_info() -> dict:
    """生成随机用户信息"""
    from datetime import datetime
    name = random.choice(FIRST_NAMES)
    current_year = datetime.now().year
    birth_year = random.randint(current_year - 45, current_year - 18)
    birth_month = random.randint(1, 12)
    if birth_month in [1, 3, 5, 7, 8, 10, 12]:
        birth_day = random.randint(1, 31)
    elif birth_month in [4, 6, 9, 11]:
        birth_day = random.randint(1, 30)
    else:
        birth_day = random.randint(1, 28)
    birthdate = f"{birth_year}-{birth_month:02d}-{birth_day:02d}"
    return {"name": name, "birthdate": birthdate}

@dataclass(frozen=True)
class OAuthStart:
    auth_url: str
    state: str
    code_verifier: str
    redirect_uri: str

def generate_oauth_url(*, redirect_uri: str = DEFAULT_REDIRECT_URI, scope: str = DEFAULT_SCOPE) -> OAuthStart:
    state = secrets.token_urlsafe(16)
    verifier = _pkce_verifier()
    params = {
        "client_id": CLIENT_ID, "response_type": "code", "redirect_uri": redirect_uri,
        "scope": scope, "state": state, "code_challenge": _sha256_b64url(verifier),
        "code_challenge_method": "S256", "prompt": "login",
        "id_token_add_organizations": "true", "codex_cli_simplified_flow": "true",
    }
    return OAuthStart(
        auth_url=f"{AUTH_URL}?{urllib.parse.urlencode(params)}",
        state=state, code_verifier=verifier, redirect_uri=redirect_uri,
    )

# ═══════════════════════════════════════════════════════════════════════════════
#  Generator.email 邮箱模块
# ═══════════════════════════════════════════════════════════════════════════════

def _parse_generator_user_domain(html: str) -> tuple[str, str] | None:
    """从 generator.email 页面提取用户名和域名。"""
    if not html:
        return None
    user_match = re.search(r'id="userName"[^>]*value="([^"]+)"', html, re.I)
    domain_match = re.search(r'id="domainName2"[^>]*value="([^"]+)"', html, re.I)
    if not user_match or not domain_match:
        return None
    username = user_match.group(1).strip()
    domain = domain_match.group(1).strip()
    if not username or not domain:
        return None
    return username, domain


def _parse_generator_email(html: str) -> str | None:
    """从 generator.email 页面提取邮箱地址。"""
    if not html:
        return None
    match = re.search(r'id="email_ch_text"[^>]*>([^<]+)</span>', html, re.I)
    if not match:
        match = re.search(r'id="email_ch_text"[^>]*>([^<]+)<', html, re.I)
    if match:
        email = match.group(1).strip()
        if email and "@" in email:
            return email

    user_domain = _parse_generator_user_domain(html)
    if not user_domain:
        return None
    username, domain = user_domain
    return f"{username}@{domain}"


def _sanitize_generator_username(username: str) -> str:
    """按 generator.email 前端规则清洗用户名。"""
    return re.sub(r"[^a-zA-Z_0-9.-]", "", username or "").lower()


def _build_generator_surl(email: str) -> str | None:
    """构造 generator.email 的 surl cookie 值。"""
    if not email or "@" not in email:
        return None
    username, domain = email.split("@", 1)
    safe_user = _sanitize_generator_username(username)
    if not safe_user or not domain:
        return None
    return f"{domain.lower()}/{safe_user}"


def _normalize_generator_surl(surl: str | None) -> str | None:
    """规范化 surl，确保尾部斜杠存在。"""
    if not surl:
        return None
    normalized = str(surl).strip().strip("/")
    return f"{normalized}/" if normalized else None


def _build_generator_mailbox_url(surl: str) -> str:
    path = (surl or "").strip().strip("/")
    return f"{GENERATOR_EMAIL_BASE}/{path}"


def _resolve_generator_surl(email: str, email_id: str | None) -> str | None:
    """从 service_id 或邮箱地址解析 surl。"""
    if email_id:
        if "/" in email_id and "@" not in email_id:
            return _normalize_generator_surl(email_id)
        if "@" in email_id:
            return _normalize_generator_surl(_build_generator_surl(email_id))
    return _normalize_generator_surl(_build_generator_surl(email))


def _fetch_generator_mailbox_content(
    session: requests.Session,
    email_id: str | None,
    email: str,
) -> str | None:
    """读取 generator.email 邮箱页面源码。"""
    surl = _resolve_generator_surl(email, email_id)
    if not surl:
        return None
    mailbox_url = _build_generator_mailbox_url(surl)
    response = session.get(
        mailbox_url,
        headers=GENERATOR_EMAIL_HEADERS,
        cookies={"surl": surl},
        timeout=30,
    )
    if response.status_code != 200:
        return None
    return response.text or ""


def _snapshot_generator_codes(
    email_id: str | None,
    email: str,
    proxy: str | None,
) -> set[str]:
    """抓取当前邮箱页面，返回已存在验证码快照。"""
    session = requests.Session(impersonate=IMPERSONATE_TARGET)
    if proxy:
        session.proxies = {"http": proxy, "https": proxy}
    try:
        content = _fetch_generator_mailbox_content(session, email_id, email)
        if not content:
            return set()
        return set(_extract_verification_codes(content))
    except Exception:
        return set()


def create_generator_email(proxy: str | None = None) -> tuple[str, str, str]:
    """
    通过 Generator.email 网页创建临时邮箱。
    返回 (email, password, service_id/surl)
    """
    password = _generate_password()
    session = requests.Session(impersonate=IMPERSONATE_TARGET)
    if proxy:
        session.proxies = {"http": proxy, "https": proxy}

    response = session.get(
        GENERATOR_EMAIL_BASE,
        headers=GENERATOR_EMAIL_HEADERS,
        timeout=30,
    )

    if response.status_code != 200:
        raise RuntimeError(f"Generator.email 创建邮箱失败: HTTP {response.status_code} - {response.text[:200]}")

    email = _parse_generator_email(response.text or "")
    if not email:
        raise RuntimeError("Generator.email 页面解析失败：未找到邮箱地址")

    service_id = _normalize_generator_surl(_build_generator_surl(email))
    if not service_id:
        raise RuntimeError(f"Generator.email 无法构造 service_id: {email}")

    return email, password, service_id


def create_temp_email(proxy: str | None = None) -> tuple[str, str, str]:
    """兼容旧调用：内部已切换为 Generator.email。"""
    return create_generator_email(proxy)

def _extract_verification_codes(content: str, pattern: str = OTP_CODE_PATTERN) -> list[str]:
    """从邮件内容中提取候选验证码（按匹配顺序去重）。"""
    if not content:
        return []

    results: list[str] = []

    def add_codes(codes: list[str]) -> None:
        for code in codes:
            if not code or code == "177010":
                continue
            if code not in results:
                results.append(code)

    direct = re.findall(r"Your ChatGPT code is (\d{6})", content, re.I)
    if direct:
        add_codes(direct)
        return results

    contextual = re.findall(r"(?:openai|chatgpt)[\s\S]{0,200}?(\d{6})", content, re.I)
    if contextual:
        add_codes(contextual)
        if results:
            return results

    if "openai" in content.lower() or "chatgpt" in content.lower():
        generic = re.findall(pattern, content, re.I)
        if generic:
            flattened: list[str] = []
            for item in generic:
                if isinstance(item, str):
                    flattened.append(item)
                elif isinstance(item, tuple) and item:
                    flattened.append(item[0])
            add_codes(flattened)
    return results


def _extract_verification_code(content: str, pattern: str = OTP_CODE_PATTERN) -> str | None:
    """兼容旧调用：返回第一个候选验证码。"""
    codes = _extract_verification_codes(content, pattern)
    return codes[0] if codes else None


def _mark_otp_code_as_seen(email: str, code: str) -> bool:
    """
    标记并判断 OTP 是否是该邮箱的新验证码。
    返回 True 表示新验证码；False 表示与上次重复。
    """
    key = (email or "").strip().lower()
    if not key or not code:
        return False
    last_code = _LAST_OTP_CODE_BY_EMAIL.get(key)
    if last_code == code:
        return False
    _LAST_OTP_CODE_BY_EMAIL[key] = code
    return True


def wait_for_verification_email(
    email_id: str | None,
    email: str,
    proxy: str | None,
    log_func: Callable,
    timeout: int = 120,
    exclude_codes: set[str] | None = None,
) -> str | None:
    """
    通过 Generator.email 页面轮询收件箱，等待并提取 OpenAI 验证码。
    """
    start_time = time.time()
    blocked_codes = set(exclude_codes or set())
    session = requests.Session(impersonate=IMPERSONATE_TARGET)
    if proxy:
        session.proxies = {"http": proxy, "https": proxy}

    surl = _resolve_generator_surl(email, email_id)
    if not surl:
        log_func(f"  无法构造 Generator.email surl: {email}")
        return None

    mailbox_url = _build_generator_mailbox_url(surl)
    cookies = {"surl": surl}

    while time.time() - start_time < timeout:
        try:
            response = session.get(mailbox_url, headers=GENERATOR_EMAIL_HEADERS, cookies=cookies, timeout=30)
            if response.status_code != 200:
                elapsed = int(time.time() - start_time)
                log_func(f"  等待验证码... ({elapsed}s/{timeout}s) [HTTP {response.status_code}]")
                time.sleep(GENERATOR_EMAIL_POLL_INTERVAL)
                continue

            content = response.text or ""
            candidates = _extract_verification_codes(content)
            if candidates:
                for code in candidates:
                    if code in blocked_codes:
                        continue
                    if not _mark_otp_code_as_seen(email, code):
                        continue
                    if "openai" in content.lower() or "chatgpt" in content.lower():
                        return code
                elapsed = int(time.time() - start_time)
                log_func(f"  收到重复验证码，继续等待... ({elapsed}s/{timeout}s)")
                time.sleep(GENERATOR_EMAIL_POLL_INTERVAL)
                continue

        except Exception as e:
            log_func(f"  检查邮件异常: {e}")

        elapsed = int(time.time() - start_time)
        log_func(f"  等待验证码... ({elapsed}s/{timeout}s)")
        time.sleep(GENERATOR_EMAIL_POLL_INTERVAL)

    return None


# ═══════════════════════════════════════════════════════════════════════════════
#  Sentinel & 辅助
# ═══════════════════════════════════════════════════════════════════════════════

def _get_sentinel_token(s: requests.Session, did: str, log_func: Callable, flow: str = "authorize_continue") -> Optional[str]:
    """获取 Sentinel token"""
    try:
        sen_req_body = json.dumps({"p": "", "id": did, "flow": flow}, separators=(",", ":"))
        r = s.post(
            OPENAI_API_ENDPOINTS["sentinel"],
            headers={
                "origin": "https://sentinel.openai.com",
                "referer": "https://sentinel.openai.com/backend-api/sentinel/frame.html?sv=20260219f9f6",
                "content-type": "text/plain;charset=UTF-8",
            },
            data=sen_req_body,
            timeout=15,
        )
        if r.status_code == 200:
            token = r.json().get("token")
            log_func(f"  Sentinel token 获取成功")
            return token
        else:
            log_func(f"  Sentinel 检查失败: {r.status_code}")
            return None
    except Exception as e:
        log_func(f"  Sentinel 检查异常: {e}")
        return None


def _build_sentinel_header(did: str, sen_token: str, flow: str = "authorize_continue") -> str:
    """构造 OpenAI Sentinel 请求头值"""
    return json.dumps(
        {"p": "", "t": "", "c": sen_token, "id": did, "flow": flow},
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _extract_continue_url(payload: Any) -> Optional[str]:
    """从响应结构中提取 continue_url"""
    keys = ("continue_url", "next_url", "redirect_url", "callback_url", "url")

    def extract_from_dict(data: Dict[str, Any]) -> Optional[str]:
        for key in keys:
            value = str(data.get(key) or "").strip()
            if value:
                return value
        return None

    def walk(node: Any, depth: int = 0) -> Optional[str]:
        if depth > 5:
            return None
        if isinstance(node, dict):
            direct = extract_from_dict(node)
            if direct:
                return direct
            for value in node.values():
                found = walk(value, depth + 1)
                if found:
                    return found
            return None
        if isinstance(node, list):
            for item in node:
                found = walk(item, depth + 1)
                if found:
                    return found
            return None
        return None

    return walk(payload)


def _normalize_auth_url(url: str) -> str:
    """将 auth 相对路径归一化为绝对 URL。"""
    normalized = str(url or "").strip()
    if not normalized:
        return ""
    if normalized.startswith("/"):
        return f"https://auth.openai.com{normalized}"
    return normalized


def _resolve_continue_url(*payloads: Any, default: str = "") -> str:
    """
    从多个 payload 中按顺序选取第一个可用 continue_url。
    语义对齐 codex-manager：优先使用当前步骤返回值。
    """
    for payload in payloads:
        candidate = _extract_continue_url(payload)
        if candidate:
            return _normalize_auth_url(candidate)
    return _normalize_auth_url(default)


def _extract_continue_url_from_html(html: str) -> str:
    """从 HTML 文本中提取可能的下一跳 URL。"""
    if not html:
        return ""

    candidates: list[str] = []
    static_ext = (".svg", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".css", ".js", ".woff", ".woff2")

    def add_candidate(raw: str) -> None:
        value = str(raw or "").strip()
        if not value:
            return
        value = value.replace("\\/", "/").replace("\\u002F", "/")
        value = value.replace("&amp;", "&")
        lower = value.lower().split("?", 1)[0]
        if lower.endswith(static_ext) or "/assets/" in lower or "auth-cdn.oaistatic.com" in lower:
            return
        if "/add-phone" in lower and "skip" not in lower:
            return
        if value.startswith("http://") or value.startswith("https://"):
            if "auth.openai.com" not in value:
                return
        elif not value.startswith("/"):
            return
        if value not in candidates:
            candidates.append(value)

    json_like = re.findall(
        r'"(?:continue_url|next_url|redirect_url|callback_url)"\s*:\s*"([^"]+)"',
        html,
        re.I,
    )
    for item in json_like:
        add_candidate(item)

    hrefs = re.findall(r'href=["\']([^"\']+)["\']', html, re.I)
    for item in hrefs:
        add_candidate(item)

    absolutes = re.findall(r'https://auth\.openai\.com[^"\'\s<>]+', html, re.I)
    for item in absolutes:
        add_candidate(item)

    generic_paths = re.findall(
        r'["\'](\/[^"\']*(?:consent|callback|workspace|organization|phone|otp|verify)[^"\']*)["\']',
        html,
        re.I,
    )
    for item in generic_paths:
        add_candidate(item)

    if not candidates:
        return ""

    priority = [
        "/sign-in-with-chatgpt/codex/consent",
        "callback",
        "code=",
        "workspace",
        "organization",
        "skip",
    ]
    for marker in priority:
        for candidate in candidates:
            if marker in candidate:
                return _normalize_auth_url(candidate)

    return _normalize_auth_url(candidates[0])


def _try_skip_add_phone(
    session: requests.Session,
    referer_url: str,
    log_func: Callable[[str], None],
    did: str,
) -> str:
    """
    尝试跳过 add-phone 步骤并提取下一跳 continue_url。
    """
    endpoints = [
        "https://auth.openai.com/api/accounts/phone/skip",
        "https://auth.openai.com/api/accounts/add-phone/skip",
        "https://auth.openai.com/api/accounts/phone-verification/skip",
    ]
    headers = {
        "accept": "application/json",
        "content-type": "application/json",
        "origin": "https://auth.openai.com",
        "referer": referer_url or "https://auth.openai.com/add-phone",
        "oai-device-id": did,
    }
    for endpoint in endpoints:
        try:
            resp = session.post(
                endpoint,
                headers=headers,
                data="{}",
                allow_redirects=False,
                timeout=15,
            )
            log_func(f"  尝试跳过手机号: {endpoint} -> {resp.status_code}")
            if resp.status_code != 200:
                continue
            try:
                payload = resp.json()
            except Exception:
                continue
            resolved = _resolve_continue_url(payload)
            if resolved:
                return resolved
        except Exception as e:
            log_func(f"  跳过手机号接口异常: {e}")
    return ""


def _extract_flow_paths_from_html(html: str, limit: int = 20) -> list[str]:
    """从 HTML 中提取可能和流程相关的路径，便于诊断。"""
    if not html:
        return []
    matches = re.findall(
        r'(/[^"\'\s<>]{0,240}(?:phone|otp|consent|callback|workspace|organization)[^"\'\s<>]*)',
        html,
        re.I,
    )
    unique: list[str] = []
    for item in matches:
        normalized = item.replace("\\/", "/").replace("&amp;", "&")
        if normalized not in unique:
            unique.append(normalized)
        if len(unique) >= limit:
            break
    return unique


def _follow_redirects_for_code(
    s: requests.Session,
    start_url: str,
    log_func: Callable,
    referer: Optional[str] = None,
    max_redirects: int = 16,
) -> Optional[str]:
    """跟随重定向链，直到拿到 callback code"""
    current_url = start_url
    headers = {
        "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "upgrade-insecure-requests": "1",
    }
    if referer:
        headers["referer"] = referer

    for i in range(max_redirects):
        response = s.get(current_url, headers=headers, allow_redirects=False, timeout=30)
        final_url = str(response.url)
        log_func(f"  重定向 {i+1}/{max_redirects}: {response.status_code} {final_url[:120]}...")

        if "code=" in final_url and "state=" in final_url:
            return final_url

        if response.status_code not in [301, 302, 303, 307, 308]:
            return None

        location = response.headers.get("Location") or ""
        if not location:
            return None

        next_url = urllib.parse.urljoin(current_url, location)
        if "code=" in next_url and "state=" in next_url:
            return next_url

        current_url = next_url
        headers["referer"] = final_url

    return None


def _build_result_from_token_data(token_data: Dict[str, Any], password: str) -> Dict[str, Any]:
    """将 OAuth token 响应组装为 cpa 所需结果。"""
    id_token = (token_data.get("id_token") or "").strip()
    claims = _jwt_claims(id_token)
    auth_claims = claims.get("https://api.openai.com/auth") or {}
    now = int(time.time())
    expires_in = int(token_data.get("expires_in") or 0)
    return {
        "email": str(claims.get("email") or "").strip(),
        "password": password,
        "id_token": id_token,
        "access_token": (token_data.get("access_token") or "").strip(),
        "refresh_token": (token_data.get("refresh_token") or "").strip(),
        "account_id": str(auth_claims.get("chatgpt_account_id") or "").strip(),
        "last_refresh": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
        "type": "codex",
        "expired": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + max(expires_in, 0))),
    }


def _oauth_login_flow_fallback(
    email: str,
    password: str,
    mail_token: str | None,
    proxy: str | None,
    log_func: Callable[[str], None],
) -> Dict[str, Any] | None:
    """
    兜底链路：按 codex-manager 的旧版 OAuth 登录流程获取 callback/token。
    用于主链路在 add-phone 等页面阻断时继续完成授权。
    """
    log_func("  [兜底] 启动 OAuth 登录链路 ...")

    s = requests.Session(impersonate=IMPERSONATE_TARGET)
    if proxy:
        s.proxies = {"http": proxy, "https": proxy}

    oauth = generate_oauth_url()
    try:
        r = s.get(oauth.auth_url, timeout=20)
        log_func(_resp_summary(r, "fallback-authorize"))
    except Exception as e:
        log_func(f"  [兜底] 访问 authorize 失败: {e}")
        return None

    did = s.cookies.get("oai-did")
    if not did:
        log_func("  [兜底] 未获取到 oai-did，放弃兜底")
        return None

    sen_token = _get_sentinel_token(s, did, log_func, flow="authorize_continue")
    login_headers = {
        "referer": "https://auth.openai.com/log-in",
        "accept": "application/json",
        "content-type": "application/json",
    }
    if sen_token:
        login_headers["openai-sentinel-token"] = _build_sentinel_header(
            did, sen_token, flow="authorize_continue"
        )

    try:
        r = s.post(
            OPENAI_API_ENDPOINTS["signup"],
            headers=login_headers,
            data=json.dumps(
                {
                    "username": {"value": email, "kind": "email"},
                    "screen_hint": "login",
                }
            ),
            timeout=20,
        )
    except Exception as e:
        log_func(f"  [兜底] 登录入口提交失败: {e}")
        return None
    if r.status_code != 200:
        log_func(f"  [兜底] 登录入口返回异常: HTTP {r.status_code}")
        return None

    try:
        login_data = r.json()
    except Exception:
        login_data = {}
    page_type = str((login_data.get("page") or {}).get("type") or "").strip()
    log_func(f"  [兜底] 登录入口页面: {page_type or 'unknown'}")

    if page_type == "login_password":
        try:
            r = s.post(
                OPENAI_API_ENDPOINTS["password_verify"],
                headers={
                    "referer": "https://auth.openai.com/log-in/password",
                    "accept": "application/json",
                    "content-type": "application/json",
                },
                data=json.dumps({"password": password}),
                timeout=20,
            )
        except Exception as e:
            log_func(f"  [兜底] 提交登录密码异常: {e}")
            return None
        if r.status_code != 200:
            log_func(f"  [兜底] 提交登录密码失败: HTTP {r.status_code}")
            return None
        try:
            pwd_data = r.json()
        except Exception:
            pwd_data = {}
        page_type = str((pwd_data.get("page") or {}).get("type") or "").strip()
        log_func(f"  [兜底] 密码提交后页面: {page_type or 'unknown'}")

    if page_type != "email_otp_verification":
        log_func("  [兜底] 未进入邮箱 OTP 页面，放弃兜底")
        return None

    baseline_codes = _snapshot_generator_codes(mail_token, email, proxy)
    otp_code = wait_for_verification_email(
        mail_token,
        email,
        proxy,
        log_func,
        timeout=120,
        exclude_codes=baseline_codes,
    )
    if not otp_code:
        log_func("  [兜底] 未获取到 OTP")
        return None

    validate_headers = {
        "referer": "https://auth.openai.com/email-verification",
        "accept": "application/json",
        "content-type": "application/json",
    }
    otp_sen = _get_sentinel_token(s, did, log_func, flow="email_otp_verification")
    if otp_sen:
        validate_headers["openai-sentinel-token"] = _build_sentinel_header(
            did, otp_sen, flow="email_otp_verification"
        )

    try:
        r = s.post(
            OPENAI_API_ENDPOINTS["validate_otp"],
            headers=validate_headers,
            data=json.dumps({"code": otp_code}),
            timeout=20,
        )
    except Exception as e:
        log_func(f"  [兜底] OTP 校验异常: {e}")
        return None
    if r.status_code != 200:
        log_func(f"  [兜底] OTP 校验失败: HTTP {r.status_code}")
        return None

    workspace_id = _extract_workspace_id_from_auth_cookie(
        s.cookies.get("oai-client-auth-session")
    )
    if not workspace_id:
        log_func("  [兜底] 无法解析 workspace_id")
        return None
    log_func(f"  [兜底] Workspace ID: {workspace_id}")

    try:
        r = s.post(
            OPENAI_API_ENDPOINTS["select_workspace"],
            headers={
                "referer": "https://auth.openai.com/sign-in-with-chatgpt/codex/consent",
                "content-type": "application/json",
            },
            data=json.dumps({"workspace_id": workspace_id}),
            timeout=20,
        )
    except Exception as e:
        log_func(f"  [兜底] 选择 workspace 异常: {e}")
        return None
    if r.status_code != 200:
        log_func(f"  [兜底] 选择 workspace 失败: HTTP {r.status_code}")
        return None

    try:
        ws_data = r.json()
    except Exception:
        ws_data = {}
    continue_url = _resolve_continue_url(ws_data)
    if not continue_url:
        log_func("  [兜底] workspace/select 缺少 continue_url")
        return None

    callback_url = _follow_redirects_for_code(
        s,
        continue_url,
        log_func,
        referer="https://auth.openai.com/email-verification",
    )
    if not callback_url:
        log_func("  [兜底] 重定向链路未找到 callback")
        return None

    cb = _parse_callback_url(callback_url)
    if cb["error"]:
        log_func(f"  [兜底] OAuth error: {cb['error']}")
        return None
    if not cb["code"] or cb["state"] != oauth.state:
        log_func("  [兜底] callback 参数异常（code/state）")
        return None

    try:
        r = s.post(
            TOKEN_URL,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
            data=urllib.parse.urlencode(
                {
                    "grant_type": "authorization_code",
                    "client_id": CLIENT_ID,
                    "code": cb["code"],
                    "redirect_uri": oauth.redirect_uri,
                    "code_verifier": oauth.code_verifier,
                }
            ),
            timeout=30,
        )
    except Exception as e:
        log_func(f"  [兜底] Token 交换异常: {e}")
        return None
    if r.status_code != 200:
        log_func(f"  [兜底] Token 交换失败: HTTP {r.status_code}")
        return None

    token_data = r.json()
    return _build_result_from_token_data(token_data, password)


# ═══════════════════════════════════════════════════════════════════════════════
#  核心注册流程
# ═══════════════════════════════════════════════════════════════════════════════

def run(proxy: str | None = None, enable_log: bool = False) -> Dict[str, Any]:
    """
    完整注册一个账号，返回凭证 dict。
    使用 Generator.email 自动获取邮箱和验证码。
    失败时抛出异常。
    """
    def log(msg: str) -> None:
        if enable_log: print(msg)

    s = requests.Session(impersonate=IMPERSONATE_TARGET)
    if proxy: s.proxies = {"http": proxy, "https": proxy}

    try:
        # ── 1. 检查出口IP ────────────────────────────────────────────────
        log("→ 1. 检查代理出口 IP ...")
        r = s.get("https://cloudflare.com/cdn-cgi/trace", timeout=10)
        loc = (re.search(r"^loc=(.+)$", r.text, re.MULTILINE) or [None, None])[1]
        ip = (re.search(r"^ip=(.+)$", r.text, re.MULTILINE) or [None, None])[1]
        log(f"  出口 IP={ip}, 地区={loc}")
        if loc in ("CN", "HK"):
            raise RuntimeError(f"代理 IP 在国内/香港 ({loc} {ip})，请更换代理")

        # ── 2. 创建 Generator.email 临时邮箱 ───────────────────────────────
        log("→ 2. 通过 Generator.email 获取临时邮箱 ...")
        email, password, mail_token = create_generator_email(proxy)
        log(f"  分配邮箱: {email}")
        log(f"  自动密码: {password}")

        # ── 3. 发起 OAuth 授权 ───────────────────────────────────────────────
        log("→ 3. 发起 OAuth 授权 ...")
        oauth = generate_oauth_url()
        r = s.get(oauth.auth_url, timeout=20)
        log(_resp_summary(r, "authorize"))
        did = s.cookies.get("oai-did")
        if not did:
            raise RuntimeError("获取 Device ID 失败: 未返回 oai-did Cookie")
        log(f"  Device ID: {did}")

        # ── 4. Sentinel Token ────────────────────────────────────────────────
        log("→ 4. 获取 Sentinel Token ...")
        sen_token = _get_sentinel_token(s, did, log)
        sentinel_header = _build_sentinel_header(did, sen_token) if sen_token else None

        # ── 5. 提交邮箱注册 ────────────────────────────────────────
        log("→ 5. 提交邮箱注册 ...")
        signup_headers = {
            "referer": "https://auth.openai.com/create-account",
            "accept": "application/json",
            "content-type": "application/json",
        }
        if sentinel_header:
            signup_headers["openai-sentinel-token"] = sentinel_header

        r = s.post(
            OPENAI_API_ENDPOINTS["signup"],
            headers=signup_headers,
            data=f'{{"username":{{"value":"{email}","kind":"email"}},"screen_hint":"signup"}}',
            timeout=15,
        )
        _check(r, "提交邮箱注册", log)

        # 解析响应判断是否为已注册账号
        is_existing_account = False
        try:
            signup_data = r.json()
            page_type = signup_data.get("page", {}).get("type", "")
            log(f"  响应页面类型: {page_type}")
            if page_type == "email_otp_verification":
                is_existing_account = True
                log("  检测到已注册账号，将自动切换到登录流程")
        except Exception:
            pass

        # ── 6. 注册 (设置初始密码) ──────────────────────────────────────────
        if is_existing_account:
            log("→ 6. [已注册账号] 跳过密码设置")
        else:
            log("→ 6. 注册并设置密码 ...")
            r = s.post(
                OPENAI_API_ENDPOINTS["register"],
                headers={
                    "referer": "https://auth.openai.com/create-account/password",
                    "accept": "application/json",
                    "content-type": "application/json",
                },
                data=json.dumps({"username": email, "password": password}),
                timeout=15,
            )
            _check(r, "注册", log)

        baseline_codes = _snapshot_generator_codes(mail_token, email, proxy)

        # ── 7. 发送验证码（新注册才需要触发）──────────────────────────────────
        if is_existing_account:
            log("→ 7. [已注册账号] 跳过发送验证码，OTP 已自动发送")
        else:
            log("→ 7. 触发发送验证码 ...")
            r = s.get(
                OPENAI_API_ENDPOINTS["send_otp"],
                headers={
                    "referer": "https://auth.openai.com/create-account/password",
                    "accept": "application/json",
                },
                timeout=15,
            )
            log(f"  验证码发送状态: {r.status_code}")

        # ── 8. 获取验证码（通过 Generator.email 自动获取）──────────────────
        log("→ 8. 轮询 Generator.email 等待验证码 ...")
        otp_code = wait_for_verification_email(
            mail_token,
            email,
            proxy,
            log,
            timeout=120,
            exclude_codes=baseline_codes,
        )
        if not otp_code:
            raise RuntimeError("获取验证码超时")
        log(f"  提取到验证码: {otp_code}")

        # ── 9. 验证 OTP ─────────────────────────────────────────────────────
        log("→ 9. 提交验证码 ...")
        otp_validate_headers = {
            "referer": "https://auth.openai.com/email-verification",
            "accept": "application/json",
            "content-type": "application/json",
        }
        otp_sen = _get_sentinel_token(s, did, log, flow="email_otp_verification")
        if otp_sen:
            otp_validate_headers["openai-sentinel-token"] = _build_sentinel_header(
                did, otp_sen, flow="email_otp_verification"
            )
        r = s.post(
            OPENAI_API_ENDPOINTS["validate_otp"],
            headers=otp_validate_headers,
            data=f'{{"code":"{otp_code}"}}',
            timeout=15,
        )
        _check(r, "验证 OTP", log)
        try:
            otp_validate_data = r.json()
        except Exception:
            otp_validate_data = {}

        # ── 10. 创建账号 ─────────────────────────────────────────────────────
        create_account_data: Dict[str, Any] = {}
        if is_existing_account:
            log("→ 10. [已注册账号] 跳过创建用户账户")
        else:
            log("→ 10. 创建账号 ...")
            user_info = _generate_random_user_info()
            log(f"  生成用户信息: {user_info['name']}, 生日: {user_info['birthdate']}")

            create_headers = {
                "referer": "https://auth.openai.com/about-you",
                "accept": "application/json",
                "content-type": "application/json",
            }
            # 创建账户前刷新 Sentinel token
            new_sen_token = _get_sentinel_token(s, did, log)
            if new_sen_token:
                create_headers["openai-sentinel-token"] = _build_sentinel_header(did, new_sen_token)

            r = s.post(
                OPENAI_API_ENDPOINTS["create_account"],
                headers=create_headers,
                data=json.dumps(user_info),
                timeout=15,
            )
            log(f"  账户创建状态: {r.status_code}")
            _check(r, "创建账号", log)
            try:
                create_account_data = r.json()
            except Exception:
                create_account_data = {}

        # ── 11. 按 codex-manager 逻辑继续（优先当前 continue_url）────────────
        continue_url = _resolve_continue_url(
            create_account_data,
            otp_validate_data,
            default="https://auth.openai.com/about-you",
        )
        log("→ 11. 按 codex-manager 流程继续跳转 ...")
        if continue_url:
            try:
                fr = s.get(
                    continue_url,
                    headers={
                        "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                        "upgrade-insecure-requests": "1",
                        "referer": "https://auth.openai.com/email-verification",
                    },
                    allow_redirects=True,
                    timeout=30,
                )
                final_follow_url = str(fr.url)
                log(f"  continue_url 状态: {fr.status_code} -> {final_follow_url[:100]}...")
                if "code=" in final_follow_url and "state=" in final_follow_url:
                    continue_url = final_follow_url
                elif "add-phone" in final_follow_url:
                    debug_paths = _extract_flow_paths_from_html(fr.text or "")
                    if debug_paths:
                        log(f"  add-phone 页面候选路径: {' | '.join(debug_paths[:8])}")
                    html_candidate = _extract_continue_url_from_html(fr.text or "")
                    if html_candidate and html_candidate != continue_url:
                        continue_url = html_candidate
                        log(f"  add-phone 下一跳: {continue_url}")
                    if "add-phone" in continue_url:
                        skipped_url = _try_skip_add_phone(s, final_follow_url, log, did)
                        if skipped_url:
                            continue_url = skipped_url
                            log(f"  add-phone 已跳过，下一跳: {continue_url}")
            except Exception as follow_err:
                log(f"  访问 continue_url 异常: {follow_err}")

        # ── 13. 获取 workspace 并选择 ─────────────────────────────────────────
        log("→ 13. 获取并选择 workspace ...")
        workspace_id = _extract_workspace_id_from_auth_cookie(
            s.cookies.get("oai-client-auth-session")
        )

        consent_url = continue_url
        if workspace_id:
            log(f"  Workspace ID: {workspace_id}")
            r = s.post(
                OPENAI_API_ENDPOINTS["select_workspace"],
                headers={
                    "referer": "https://auth.openai.com/sign-in-with-chatgpt/codex/consent",
                    "content-type": "application/json",
                },
                data=json.dumps({"workspace_id": workspace_id}),
                allow_redirects=False,
                timeout=30,
            )
            log(f"  选择 workspace 状态: {r.status_code}")
            if r.status_code == 200:
                ws_data = r.json()
                ws_continue = _extract_continue_url(ws_data)

                # 检查是否需要选择 organization
                orgs = ((ws_data.get("data") or {}).get("orgs")) or []
                if orgs:
                    first_org = orgs[0] or {}
                    org_id = str(first_org.get("id") or "").strip()
                    if org_id:
                        org_body = {"org_id": org_id}
                        projects = first_org.get("projects") or []
                        if projects:
                            project_id = str(((projects[0] or {}).get("id")) or "").strip()
                            if project_id:
                                org_body["project_id"] = project_id
                        or_r = s.post(
                            "https://auth.openai.com/api/accounts/organization/select",
                            headers={
                                "accept": "application/json",
                                "content-type": "application/json",
                                "origin": "https://auth.openai.com",
                                "referer": ws_continue or "https://auth.openai.com/sign-in-with-chatgpt/codex/organization",
                                "oai-device-id": did,
                            },
                            data=json.dumps(org_body),
                            allow_redirects=False,
                            timeout=30,
                        )
                        log(f"  选择 organization 状态: {or_r.status_code}")
                        if or_r.status_code == 200:
                            org_data = or_r.json()
                            org_continue = _extract_continue_url(org_data)
                            consent_url = org_continue or ws_continue or consent_url
                        else:
                            consent_url = ws_continue or consent_url
                    else:
                        consent_url = ws_continue or consent_url
                else:
                    consent_url = ws_continue or consent_url
        else:
            log("  未能获取 workspace_id，使用当前 continue_url")

        # ── 14. 跟随重定向获取 auth code ─────────────────────────────────────
        log("→ 14. 跟随重定向换取 auth code ...")
        if "code=" in str(consent_url) and "state=" in str(consent_url):
            callback_url = consent_url
        else:
            callback_url = _follow_redirects_for_code(
                s,
                consent_url,
                log,
                referer="https://auth.openai.com/email-verification",
            )
        if not callback_url:
            log("  主链路未获取 callback，尝试 OAuth 登录兜底 ...")
            fallback_result = _oauth_login_flow_fallback(email, password, mail_token, proxy, log)
            if fallback_result:
                if not fallback_result.get("email"):
                    fallback_result["email"] = email
                log(f"✓ 注册成功(兜底): {fallback_result.get('email')} / {password}")
                return fallback_result
            raise RuntimeError("未能在重定向链中找到 callback URL（codex-manager 主链路）")

        # ── 15. Token 交换 ────────────────────────────────────────────────────
        log("→ 15. 交换 Token ...")
        cb = _parse_callback_url(callback_url)
        if cb["error"]: raise RuntimeError(f"OAuth error: {cb['error']}: {cb['error_description']}".strip())
        if not cb["code"]: raise ValueError("callback url missing ?code=")
        if cb["state"] != oauth.state: raise ValueError("state mismatch")

        try:
            r = s.post(
                TOKEN_URL,
                headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
                data=urllib.parse.urlencode({
                    "grant_type": "authorization_code", "client_id": CLIENT_ID, "code": cb["code"],
                    "redirect_uri": oauth.redirect_uri, "code_verifier": oauth.code_verifier,
                }),
                timeout=30,
            )
            _check(r, "Token 交换", log)
            result = _build_result_from_token_data(r.json(), password)
        except Exception as token_err:
            log(f"  主链路 Token 交换失败: {token_err}")
            log("  尝试 OAuth 登录兜底 ...")
            fallback_result = _oauth_login_flow_fallback(email, password, mail_token, proxy, log)
            if fallback_result:
                if not fallback_result.get("email"):
                    fallback_result["email"] = email
                log(f"✓ 注册成功(兜底): {fallback_result.get('email')} / {password}")
                return fallback_result
            raise
        log(f"✓ 注册成功: {result.get('email')} / {result.get('password')}")
        return result

    except Exception:
        raise


def detect_network(proxy: str | None = None) -> tuple[str, str]:
    try:
        kw: dict = {"impersonate": "chrome131", "timeout": 10}
        if proxy: kw["proxies"] = {"http": proxy, "https": proxy}
        text = requests.get("https://cloudflare.com/cdn-cgi/trace", **kw).text
        loc = (re.search(r"^loc=(.+)$", text, re.M) or [None, ""])[1].strip()
        ip = (re.search(r"^ip=(.+)$", text, re.M) or [None, ""])[1].strip()
        return loc, ip
    except Exception:
        return "", ""
