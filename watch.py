#!/usr/bin/env python3
"""ITS健保レストラン予約カレンダーの空き監視。

☓ だった枠が △ / ○ に変わったらメールで通知する。予約操作は行わない。
標準ライブラリのみで動く。
"""
import argparse
import base64
import datetime as dt
import json
import os
import re
import smtplib
import ssl
import sys
import time
import urllib.parse
import urllib.request
from email.header import Header
from email.mime.text import MIMEText
from pathlib import Path

BASE = "https://as.its-kenpo.or.jp"
ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "state.json"
JST = dt.timezone(dt.timedelta(hours=9))
OPEN_MARKS = ("△", "○", "〇", "◯", "◎")
WEEKDAYS = "月火水木金土日"
CELL_RE = re.compile(
    r'data-join-time="(\d{4}-\d{2}-\d{2})"\s+data-use-time="(\d{1,2}:\d{2})"[^>]*>\s*([^<\s]*)\s*<'
)


def site_param(query: str) -> str:
    """サイトの s パラメータ（Base64 → 逆順 → もう一度 Base64）を作る。"""
    reversed_b64 = base64.b64encode(query.encode()).decode()[::-1]
    return base64.b64encode(reversed_b64.encode()).decode()


def calendar_url(sid: int) -> str:
    s = site_param(f"empty=true&google_capture=true&id={sid}")
    return f"{BASE}/apply/calendar?s={urllib.parse.quote(s)}&join_date"


def booking_url(sid: int, date: str, use_time: str) -> str:
    s = site_param(f"empty=true&id={sid}")
    return (
        f"{BASE}/apply/restaurant_empty_new?s={urllib.parse.quote(s)}"
        f"&join_time={date}&use_time={use_time}"
    )


def ssl_context() -> ssl.SSLContext:
    return ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE") or None)


def fetch_week(sid: int, week_start: dt.date) -> dict:
    """1週間分の枠を {(date, time): mark} で返す。"""
    url = f"{BASE}/apply/calendar2?s_c=11&join_date={week_start}&apply_service_id={sid}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (kenpo-watch; personal availability notifier)",
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "text/javascript, */*; q=0.01",
        },
    )
    with urllib.request.urlopen(req, timeout=30, context=ssl_context()) as res:
        text = res.read().decode("utf-8", errors="replace")
    cells = CELL_RE.findall(text.replace("\\", ""))
    if not cells:
        raise ValueError(f"枠を1件も読み取れませんでした（ページ構造が変わった可能性）: {url}")
    return {(d, t): mark for d, t, mark in cells}


def scan(config: dict, today: dt.date):
    """全対象を取得する。戻り値: (open_slots, ok_service_ids, errors)"""
    first_sunday = today - dt.timedelta(days=(today.weekday() + 1) % 7)
    open_slots, ok_ids, errors = {}, set(), []
    for svc in config["services"]:
        if not svc.get("enabled", True):
            continue
        sid = svc["id"]
        try:
            found = {}
            for w in range(config["weeks_ahead"]):
                week = fetch_week(sid, first_sunday + dt.timedelta(weeks=w))
                for (d, t), mark in week.items():
                    if mark in OPEN_MARKS and d >= today.isoformat():
                        found[f"{sid}|{d}|{t}"] = mark
                time.sleep(config.get("request_interval_sec", 1))
            open_slots.update(found)
            ok_ids.add(sid)
        except Exception as e:  # 1施設の失敗で他を止めない
            errors.append(f"{svc['name']} (id={sid}): {type(e).__name__}: {e}")
    return open_slots, ok_ids, errors


def diff_new(prev_open: dict, now_open: dict) -> list:
    """前回は空いていなかったのに今回空いている枠のキー一覧。"""
    return sorted(k for k in now_open if k not in prev_open)


def fmt_date(d: str) -> str:
    date = dt.date.fromisoformat(d)
    return f"{date.month}/{date.day}({WEEKDAYS[date.weekday()]})"


def build_mail(new_keys: list, now_open: dict, names: dict, tels: dict = None):
    tels = tels or {}
    lines, by_sid = [], {}
    for k in new_keys:
        sid, d, t = k.split("|")
        by_sid.setdefault(int(sid), []).append((d, t, now_open[k]))
    for sid, slots in by_sid.items():
        lines.append(f"■ {names[sid]}")
        if tels.get(sid):
            lines.append(f"  電話: {tels[sid]}")
        for d, t, mark in slots:
            lines.append(f"  {fmt_date(d)} {t} {mark}  {booking_url(sid, d, t)}")
        lines.append(f"  カレンダー: {calendar_url(sid)}")
        lines.append("")
    sid0, d0, t0 = new_keys[0].split("|")
    subject = f"【空きあり】{names[int(sid0)]} {fmt_date(d0)} {t0} {now_open[new_keys[0]]}"
    if len(new_keys) > 1:
        subject += f" ほか{len(new_keys) - 1}枠"
    return subject, "\n".join(lines).rstrip() + "\n"


def send_mail(subject: str, body: str, to_addrs: list):
    user = "".join(os.environ.get("GMAIL_USER", "").split())
    # アプリパスワードは表示上の区切り空白（全角・ノーブレークスペース含む）を全部除く
    password = "".join(os.environ.get("GMAIL_APP_PASSWORD", "").split())
    if not user or not password or not to_addrs:
        raise RuntimeError("GMAIL_USER / GMAIL_APP_PASSWORD / NOTIFY_TO が設定されていません")
    # 値そのものは出さずに、設定ミスを切り分けられる情報だけ出す
    print(
        f"mail: user_has_at={'@' in user} user_ascii={user.isascii()} "
        f"password_len={len(password)} password_ascii_alnum={password.isascii() and password.isalnum()} "
        f"recipients={len(to_addrs)}"
    )
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = user
    msg["To"] = ", ".join(to_addrs)
    last_error = None
    for attempt in range(3):
        try:
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30, context=ssl.create_default_context()) as smtp:
                smtp.login(user, password)
                smtp.sendmail(user, to_addrs, msg.as_string())
            return
        except smtplib.SMTPAuthenticationError as e:
            raise RuntimeError(
                f"Gmail がログインを拒否しました（{e.smtp_code}）。GMAIL_USER と GMAIL_APP_PASSWORD を確認してください"
            ) from None
        except (smtplib.SMTPServerDisconnected, OSError) as e:
            last_error = e
            print(f"mail: 接続エラー（{attempt + 1}/3）: {type(e).__name__}: {e}")
            time.sleep(5)
    raise RuntimeError(f"Gmail に接続できませんでした: {last_error}")


def notify_to() -> list:
    return [a.strip() for a in os.environ.get("NOTIFY_TO", "").split(",") if a.strip()]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="メールを送らず state も書かない")
    ap.add_argument("--test-mail", action="store_true", help="テストメールを1通送って終了")
    args = ap.parse_args()

    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    names = {s["id"]: s["name"] for s in config["services"]}

    if args.test_mail:
        sid = next(s["id"] for s in config["services"] if s.get("enabled", True))
        send_mail(
            "【テスト】kenpo-watch 通知テスト",
            "kenpo-watch からのテスト通知です。空きが出るとこの宛先に届きます。\n\n"
            f"カレンダー: {calendar_url(sid)}\n",
            notify_to(),
        )
        print("テストメールを送信しました")
        return 0

    now = dt.datetime.now(JST)
    today = now.date()
    state = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {}
    prev_open = state.get("open", {})

    now_open, ok_ids, errors = scan(config, today)

    # 取得に失敗した施設は前回の状態を引き継ぐ（誤通知・通知漏れを防ぐ）
    for k, v in prev_open.items():
        if int(k.split("|")[0]) not in ok_ids and k.split("|")[1] >= today.isoformat():
            now_open.setdefault(k, v)

    new_keys = [k for k in diff_new(prev_open, now_open) if int(k.split("|")[0]) in ok_ids]
    print(f"{now:%Y-%m-%d %H:%M} JST 取得成功 {len(ok_ids)}施設 / 空き {len(now_open)}枠 / 新規 {len(new_keys)}枠")
    for k in new_keys:
        print("  NEW", k, now_open[k])
    for e in errors:
        print("  ERROR", e, file=sys.stderr)

    if new_keys:
        tels = {x["id"]: x.get("tel") for x in config["services"]}
        subject, body = build_mail(new_keys, now_open, names, tels)
        if args.dry_run:
            print("--- mail (dry-run) ---\n" + subject + "\n" + body)
        else:
            send_mail(subject, body, notify_to())  # 失敗時は例外で終了し state を更新しない＝次回再送

    last_error_date = state.get("last_error_date")
    if errors and last_error_date != today.isoformat():
        if args.dry_run:
            print("--- error mail (dry-run) ---\n" + "\n".join(errors))
        else:
            try:
                send_mail(
                    "【要確認】kenpo-watch 取得エラー",
                    "カレンダーの取得・解析に失敗しました（同じ日の再通知はしません）。\n\n" + "\n".join(errors) + "\n",
                    [os.environ.get("GMAIL_USER", "").strip()],
                )
            except Exception as e:
                print("  ERROR エラーメール送信失敗:", e, file=sys.stderr)
        last_error_date = today.isoformat()

    if not args.dry_run:
        new_state = {
            "open": dict(sorted(now_open.items())),
            "last_ok_date": today.isoformat() if ok_ids else state.get("last_ok_date"),
            "last_error_date": last_error_date,
        }
        STATE_PATH.write_text(json.dumps(new_state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    return 1 if errors and not ok_ids else 0


if __name__ == "__main__":
    sys.exit(main())
