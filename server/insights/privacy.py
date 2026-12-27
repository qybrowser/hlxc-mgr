import re


def mask(value):
    text = re.sub(
        r"https?://\S+|@[\w.-]+|[\w.+-]+@[\w.-]+|(?:\+?86[- ]?)?\d[\d\- ]{5,}\d|"
        r"(?:微信|微号|电话|vx|qq|wechat|联系人|姓名|订单号|身份证|住址|手机号)[:：\s]*[\w-]+|"
        r"[\u4e00-\u9fff]{1,3}(?:先生|女士)|[a-zA-Z0-9_-]{24,}",
        "[已隐藏]",
        str(value),
        flags=re.IGNORECASE,
    )
    return text
