"""离线回归测试：退群不计入有效邀请的识别与统计。"""
import importlib.util
import os
import sys
import tempfile
import types

MOD_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")

# 复用 nickname 测试的桩环境
exec(open(os.path.join(os.path.dirname(__file__), 'test_nickname.py'), encoding='utf-8').read().split('async def main()')[0], globals())

import asyncio


class FakeEvent(AstrMessageEvent):
    def __init__(self, raw):
        self.message_obj = types.SimpleNamespace(raw_message=raw, message=[], sender={})
        self.message_str = ""
        self.bot = types.SimpleNamespace(api=FakeApi())

    def get_group_id(self):
        return self.message_obj.raw_message.get('group_id')

    def get_platform_name(self):
        return "aiocqhttp"

    def get_sender_id(self):
        return "99999"

    def is_admin(self):
        return True

    def plain_result(self, text):
        return ("plain", text)

    def image_result(self, url):
        return ("image", url)


async def run():
    with tempfile.TemporaryDirectory() as tmp:
        ctx = FakeContext(tmp)
        p = plugin_mod.InviteQueryPlugin(ctx, AstrBotConfig({"enable_image_render": False, "storage_scope": "global"}))

        # 1) 入群事件：A 邀请 B 进群（post_type=notice, sub_type=invite）
        join = FakeEvent({"post_type": "notice", "notice_type": "group_increase", "sub_type": "invite",
                          "group_id": "111", "user_id": "222", "operator_id": "111"})
        await p.handle_group_event(join)
        bucket = p.invite_data["aiocqhttp:GLOBAL"]
        assert bucket["222"]["inviter"] == "111", bucket
        assert bucket["222"].get("leave_type") is None
        print("[OK] 入群记录邀请关系")

        # 2) 退群事件：sub_type 缺失（新协议常见）—— 应默认按退群处理
        leave = FakeEvent({"post_type": "notice", "notice_type": "group_decrease",
                           "group_id": "111", "user_id": "222"})
        await p.handle_group_event(leave)
        assert bucket["222"].get("leave_type") == "自己退群", bucket["222"]
        print("[OK] 退群事件（无 sub_type）默认按退群标记")

        # 3) 排行统计：111 的有效应为 0，无效 1
        rank_ev = FakeEvent({"group_id": "111"})
        rank_ev.message_str = "/邀请排行 总"
        out = [o async for o in p.cmd_invite_rank(rank_ev)]
        text = "\n".join(str(o[1]) for o in out if o[0] == "plain")
        line = [l for l in text.splitlines() if "有效:" in l]
        assert line, text
        assert "有效:0" in line[0] and "无效:1" in line[0], line
        print("[OK] 退群成员不计入有效邀请:", line[0])

        # 4) 被踢也标记
        p.invite_data["aiocqhttp:GLOBAL"]["333"] = {"inviter": "111", "nickname": "333", "leave_type": None}
        kick = FakeEvent({"post_type": "notice", "notice_type": "group_decrease", "sub_type": "kick",
                          "group_id": "111", "user_id": "333", "operator_id": "999"})
        await p.handle_group_event(kick)
        assert str(p.invite_data["aiocqhttp:GLOBAL"]["333"]["leave_type"]).startswith("被踢"), p.invite_data["aiocqhttp:GLOBAL"]["333"]
        print("[OK] 被踢成员标记离群")

        # 5) post_type 缺失但 notice_type 明确 —— 仍处理
        p.invite_data["aiocqhttp:GLOBAL"]["444"] = {"inviter": "111", "nickname": "444", "leave_type": None}
        leave2 = FakeEvent({"notice_type": "group_decrease", "sub_type": "leave",
                            "group_id": "111", "user_id": "444"})
        await p.handle_group_event(leave2)
        assert p.invite_data["aiocqhttp:GLOBAL"]["444"]["leave_type"] == "自己退群"
        print("[OK] post_type 缺失时仍识别退群")

        # 6) 手动标记退群命令
        p.invite_data["aiocqhttp:GLOBAL"]["555"] = {"inviter": "111", "nickname": "555", "leave_type": None}
        mark = [o async for o in p.cmd_mark_leave(FakeEvent({"group_id": "111"}), "555")]
        assert p.invite_data["aiocqhttp:GLOBAL"]["555"]["leave_type"] == "手动标记退群"
        print("[OK] /邀请标记退群 命令生效")

        # 7) 诊断含最近通知
        diag = [o async for o in p.cmd_diagnose(FakeEvent({"group_id": "111"}), "222")]
        assert "group_decrease" in diag[0][1], diag[0][1]
        print("[OK] /邀请诊断 显示退群事件捕获情况")


asyncio.run(run())
print("ALL TESTS PASSED")
