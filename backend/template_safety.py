"""Shared subscription templates must never distribute a CA private key."""
import re

FIELDS = {
    "loon": ("ca-p12", "ca-passphrase"),
    "quanx": ("p12", "passphrase"),
}


def sanitize_template(target, content):
    if not isinstance(content, str):
        return content
    fields = FIELDS.get(target, ())
    if fields:
        pattern = r"^([ \t]*(?:" + "|".join(map(re.escape, fields)) + r")[ \t]*=[ \t]*)[^\r\n]*"
        content = re.sub(pattern, lambda m: m.group(1), content, flags=re.M | re.I)
    return content


def clean_stored_templates(conn):
    for target in FIELDS:
        key = "template:" + target
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        if row and row[0]:
            cleaned = sanitize_template(target, row[0])
            if cleaned != row[0]:
                conn.execute("UPDATE settings SET value=? WHERE key=?", (cleaned, key))
