"""微信推送通道 — Server酱 + PushPlus 双通道互备。"""

import requests


SERVERCHAN_URL = "https://sctapi.ftqq.com/{send_key}.send"
PUSHPLUS_URL = "https://www.pushplus.plus/send"


def send_via_serverchan(send_key: str, title: str, content: str) -> bool:
    """通过 Server酱 发送微信推送。"""
    if not send_key:
        return False
    try:
        resp = requests.post(
            SERVERCHAN_URL.format(send_key=send_key),
            data={"title": title, "desp": content},
            timeout=15,
        )
        result = resp.json()
        if result.get("code") == 0:
            return True
        print(f"[Server酱] 发送失败: {result}")
        return False
    except Exception as e:
        print(f"[Server酱] 异常: {e}")
        return False


def send_via_pushplus(token: str, title: str, content: str, template: str = "markdown") -> bool:
    """通过 PushPlus 发送微信推送。"""
    if not token:
        return False
    try:
        resp = requests.post(
            PUSHPLUS_URL,
            json={
                "token": token,
                "title": title,
                "content": content,
                "template": template,
            },
            timeout=15,
        )
        result = resp.json()
        if result.get("code") == 200:
            return True
        print(f"[PushPlus] 发送失败: {result}")
        return False
    except Exception as e:
        print(f"[PushPlus] 异常: {e}")
        return False


def send_notification(
    title: str,
    content: str,
    serverchan_key: str = "",
    pushplus_token: str = "",
    fallback: bool = True,
) -> bool:
    """发送微信通知。主通道失败自动切换备用。"""
    if serverchan_key:
        if send_via_serverchan(serverchan_key, title, content):
            try:
                print(f"[push] ServerChan OK: {title}")
            except Exception:
                pass
            return True

    if fallback and pushplus_token:
        if send_via_pushplus(pushplus_token, title, content):
            try:
                print(f"[push] PushPlus OK: {title}")
            except Exception:
                pass
            return True

    print("[推送] 所有通道均失败")
    return False
