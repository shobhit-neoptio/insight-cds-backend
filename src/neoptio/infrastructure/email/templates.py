"""
Simple HTML email body builders for each email type.

Uses f-string templates — intentionally lightweight. Swap to Jinja2 when
the email content grows beyond what inline strings can comfortably handle.
"""

from __future__ import annotations

_WRAPPER = """
<!DOCTYPE html>
<html>
<head><meta charset="utf-8"></head>
<body style="margin:0;padding:0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:#f4f4f5;">
  <table width="100%" cellpadding="0" cellspacing="0" style="padding:40px 0;">
    <tr><td align="center">
      <table width="560" cellpadding="0" cellspacing="0" style="background:#fff;border-radius:8px;border:1px solid #e4e4e7;padding:40px;">
        <tr><td>
          <h2 style="margin:0 0 8px;color:#18181b;font-size:22px;">{title}</h2>
          <p style="color:#52525b;font-size:15px;line-height:1.6;margin:0 0 24px;">{body}</p>
          {button_html}
          <p style="color:#a1a1aa;font-size:12px;margin:24px 0 0;">
            If you did not request this, you can safely ignore this email.
          </p>
        </td></tr>
      </table>
      <p style="color:#a1a1aa;font-size:11px;margin-top:16px;">&copy; Neoptio</p>
    </td></tr>
  </table>
</body>
</html>
""".strip()


def _button(label: str, url: str) -> str:
    return (
        f'<a href="{url}" style="display:inline-block;background:#2563eb;color:#fff;'
        f'font-size:14px;font-weight:600;padding:10px 24px;border-radius:6px;'
        f'text-decoration:none;">{label}</a>'
    )


def _render(title: str, body: str, button_label: str | None = None, url: str | None = None) -> str:
    btn = _button(button_label, url) if button_label and url else ""
    return _WRAPPER.format(title=title, body=body, button_html=btn)


def email_verification(token: str, base_url: str = "http://localhost:3000") -> tuple[str, str, str]:
    """Returns (subject, body_html, action_url)."""
    url = f"{base_url}/verify-email?token={token}"
    subject = "Verify your email"
    html = _render(
        title="Welcome to Neoptio",
        body="Click the button below to verify your email address and activate your account.",
        button_label="Verify Email",
        url=url,
    )
    return subject, html, url


def password_reset(token: str, base_url: str = "http://localhost:3000") -> tuple[str, str, str]:
    url = f"{base_url}/reset-password?token={token}"
    subject = "Reset your password"
    html = _render(
        title="Reset your password",
        body="We received a request to reset your password. This link expires in 1 hour.",
        button_label="Reset Password",
        url=url,
    )
    return subject, html, url


def org_invitation(
    token: str,
    org_name: str,
    *,
    resent: bool = False,
    base_url: str = "http://localhost:3000",
) -> tuple[str, str, str]:
    url = f"{base_url}/accept-invitation?token={token}"
    suffix = " (resent)" if resent else ""
    subject = f"You're invited to {org_name}{suffix}"
    html = _render(
        title=f"Join {org_name} on Neoptio",
        body=f"You have been invited to join <strong>{org_name}</strong>. Click below to accept the invitation. This link expires in 7 days.",
        button_label="Accept Invitation",
        url=url,
    )
    return subject, html, url


def org_onboarding(token: str, base_url: str = "http://localhost:3000") -> tuple[str, str, str]:
    url = f"{base_url}/onboard?token={token}"
    subject = "Set up your organization on Neoptio"
    html = _render(
        title="Set up your organization",
        body="You've been invited to create a new organization on Neoptio. Click below to get started. This link expires in 30 days.",
        button_label="Get Started",
        url=url,
    )
    return subject, html, url
