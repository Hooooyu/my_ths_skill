#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通过浏览器完成同花顺登录并导出 Cookie（供 specific / interval 使用）。

用法：
    python scripts/ths_login.py
    python scripts/ths_login.py --timeout 300

脚本会打开一个真实浏览器窗口：
1. 你在窗口里用密码 / 短信 / 二维码完成同花顺登录；
2. 脚本检测到登录 Cookie 后，自动保存到 ~/.ths-fuyao/cookie.txt；
3. 同时生成 env.ps1 / env.sh，设置 THS_COOKIE_FILE。

依赖：pip install playwright（浏览器使用本机 Chrome 或 Playwright Chromium）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

VERSION = "0.0.7"
DEFAULT_URL = "https://upass.10jqka.com.cn/login?redir=https%3A%2F%2Fwww.10jqka.com.cn%2F"
HOME_URL = "https://www.10jqka.com.cn/"


def data_paths(cookie_file: str | None = None) -> tuple[Path, Path]:
    home = Path(os.environ.get("THS_FUYAO_HOME") or (Path.home() / ".ths-fuyao"))
    cookie_path = Path(cookie_file).expanduser() if cookie_file else (home / "cookie.txt")
    return cookie_path, home


def ths_cookies(cookies: list[dict]) -> list[dict]:
    out = []
    for c in cookies:
        domain = str(c.get("domain") or "").lstrip(".")
        if domain == "10jqka.com.cn" or domain.endswith(".10jqka.com.cn"):
            out.append(c)
    return out


def build_cookie_string(cookies: list[dict]) -> str:
    # 按域名/名称去重，保持稳定顺序
    seen: dict[str, str] = {}
    for c in sorted(cookies, key=lambda x: (str(x.get("domain", "")), str(x.get("name", "")))):
        name, value = str(c.get("name") or ""), str(c.get("value") or "")
        if name and name not in seen:
            seen[name] = value
    return "; ".join(f"{k}={v}" for k, v in seen.items()) + (";" if seen else "")


def is_logged_in(cookies: list[dict], page_url: str = "") -> bool:
    names = {str(c.get("name")) for c in ths_cookies(cookies)}
    if "sess_tk" in names:
        return True
    if "userid" in names and "sessionid" in names:
        if "/login" not in page_url:
            return True
    return False


def write_env_files(cookie_path: Path, home: Path) -> None:
    home.mkdir(parents=True, exist_ok=True)
    ps = home / "env.ps1"
    sh = home / "env.sh"
    ps.write_text(f'$env:THS_COOKIE_FILE = "{cookie_path}"\n', encoding="utf-8")
    sh.write_text(f'export THS_COOKIE_FILE="{cookie_path}"\n', encoding="utf-8")
    try:
        os.chmod(sh, 0o600)
    except Exception:
        pass


def launch_context(p, args):
    kwargs = dict(
        user_data_dir=str(Path(args.profile_dir).expanduser()),
        headless=args.headless,
        locale="zh-CN",
        viewport={"width": 1280, "height": 860},
    )
    if args.channel:
        kwargs["channel"] = args.channel
    if args.proxy:
        kwargs["proxy"] = {"server": args.proxy}
    try:
        return p.chromium.launch_persistent_context(**kwargs)
    except Exception as exc:  # noqa: BLE001
        if args.channel:
            print(f"使用 channel={args.channel} 启动失败（{exc}），回退到 Playwright Chromium...", file=sys.stderr)
            kwargs.pop("channel", None)
            return p.chromium.launch_persistent_context(**kwargs)
        raise


def verify_cookie(cookie_str: str) -> tuple[bool, str]:
    try:
        import ths_fuyao as tf
        res = tf.specific_query(["F10-ind_decription"], codes=["600519"], cookie=cookie_str)
        return True, f"已验证：specific_data 返回 {len(res.get('data') or [])} 条"
    except Exception as exc:  # noqa: BLE001
        return False, f"Cookie 已保存，但验证未通过：{str(exc)[:200]}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ths_login.py", description="同花顺浏览器登录并导出 Cookie")
    parser.add_argument("--url", default=DEFAULT_URL, help="登录页 URL")
    parser.add_argument("--timeout", type=int, default=300, help="等待登录的秒数，默认 300")
    parser.add_argument("--cookie-file", help="Cookie 保存路径（默认 ~/.ths-fuyao/cookie.txt）")
    parser.add_argument("--profile-dir", default=str(Path.home() / ".ths-fuyao" / "browser-profile"), help="浏览器持久化 profile 目录")
    parser.add_argument("--channel", default="chrome", help="chrome/msedge；传空字符串使用 Playwright Chromium")
    parser.add_argument("--headless", action="store_true", help="无头模式（首次登录通常需要可见窗口）")
    parser.add_argument("--proxy", help="可选代理，如 http://127.0.0.1:7897")
    parser.add_argument("--no-verify", action="store_true", help="保存后不调用接口验证")
    args = parser.parse_args(argv)

    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # noqa: BLE001
        print("缺少 playwright，请先执行：pip install playwright && python -m playwright install chromium", file=sys.stderr)
        print(f"原始错误：{exc}", file=sys.stderr)
        return 2

    cookie_path, home = data_paths(args.cookie_file)
    profile_dir = Path(args.profile_dir).expanduser()
    profile_dir.mkdir(parents=True, exist_ok=True)
    print("正在打开浏览器窗口，请在同花顺登录页完成登录（密码 / 短信 / 二维码均可）...", file=sys.stderr)
    print(f"登录页：{args.url}", file=sys.stderr)

    with sync_playwright() as p:
        ctx = launch_context(p, args)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            try:
                page.goto(args.url, wait_until="domcontentloaded", timeout=45000)
            except Exception as exc:  # noqa: BLE001
                print(f"打开登录页失败：{exc}", file=sys.stderr)
            page.wait_for_timeout(2000)
            body = ""
            try:
                body = page.inner_text("body")
            except Exception:
                pass
            if "Nginx forbidden" in body or "403 Forbidden" in body:
                print("登录页返回 Nginx forbidden，尝试从同花顺首页点击“登录”进入...", file=sys.stderr)
                try:
                    page.goto(HOME_URL, wait_until="domcontentloaded", timeout=45000)
                    page.wait_for_timeout(2500)
                    page.get_by_text("登录", exact=True).first.click(timeout=5000)
                    page.wait_for_timeout(3000)
                except Exception as exc:  # noqa: BLE001
                    print(f"从首页进入登录页失败：{exc}", file=sys.stderr)
                try:
                    body = page.inner_text("body")
                except Exception:
                    body = ""
                if "Nginx forbidden" in body or "403 Forbidden" in body:
                    print("提示：登录页被站点拒绝（可能受网络/代理影响）。可尝试 --proxy 指定代理，或在本机正常浏览器登录后手动复制 Cookie。", file=sys.stderr)

            deadline = time.time() + max(10, args.timeout)
            last_report = 0.0
            logged = False
            cookies: list[dict] = []
            while time.time() < deadline:
                cookies = ctx.cookies()
                if is_logged_in(cookies, page.url if not page.is_closed() else ""):
                    logged = True
                    break
                if time.time() - last_report >= 15:
                    print("等待登录完成...（在浏览器里登录后会自动继续）", file=sys.stderr)
                    last_report = time.time()
                page.wait_for_timeout(1500)
            if not logged:
                # 最后再取一次
                cookies = ctx.cookies()
                logged = is_logged_in(cookies, page.url if not page.is_closed() else "")
            if not logged:
                print(f"等待登录超时（{args.timeout}s），未检测到登录 Cookie。", file=sys.stderr)
                return 1
            ths = ths_cookies(cookies)
            cookie_str = build_cookie_string(ths)
            if not cookie_str:
                print("检测到登录但未找到 10jqka.com.cn Cookie。", file=sys.stderr)
                return 1
            cookie_path.parent.mkdir(parents=True, exist_ok=True)
            cookie_path.write_text(cookie_str, encoding="utf-8")
            try:
                os.chmod(cookie_path, 0o600)
            except Exception:
                pass
            write_env_files(cookie_path, home)
            names = sorted({str(c.get("name")) for c in ths})
            print(json.dumps({
                "saved": str(cookie_path),
                "cookie_count": len(names),
                "cookie_names": names,
                "env_ps1": str(home / "env.ps1"),
                "env_sh": str(home / "env.sh"),
                "next": f'. "{home / "env.ps1"}"  # PowerShell；或 export THS_COOKIE_FILE="{cookie_path}"',
            }, ensure_ascii=False, indent=2))
            if not args.no_verify:
                ok, msg = verify_cookie(cookie_str)
                print(msg, file=sys.stderr if not ok else sys.stdout)
            return 0
        finally:
            try:
                ctx.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
