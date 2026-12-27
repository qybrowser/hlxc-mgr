import re


def valid_identity(platform, value):
    if platform in ("xiaohongshu", "douyin"):
        return bool(re.fullmatch(r"[A-Za-z0-9_-]{6,120}", value)) and value != "local-63303"
    return value.isascii() and value.isdigit() and int(value) > 0
