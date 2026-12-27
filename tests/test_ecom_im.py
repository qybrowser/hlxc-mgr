import base64
import json
import shutil
import subprocess
import struct
import unittest
from unittest.mock import AsyncMock, patch

from apps.ecom.im.worker import goofish
from apps.ecom.im.worker.chat import same


def pack(v):
    """Just enough MessagePack to build test pushes."""
    if v is None:
        return b"\xc0"
    if isinstance(v, bool):
        return b"\xc3" if v else b"\xc2"
    if isinstance(v, int):
        return bytes([v]) if 0 <= v < 128 else b"\xd3" + struct.pack(">q", v)
    if isinstance(v, str):
        raw = v.encode()
        return (bytes([0xA0 | len(raw)]) if len(raw) < 32 else b"\xd9" + bytes([len(raw)])) + raw
    if isinstance(v, list):
        return bytes([0x90 | len(v)]) + b"".join(pack(x) for x in v)
    if isinstance(v, dict):
        return bytes([0x80 | len(v)]) + b"".join(pack(k) + pack(x) for k, x in v.items())
    raise TypeError(v)


def push(decoded, biz=40):
    row = {"bizType": biz, "data": base64.b64encode(pack(decoded)).decode()}
    return json.dumps({"lwp": "/s/para", "headers": {"reg-uid": "138860376@goofish"},
                       "body": {"syncPushPackage": {"data": [row]}}})


def buyer_message(text, sender="2201", cid="55123@goofish", mid="m-1"):
    custom = base64.b64encode(json.dumps({"contentType": 1, "text": {"text": text}}).encode()).decode()
    return {"1": {"2": cid, "6": {"3": {"5": custom}}, "10": {
        "senderUserId": sender, "messageId": mid,
        "reminderUrl": f"fleamarket://message_chat?itemId=900&peerUserId={sender}&sid=55123"}},
        "content": {"custom": {"data": custom}}}


def live_message(text, content_type=1, sender="2201", cid="55123@goofish"):
    """Layout of a real buyer push captured on 2026-12-24 (values replaced)."""
    detail = json.dumps({"atUsers": [], "contentType": content_type, "text": {"text": text}}, ensure_ascii=False)
    return {"1": {"1": {"1": "x"}, "2": cid, "3": "seq", "4": 1, "5": 2,
                  "6": {"1": 101, "3": {"1": "", "2": text if content_type == 1 else "[图片]", "3": "",
                                        "4": content_type, "5": detail}},
                  "10": {"senderUserId": sender, "reminderContent": text,
                         "bizTag": json.dumps({"sourceId": "S:1", "messageId": "abc123"}),
                         "reminderUrl": f"fleamarket://message_chat?itemId=900&peerUserId={sender}&sid=55123"}},
            "3": {"needPush": "true"}}


class DecodeTest(unittest.TestCase):
    def test_live_layout(self):
        [decoded] = goofish.records(goofish.frame_json(push(live_message("测试客服，这个还在吗"))))
        self.assertEqual(goofish.message(decoded), dict(
            cid="55123@goofish", sender="2201", peer="2201", message_id="abc123", text="测试客服，这个还在吗",
            item_id="900"))
        [image] = goofish.records(goofish.frame_json(push(live_message("", content_type=2))))
        self.assertEqual(goofish.message(image)["text"], "")
        # Read receipts and similar notices share bizType 40 but carry no conversation.
        [notice] = goofish.records(goofish.frame_json(push({"1": [{"1": "x" * 19, "4": "y" * 17}]})))
        self.assertEqual(goofish.message(notice)["cid"], "")

    def test_buyer_push(self):
        frame = goofish.frame_json(push(buyer_message("这个还在吗？  包邮吗")))
        self.assertEqual(goofish.own_user(frame), "138860376")
        [decoded] = goofish.records(frame)
        self.assertEqual(goofish.message(decoded), dict(
            cid="55123@goofish", sender="2201", peer="2201", message_id="m-1", text="这个还在吗？ 包邮吗", item_id="900"))

    def test_history_and_noise_are_ignored(self):
        self.assertEqual(goofish.records(goofish.frame_json(push(buyer_message("x"), biz=370))), [])
        self.assertIsNone(goofish.frame_json("not json"))
        self.assertEqual(goofish.records({"body": {"syncPushPackage": {"data": [{"bizType": 40, "data": "!!"}]}}}), [])

    def test_binary_frame_and_wide_types(self):
        value = {"n": -5, "big": 2 ** 40, "f": True, "none": None, "s": "长" * 40, "arr": list(range(3))}
        payload = base64.b64encode(pack(value)).decode()
        self.assertEqual(goofish.frame_json(payload, opcode=2), value)
        with self.assertRaises(ValueError):
            goofish.unpack(pack(value) + b"\x00")

    def test_loose_text_match(self):
        self.assertTrue(same("在吗 包邮吗", "在吗包邮吗"))
        self.assertTrue(same("这个还在吗[微笑]", "这个还在吗"))
        self.assertFalse(same("在", "不在"))
        self.assertFalse(same("", ""))


class HandlerTest(unittest.TestCase):
    def test_seller_comes_from_the_run(self):
        from server.workflows.ecom import im

        job = {"account": {"platform": "xianyu", "external_id": "138860376"}}
        body = im.Incoming(cid="1@goofish", peer_user_id="2", message_id="m", content="在吗", item_id="900")
        reply = {"data": {"duplicate": False, "conversation_status": "AI_ACTIVE", "reply": {"content": "在的"}}}
        response = type("R", (), {"is_success": True, "status_code": 200, "json": lambda self: reply})()
        post = AsyncMock(return_value=response)
        with patch.object(im, "settings", return_value=("http://agent", "k")), \
                patch("httpx.AsyncClient.post", post):
            import asyncio
            out = asyncio.run(im.ask(job, body))
        self.assertEqual(out, {"duplicate": False, "status": "AI_ACTIVE", "handoff": "", "reply": "在的"})
        sent = post.call_args.kwargs["json"]
        self.assertEqual((sent["platform_code"], sent["external_account_id"], sent["item_id"]),
                         ("XIANYU", "138860376", "900"))


class PddTest(unittest.TestCase):
    """PddChat reads the page store; only messages newer than the start are answered."""

    def chat(self, pages):
        from apps.ecom.im.worker import pdd

        chat = pdd.PddChat.__new__(pdd.PddChat)
        chat.queue, chat.seen, chat.since, chat.polled = [], set(), None, 0.0
        chat.js = lambda expr: pages.pop(0)
        return chat

    def row(self, ident, ts, text="在吗", cid="2001", item="9"):
        return {"cid": cid, "id": ident, "role": "user", "type": 0, "ts": ts, "text": text, "item": item}

    def test_fresh_question_waits_briefly_for_the_goods(self):
        chat = self.chat([
            [1000.0, []],
            [1001.0, [self.row("q", 1000.5, item="")]],          # source notice not there yet
            [1002.0, [self.row("q", 1000.5, item="1047")]],      # it arrived
            [1003.0, [self.row("q", 1000.5, item="1047"), self.row("r", 990.0, item="")]],          # history
            [1009.0, [self.row("s", 1004.0, item="")]],          # never comes: asked without goods
        ])
        for _ in range(5):
            chat.poll()
        self.assertEqual([(m["message_id"], m["item_id"]) for m in chat.queue], [("q", "1047"), ("s", "")])

    def test_history_is_skipped_even_when_the_list_loads_late(self):
        chat = self.chat([
            [1000.0, []],                                      # store ready, list not loaded yet
            [1001.0, [self.row("old", 900)]],                  # history arrives late
            [1005.0, [self.row("old", 900), self.row("new", 1004, "这个多少钱")]],
            [1006.0, [self.row("old", 900), self.row("new", 1004, "这个多少钱")]],
        ])
        for _ in range(4):
            chat.poll()
        self.assertEqual([(m["message_id"], m["text"], m["cid"], m["peer"]) for m in chat.queue],
                         [("new", "这个多少钱", "2001", "2001")])

    def test_store_not_ready_sets_no_baseline(self):
        chat = self.chat([[1000.0, None], [1010.0, [self.row("old", 1005)]]])
        chat.poll()
        self.assertIsNone(chat.since)
        chat.poll()
        self.assertEqual(chat.queue, [])  # first real read is the baseline

    def test_send_needs_the_same_buyer_message_last(self):
        from apps.ecom.im.worker.chat import Skip

        m = {"cid": "2001", "message_id": "a"}
        for last in ({"role": "mall_cs", "id": "b"}, {"role": "user", "id": "b"}, None):
            with self.assertRaises(Skip):
                self.chat([last]).check(m)
        self.chat([{"role": "user", "id": "a"}]).check(m)


NODE = shutil.which("node")


@unittest.skipUnless(NODE, "needs node")
class PddStoreTest(unittest.TestCase):
    """The page helpers on a store shaped like the live one (2026-12-27): platform hints and PDD's
    own robot carry a template_name; only untemplated messages are people."""

    def run_js(self, chat, expr):
        from apps.ecom.im.worker.pdd import HELPERS

        state = {"chatList": [chat], "currentUserInfo": chat, "userInfo": {"mall_id": 1}}
        script = ("globalThis.window = globalThis; const document = {querySelector: () => ({__vue__: {$store: {state: %s}}})};"
                  "%s; process.stdout.write(JSON.stringify(%s));" % (json.dumps(state), HELPERS, expr))
        out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30, encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def msg(self, ident, ts, role, tpl="", type_=0, info=None):
        return {"msg_id": ident, "ts": ts, "from": {"role": role, "uid": "u"}, "type": type_, "content": "x",
                "template_name": tpl, "info": info or {}}

    def conversation(self, *extra):
        msgs = [
            self.msg("card", 100, "user", "user_goods_card", info={"goodsID": 1047, "linkUrl": "x?goods_id=1047"}),
            self.msg("bot1", 101, "mall_cs", "mall_robot_text_msg"),
            self.msg("bot2", 102, "mall_cs", "merchant_robot_open_guide_hint", 74),
            self.msg("q1", 110, "user"),
            self.msg("src", 111, "user", "user_source", 41, {"goods_info": {"goods_id": 2002}}),
            self.msg("q2", 150, "user"),
            self.msg("hint", 150, "user", "mall_robot_same_answer", 31),
            self.msg("q3", 160, "user"),
            self.msg("hint2", 160, "user", "merchant_robot_system_hint_action_button_behind", 31),
            *extra,
        ]
        return {"userInfo": {"uid": "2001"}, "messageList": msgs[:-1], "lastMessage": msgs[-1]}

    def test_only_typed_messages_are_questions_and_carry_the_goods(self):
        rows = self.run_js(self.conversation(), "__pdd.incoming()")
        self.assertEqual([(r["id"], r["item"]) for r in rows], [("q1", "2002"), ("q2", "2002"), ("q3", "2002")])

    def test_hints_and_robot_do_not_block_the_reply(self):
        self.assertEqual(self.run_js(self.conversation(), "__pdd.last('2001')")["id"], "q3")

    def test_a_person_on_the_shop_side_still_blocks(self):
        last = self.run_js(self.conversation(self.msg("human", 170, "mall_cs")), "__pdd.last('2001')")
        self.assertEqual((last["id"], last["role"]), ("human", "mall_cs"))


class WorkerTest(unittest.TestCase):
    """handle(): what reaches the buyer and how each outcome is logged."""

    def run_one(self, answer, mode="自动发送"):
        from apps.ecom.im.worker import main

        chat = type("C", (), {"customer": lambda self, cid: {}, "replies": []})()
        chat.reply = lambda m, text: chat.replies.append(text) or "已发送"
        relay = type("R", (), {"ask": lambda self, **kw: answer})()
        log = main.Log()
        m = {"cid": "123456@goofish", "peer": "2", "message_id": "x", "text": "在吗", "item_id": "", "received": 0}
        with patch.object(main, "wait", return_value=False):
            main.handle(chat, relay, log, m, {"send_mode": mode, "reply_delay": 0})
        return chat.replies, log.rows[-1]["结果"], log.rows[-1]["说明"]

    def test_human_active_conversation_is_left_to_the_person(self):
        replies, result, note = self.run_one({"status": "HUMAN_ACTIVE", "reply": ""})
        self.assertEqual((replies, result), ([], "转人工"))
        self.assertIn("人工客服接待中", note)

    def test_handoff_reply_is_sent_once(self):
        replies, result, _ = self.run_one({"status": "WAITING_USER", "reply": "已经帮您转过去了"})
        self.assertEqual((replies, result), (["已经帮您转过去了"], "已回复"))

    def test_draft_mode_never_sends(self):
        replies, result, _ = self.run_one({"status": "AI_ACTIVE", "reply": "在的"}, mode="只生成不发送")
        self.assertEqual((replies, result), ([], "未发送"))


if __name__ == "__main__":
    unittest.main()
