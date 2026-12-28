# -*- coding: utf-8 -*-
"""双环境配置：Render 使用环境变量；macOS 本地继续使用 Keychain。"""
import os
import subprocess

# 保留现有默认值，亦允许在云端通过环境变量覆盖。
APP_ID = os.getenv("FEISHU_APP_ID", "cli_abbad55e0a78dbc9").strip()
SPACE_ID = os.getenv("FEISHU_SPACE_ID", "7723787979054910438").strip()
KEYCHAIN_SERVICE = "chuhe-feishu-app-secret"


def get_keychain_secret(service: str = KEYCHAIN_SERVICE) -> str:
    """从 macOS Keychain 读取 App Secret，仅供本地模式使用。"""
    if os.name != "posix" or not os.path.exists("/usr/bin/security"):
        raise RuntimeError("当前环境无法使用 macOS Keychain；请设置 FEISHU_APP_SECRET 环境变量。")
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-a", os.getenv("USER", ""), "-s", service, "-w"],
            capture_output=True, text=True, check=True, timeout=15,
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip()
        raise RuntimeError("无法从 macOS Keychain 读取凭据。" + (f"系统信息：{detail}" if detail else "")) from exc
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("读取 macOS Keychain 失败。") from exc
    secret = result.stdout.strip()
    if not secret:
        raise RuntimeError("Keychain 中的 App Secret 为空。")
    return secret


def get_app_secret() -> str:
    """优先读取环境变量；未设置时回退到本地 Keychain。"""
    secret = os.getenv("FEISHU_APP_SECRET", "").strip()
    if secret:
        return secret
    return get_keychain_secret(KEYCHAIN_SERVICE)
