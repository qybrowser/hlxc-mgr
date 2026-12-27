"""Decode Xianyu (goofish) web IM pushes seen on the page's own WebSocket.

Frames come from `wss-goofish.dingtalk.com`. Live chat messages arrive as rows of
`body.syncPushPackage.data` with bizType 40, each a base64 MessagePack document.
The layout follows the agent_eshop extension (content.js), which has handled it in production.
"""

import base64
import binascii
import json
import re
import struct
from urllib.parse import parse_qs, urlparse

WS_HOST = "wss-goofish.dingtalk.com"
CID = re.compile(r"^\d+@goofish$")


class Unpacker:
    """Minimal MessagePack reader: the primitive, map and array types these pushes use."""

    def __init__(self, data: bytes):
        self.data, self.at = data, 0

    def take(self, count):
        if self.at + count > len(self.data):
            raise ValueError("truncated MessagePack")
        chunk = self.data[self.at:self.at + count]
        self.at += count
        return chunk

    def num(self, fmt, size):
        return struct.unpack(">" + fmt, self.take(size))[0]

    def text(self, count):
        return self.take(count).decode("utf-8", "replace")

    def ext(self, count):
        self.take(1)
        return self.take(count)

    def value(self):
        tag = self.take(1)[0]
        if tag <= 0x7F:
            return tag
        if tag >= 0xE0:
            return tag - 0x100
        if tag & 0xE0 == 0xA0:
            return self.text(tag & 0x1F)
        if tag & 0xF0 == 0x90:
            return [self.value() for _ in range(tag & 0x0F)]
        if tag & 0xF0 == 0x80:
            return self.map(tag & 0x0F)
        simple = {0xC0: None, 0xC2: False, 0xC3: True}
        if tag in simple:
            return simple[tag]
        sized = {
            0xC4: ("bin", "B", 1), 0xC5: ("bin", "H", 2), 0xC6: ("bin", "I", 4),
            0xC7: ("ext", "B", 1), 0xC8: ("ext", "H", 2), 0xC9: ("ext", "I", 4),
            0xD9: ("str", "B", 1), 0xDA: ("str", "H", 2), 0xDB: ("str", "I", 4),
            0xDC: ("arr", "H", 2), 0xDD: ("arr", "I", 4), 0xDE: ("map", "H", 2), 0xDF: ("map", "I", 4),
        }
        if tag in sized:
            kind, fmt, size = sized[tag]
            count = self.num(fmt, size)
            if kind == "bin":
                return self.take(count)
            if kind == "ext":
                return self.ext(count)
            if kind == "str":
                return self.text(count)
            if kind == "arr":
                return [self.value() for _ in range(count)]
            return self.map(count)
        numbers = {0xCA: ("f", 4), 0xCB: ("d", 8), 0xCC: ("B", 1), 0xCD: ("H", 2), 0xCE: ("I", 4),
                   0xCF: ("Q", 8), 0xD0: ("b", 1), 0xD1: ("h", 2), 0xD2: ("i", 4), 0xD3: ("q", 8)}
        if tag in numbers:
            return self.num(*numbers[tag])
        if tag in (0xD4, 0xD5, 0xD6, 0xD7, 0xD8):
            return self.ext({0xD4: 1, 0xD5: 2, 0xD6: 4, 0xD7: 8, 0xD8: 16}[tag])
        raise ValueError(f"unsupported MessagePack tag 0x{tag:x}")

    def map(self, count):
        out = {}
        for _ in range(count):
            key = self.value()
            out[str(key)] = self.value()
        return out


def unpack(data: bytes):
    reader = Unpacker(data)
    value = reader.value()
    if reader.at != len(data):
        raise ValueError("trailing bytes after MessagePack value")
    return value


def b64(value):
    if not isinstance(value, str) or len(value) < 4:
        return None
    compact = re.sub(r"\s+", "", value)
    if not re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", compact):
        return None
    try:
        return base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError):
        return None


def loads(value):
    if not isinstance(value, (str, bytes)):
        return None
    try:
        return json.loads(value)
    except ValueError:
        return None


def walk(root):
    """Every dict and list inside root, depth-first."""
    stack, seen, out = [root], set(), []
    while stack:
        value = stack.pop()
        if not isinstance(value, (dict, list)) or id(value) in seen:
            continue
        seen.add(id(value))
        out.append(value)
        stack.extend(value.values() if isinstance(value, dict) else value)
    return out


def frame_json(payload: str, opcode: int = 1):
    """A CDP WebSocket frame payload (text, or base64 for binary frames) as a JSON-like value."""
    if opcode == 1:
        return loads(payload)
    raw = b64(payload)
    if raw is None:
        return None
    parsed = loads(raw.decode("utf-8", "replace"))
    if parsed is not None:
        return parsed
    try:
        return unpack(raw)
    except ValueError:
        return None


def records(frame):
    """Decoded bizType-40 rows (live chat messages); conversation snapshots are other bizTypes."""
    out = []
    for obj in walk(frame):
        if not isinstance(obj, dict):
            continue
        rows = (obj.get("syncPushPackage") or {}).get("data") if isinstance(obj.get("syncPushPackage"), dict) else None
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict) or str(row.get("bizType")) != "40" or not isinstance(row.get("data"), str):
                continue
            raw = b64(row["data"])
            if raw is None:
                continue
            try:
                out.append(unpack(raw))
            except ValueError:
                continue
    return out


def _text_from_custom(value):
    raw = b64(value)
    parsed = loads(raw.decode("utf-8", "replace")) if raw else None
    if not isinstance(parsed, dict):
        return ""
    nested = parsed.get("text")
    if isinstance(nested, str):
        return nested
    if isinstance(nested, dict) and isinstance(nested.get("text"), str):
        return nested["text"]
    return parsed.get("content") if isinstance(parsed.get("content"), str) else ""


TEXT = 1  # contentType of a plain text message; images, cards and voice use other values


def content_block(decoded):
    """decoded["1"]["6"]["3"]: {"2": display text, "4": contentType, "5": JSON {contentType, text: {text}}}.

    Seen in live pushes on 2026-12-24.
    """
    try:
        block = decoded["1"]["6"]["3"]
    except (KeyError, TypeError):
        return None
    return block if isinstance(block, dict) else None


def message_text(decoded):
    block = content_block(decoded)
    if block is not None:
        detail = loads(block.get("5")) if isinstance(block.get("5"), str) else None
        detail = detail if isinstance(detail, dict) else {}
        kind = detail.get("contentType", block.get("4"))
        if kind not in (TEXT, None):
            return ""  # not text: the display string is a placeholder such as [图片]
        nested = detail.get("text")
        if isinstance(nested, dict) and isinstance(nested.get("text"), str) and nested["text"].strip():
            return nested["text"]
        if isinstance(block.get("2"), str) and block["2"].strip():
            return block["2"]
    objects = [o for o in walk(decoded) if isinstance(o, dict)]
    for obj in objects:
        content = obj.get("content") if isinstance(obj.get("content"), dict) else {}
        custom = content.get("custom") or obj.get("custom")
        if isinstance(custom, dict) and (text := _text_from_custom(custom.get("data"))):
            return text
    try:
        known = decoded["1"]["1"]["6"]["3"]["2"]
        if isinstance(known, str) and known.strip():
            return known
    except (KeyError, TypeError):
        pass
    for obj in objects:
        for key in ("text", "content"):
            value = obj.get(key)
            if isinstance(value, str) and value.strip():
                parsed = loads(value)
                if isinstance(parsed, dict):
                    nested = parsed.get("text")
                    if isinstance(nested, str):
                        return nested
                    if isinstance(nested, dict) and isinstance(nested.get("text"), str):
                        return nested["text"]
                return value
            if isinstance(value, dict) and isinstance(value.get("text"), str):
                return value["text"]
    return ""


def message(decoded):
    """{cid, sender, peer, message_id, text, item_id} for one decoded push; fields may be ''."""
    objects = [o for o in walk(decoded) if isinstance(o, dict)]
    cid = next((c for o in objects for c in (o.get("cid"), o.get("2")) if isinstance(c, str) and CID.match(c)), "")
    sender = reminder = message_id = ""
    for obj in objects:
        meta = obj["10"] if isinstance(obj.get("10"), dict) else obj
        ext = loads(meta.get("extJson")) or {}
        tag = loads(meta.get("bizTag")) or {}
        ext = ext if isinstance(ext, dict) else {}
        tag = tag if isinstance(tag, dict) else {}
        sender = sender or str(meta.get("senderUserId") or ext.get("senderUserId") or "").removesuffix("@goofish")
        reminder = reminder or str(meta.get("reminderUrl") or "")
        message_id = message_id or str(meta.get("messageId") or ext.get("messageId") or tag.get("messageId") or "")
    peer = item = ""
    if reminder:
        query = parse_qs(urlparse(reminder).query)
        peer = (query.get("peerUserId") or [""])[0]
        item = (query.get("itemId") or [""])[0]
        if not cid and query.get("sid"):
            cid = query["sid"][0] + "@goofish"
    text = re.sub(r"\s+", " ", message_text(decoded)).strip()
    return dict(cid=cid, sender=sender, peer=peer or sender, message_id=message_id, text=text, item_id=item)


def own_user(frame):
    """The logged-in user id the IM server registered this socket for, if the frame says."""
    headers = frame.get("headers") if isinstance(frame, dict) else None
    return str((headers or {}).get("reg-uid") or "").removesuffix("@goofish")
