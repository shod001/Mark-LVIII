"""Connect JARVIS to Gmail. Run from a terminal: `jarvis-mail-setup`.

The App Password is typed here, hidden, and saved through config_manager.
It never passes through the assistant or any model.
"""
import getpass
import imaplib
import ssl
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from memory.config_manager import get_gmail_account, save_gmail_account  # noqa: E402


def main() -> int:
    current, _ = get_gmail_account()
    print("Connect JARVIS to Gmail")
    print("You need a Google App Password: https://myaccount.google.com/apppasswords")
    print("(It requires 2-Step Verification. It is NOT your normal Gmail password.)\n")
    addr = input(f"Gmail address{f' [{current}]' if current else ''}: ").strip() or current
    if "@" not in addr:
        print("That is not an email address.")
        return 1
    pw = getpass.getpass("App Password (16 letters, hidden): ").replace(" ", "").strip()
    if len(pw) < 16:
        print("An App Password has 16 letters. Nothing was saved.")
        return 1
    print("Checking with Gmail…")
    try:
        m = imaplib.IMAP4_SSL("imap.gmail.com", timeout=20, ssl_context=ssl.create_default_context())
        m.login(addr, pw)
        m.logout()
    except Exception as e:
        print(f"Gmail did not accept it: {e}\nNothing was saved.")
        return 1
    save_gmail_account(addr, pw)
    print(f"Done — JARVIS can now use {addr}. Restart JARVIS if it is running.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
