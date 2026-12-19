"""Launch Ife locally, or validate mail delivery before saving private settings."""

import hmac
import json
import os
import secrets
import smtplib
import ssl
import subprocess
import sys
import tempfile
from email.message import EmailMessage
from pathlib import Path

DIRECTORY = Path.home() / ".config" / "ife-v2"
MAIL = DIRECTORY / "mail.json"


def dialog(kind: str, text: str, *args: str) -> str:
    result = subprocess.run(
        [
            "zenity",
            "--" + kind,
            "--title=Ife · Gmail",
            *([] if kind == "entry" else ["--no-markup"]),
            "--text=" + text,
            *args,
        ],
        text=True,
        stdout=subprocess.PIPE,
        check=False,
    )
    if result.returncode:
        raise SystemExit(1)
    return result.stdout.rstrip("\n")


def configure() -> None:
    sender = dialog("entry", "Enter the Gmail address that will send Ife emails.").strip()
    if sender.count("@") != 1 or any(c in sender for c in " ,<>\r\n"):
        raise SystemExit("Enter one email address.")
    user = sender
    host, port = "smtp.gmail.com", 465
    password = dialog(
        "entry",
        "Enter the 16-character Google app password for Ife.\n"
        "Create one at myaccount.google.com/apppasswords.\n"
        "Keep your usual Gmail password private.",
        "--hide-text",
    ).replace(" ", "")
    if len(password) != 16 or not password.isascii():
        raise SystemExit("A 16-character Google app password is required.")
    dialog(
        "question",
        f"Send one verification code to {sender}?\n"
        "After verification Ife will save the app password in a private local file "
        "and allow new businesses to register on this computer.",
        "--ok-label=Send code",
    )
    code = f"{secrets.randbelow(1000000):06d}"
    message = EmailMessage()
    message["From"] = message["To"] = sender
    message["Subject"] = "Ife delivery check"
    message.set_content(f"Enter {code} only in your local Ife setup window.")
    context = ssl.create_default_context()
    try:
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=20, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=20)
        with server:
            if port != 465:
                server.starttls(context=context)
            server.login(user, password)
            server.send_message(message)
    except (OSError, smtplib.SMTPException) as error:
        raise SystemExit(f"Delivery failed ({type(error).__name__}). Settings unchanged.") from None
    if not hmac.compare_digest(
        dialog("entry", "Enter the six-digit code from the Ife email.", "--hide-text")
        .strip()
        .encode(),
        code.encode(),
    ):
        raise SystemExit("Incorrect code. Settings unchanged.")
    signup = True
    DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=DIRECTORY, delete=False) as file:
        json.dump(
            dict(sender=sender, host=host, port=port, user=user, password=password, signup=signup),
            file,
        )
    os.replace(file.name, MAIL)
    dialog(
        "info",
        "Email verified. Save all open drafts before restarting Ife. Sign in again.",
    )


def launch() -> None:
    env = os.environ
    env.update(
        DJANGO_DEBUG="true",
        PUBLIC_SITE_ORIGIN="http://127.0.0.1:8292",
        DJANGO_EMAIL_BACKEND="django.core.mail.backends.dummy.EmailBackend",
        SELF_SERVICE_SIGNUP_ENABLED="false",
    )
    if MAIL.exists():
        if MAIL.is_symlink() or MAIL.stat().st_uid != os.getuid() or MAIL.stat().st_mode & 0o077:
            raise SystemExit("Mail configuration must be private and owned by this user.")
        data = json.loads(MAIL.read_text())
        key = DIRECTORY / "django.key"
        if not key.exists():
            with os.fdopen(os.open(key, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
                file.write(secrets.token_urlsafe(64))
        if key.is_symlink() or key.stat().st_mode & 0o077 or key.stat().st_uid != os.getuid():
            raise SystemExit("Check the private application key permissions.")
        env.update(
            DJANGO_SECRET_KEY=key.read_text(),
            DJANGO_EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
            DJANGO_EMAIL_HOST=data["host"],
            DJANGO_EMAIL_PORT=str(data["port"]),
            DJANGO_EMAIL_HOST_USER=data["user"],
            DJANGO_EMAIL_HOST_PASSWORD=data["password"],
            DJANGO_DEFAULT_FROM_EMAIL=data["sender"],
            DJANGO_EMAIL_USE_SSL=str(data["port"] == 465),
            DJANGO_EMAIL_USE_TLS=str(data["port"] != 465),
            SELF_SERVICE_SIGNUP_ENABLED=str(data["signup"]),
        )
    os.execv(
        ".venv/bin/python",
        [".venv/bin/python", "manage.py", "runserver", "127.0.0.1:8292", "--noreload"],
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["setup"]:
        try:
            configure()
        except SystemExit as exc:
            if isinstance(exc.code, str):
                dialog("error", exc.code)
            raise
    else:
        launch()
