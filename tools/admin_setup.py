"""Set up the admin sign-in (run on your own computer, never on the server).

    venv\\Scripts\\python tools\\admin_setup.py

Asks for a password (twice, not shown), then prints the three values to put
in the server's environment (Render: Environment tab):

    ADMIN_USERNAME, ADMIN_PASSWORD_HASH (argon2id), ADMIN_TOTP_SECRET

and shows the TOTP secret as a QR code in the terminal: scan it with Google
Authenticator, Microsoft Authenticator or Aegis. Nothing is stored or sent
anywhere. Steps: docs/ADMIN.md.
"""
from __future__ import annotations

import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import totp  # noqa: E402
from services.admin_auth import hash_password  # noqa: E402

MIN_LENGTH = 12


def ask_password() -> str:
    while True:
        a = getpass.getpass(f"Admin password (at least {MIN_LENGTH} characters, not shown): ")
        if len(a) < MIN_LENGTH:
            print("Too short.")
            continue
        if getpass.getpass("Same password again: ") != a:
            print("They differ, try again.")
            continue
        return a


def show_qr(uri: str) -> None:
    try:
        import qrcode
    except ImportError:
        print("(Install the qrcode package to see a QR code here: pip install qrcode)")
        return
    qr = qrcode.QRCode(border=2)
    qr.add_data(uri)
    qr.make(fit=True)
    qr.print_ascii(invert=True)


def main() -> None:
    username = input("Admin username: ").strip()
    if not username:
        sys.exit("A username is needed.")
    pw_hash = hash_password(ask_password())
    secret = totp.new_secret()
    uri = totp.provisioning_uri(secret, username)

    print("\nScan this with your authenticator app (Google Authenticator, Microsoft Authenticator, Aegis):\n")
    show_qr(uri)
    print("Or enter this key by hand (time-based, 6 digits, 30 s):", secret)
    now_code = totp.code(secret, totp.step_at())
    print("\nThe app should now show", now_code, "(or the next code a few seconds later).")
    print("\nPut these three values in the server's environment (keep them secret):\n")
    print("ADMIN_USERNAME=" + username)
    print("ADMIN_PASSWORD_HASH=" + pw_hash)
    print("ADMIN_TOTP_SECRET=" + secret)
    print("\nThen sign in at https://<your site>/admin/login")


if __name__ == "__main__":
    main()
