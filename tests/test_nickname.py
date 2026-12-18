"""昵称修复回归测试：用桩模块模拟 AstrBot 环境，验证昵称解析与排行榜显示。"""
import asyncio
import importlib.util
import os
import sys
import tempfile
import types

MOD_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")


def fake_module(name):
    mod = types.ModuleType(name)
    mod.__path__ = []
    sys.modules[name] = mod
    return mod


# --- 包层级 ---
fake_module("astrbot")
fake_module("astrbot.api")

# --- astrbot.api.event ---
event_mod = fake_module("astrbot.api.event")


class _Filter:
    class EventMessageType:
        ALL = "all"
        GROUP_MESSAGE = "group"
        PRIVATE_MESSAGE = "private"

    class PlatformAdapterType:
        ALL = "all"
        AIOCQHTTP = "aiocqhttp"

    class PermissionType:
        ADMIN = "admin"

    def _deco(self, *a, **kw):
        def wrap(fn):
            return fn
        return wrap

    command = _deco
    command_group = _deco
    event_message_type = _deco
    platform_adapter_type = _deco
    permission_type = _deco
    regex = _deco
    custom_filter = _deco
    llm_tool = _deco
    on_astrbot_loaded = _deco
    on_platform_loaded = _deco
    on_plugin_loaded = _deco
    on_plugin_unloaded = _deco
    on_plugin_error = _deco
    on_waiting_llm_request = _deco
    on_llm_request = _deco
    on_llm_response = _deco
    on_decorating_result = _deco
    after_message_sent = _deco


event_mod.filter = _Filter()


class AstrMessageEvent:
    pass


class MessageEventResult:
    pass


class MessageChain:
    def __init__(self, *a, **kw):
        pass

    def message(self, text):
        return self

    def file_image(self, path):
        return self


event_mod.AstrMessageEvent = AstrMessageEvent
event_mod.MessageEventResult = MessageEventResult
event_mod.MessageChain = MessageChain

# --- astrbot.api.star ---
star_mod = fake_module("astrbot.api.star")


class Context:
    pass


class Star:
    def __init__(self, context):
        self.context = context


def register(*a, **kw):
    def wrap(cls):
        return cls
    return wrap


star_mod.Context = Context
star_mod.Star = Star
star_mod.register = register

# --- astrbot.api ---
api_mod = fake_module("astrbot.api")


class _Logger:
    def debug(self, *a):
        pass

    info = debug
    error = debug
    warning = debug


class AstrBotConfig(dict):
    def __init__(self, data=None, *a, **kw):
        super().__init__(data or {})


api_mod.logger = _Logger()
api_mod.AstrBotConfig = AstrBotConfig

# --- astrbot.api.message_components ---
comp_mod = fake_module("astrbot.api.message_components")


class _Comp:
    def __init__(self, *a, **kw):
        self.qq = kw.get("qq")

    @staticmethod
    def fromURL(url):
        return _Comp()

    @staticmethod
    def fromFileSystem(path):
        return _Comp()


for _name in ("Plain", "At", "Image", "Record", "Video", "File", "Reply", "Node", "Nodes", "Forward", "Poke", "Face", "Music"):
    setattr(comp_mod, _name, type(_name, (_Comp,), {}))

# --- 加载被测插件 ---
spec = importlib.util.spec_from_file_location("group_invitation_under_test", MOD_PATH)
plugin_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin_mod)


class FakeContext:
    def __init__(self, data_dir):
        self.data_dir = data_dir

    def get_platform_name(self):
        return "aiocqhttp"


class FakeApi:
    def __init__(self):
        self.members = {
            "10001": {"user_id": "10001", "card": "小明", "nickname": "小明昵称"},
            "10002": {"user_id": "10002", "card": "", "nickname": "小红"},
            "10003": {"user_id": "10003", "card": "", "nickname": "老李"},
        }
        # 已退群成员：群成员接口查不到，但陌生人接口能拿到昵称
        self.strangers = {"20001": {"user_id": 20001, "nickname": "退群的老王"}}
        self.calls = []

    async def call_action(self, action, **params):
        self.calls.append((action, params))
        if action == "get_group_member_info":
            uid = str(params.get("user_id"))
            if uid not in self.members:
                return {"retcode": 100, "data": None}
            return {"retcode": 0, "data": self.members[uid]}
        if action == "get_group_member_list":
            return {"retcode": 0, "data": list(self.members.values())}
        if action == "get_stranger_info":
            uid = str(params.get("user_id"))
            if uid in self.strangers:
                return {"retcode": 0, "data": self.strangers[uid]}
            return {"retcode": 100, "data": None}
        return {"retcode": 100}


class FakeBot:
    def __init__(self):
        self.api = FakeApi()


class FakeMsgObj:
    raw_message = {"group_id": "123456"}

    def __init__(self):
        self.message = []
        self.sender = {"user_id": "99999", "nickname": "查询者"}


class FakeEvent(AstrMessageEvent):
    def __init__(self):
        self.bot = FakeBot()
        self.message_obj = FakeMsgObj()
        self.message_str = "/邀请排行"

    def get_group_id(self):
        return "123456"

    def get_platform_name(self):
        return "aiocqhttp"

    def get_sender_id(self):
        return "99999"

    def plain_result(self, text):
        return ("plain", text)

    def image_result(self, url):
        return ("image", url)


async def main():
    with tempfile.TemporaryDirectory() as tmp:
        ctx = FakeContext(tmp)
        plugin = plugin_mod.InviteQueryPlugin(ctx, AstrBotConfig({"enable_image_render": False}))
        event = FakeEvent()

        # 1. 单成员昵称解析（含乱码修复、列表兜底、失败回退）
        for uid, expected in (("10001", "小明"), ("10002", "小红"), ("10003", "老李")):
            got = await plugin.try_get_nickname("123456", uid, event)
            assert got == expected, f"{uid}: 期望 {expected}，实际 {got}"
        assert await plugin.try_get_nickname("123456", "404", event) == "404"
        assert plugin._fix_mojibake("Ã¥°Â") != ""  # 乱码修复不抛异常
        print("[OK] 昵称多路径解析 + 失败回退")

        # 2. 同步昵称到所有作用域桶
        plugin.invite_data = {
            "aiocqhttp:GLOBAL": {
                "10001": {"nickname": "10001", "inviter": None},
                "10002": {"nickname": "10002", "inviter": "10001"},
                "10003": {"nickname": "10003", "inviter": "10001", "join_time": "2026-12-10 10:00:00"},
            }
        }
        await plugin.sync_all_group_members(event, "123456")
        bucket = plugin.invite_data["aiocqhttp:GLOBAL"]
        assert bucket["10001"]["nickname"] == "小明", bucket["10001"]
        assert bucket["10003"]["nickname"] == "老李", bucket["10003"]
        print("[OK] 旧缓存昵称同步刷新")

        # 3. 排行榜文本应显示昵称而非 QQ 号
        event.message_str = "/邀请排行 总"
        outputs = []
        async for out in plugin.cmd_invite_rank(event):
            outputs.append(out)
        text = "\n".join(str(o[1]) for o in outputs if o[0] == "plain")
        assert "小明(10001)" in text, text
        assert "1. 10001(10001)" not in text, text
        print("[OK] 排行榜显示昵称:", [line for line in text.splitlines() if "有效:" in line])

        # 4. 缓存命中后不再重复调接口
        before = len(event.bot.api.calls)
        await plugin.fetch_member_name(event, "123456", "10001")
        assert len(event.bot.api.calls) == before
        print("[OK] 内存缓存命中，无重复 API 调用")

        # 5. HTML 转义，避免恶意昵称破坏卡片
        assert plugin._e("<script>x</script>&'") == "&lt;script&gt;x&lt;/script&gt;&amp;&#x27;"
        print("[OK] HTML 文本转义")

        # 6. /我的邀请 不改写事件消息
        event.message_str = "/我的邀请"
        mine = [out async for out in plugin.cmd_my_invite(event)]
        assert event.message_str == "/我的邀请", event.message_str
        mine_text = "\n".join(str(o[1]) for o in mine if o[0] == "plain")
        assert "99999" in mine_text, mine_text
        print("[OK] /我的邀请 不污染事件消息")

        # 7. 已退群成员：陌生人接口兜底
        assert await plugin.try_get_nickname("123456", "20001", event) == "退群的老王"
        assert any(c[0] == "get_stranger_info" for c in event.bot.api.calls)
        print("[OK] 已退群成员经陌生人接口取到昵称")

        # 8. 昵称写入持久库，重启后仍可显示（即使接口全部失败）
        assert plugin.nickname_cache.get("20001") == "退群的老王"
        plugin2 = plugin_mod.InviteQueryPlugin(ctx, AstrBotConfig({"enable_image_render": False}))
        event2 = FakeEvent()
        event2.bot = types.SimpleNamespace(api=types.SimpleNamespace(
            call_action=lambda *a, **kw: (_ for _ in ()).throw(Exception("接口不可用"))
        ))
        # 需要 async 版本
        class DeadApi:
            async def call_action(self, *a, **kw):
                raise Exception("接口不可用")
        event2.bot = types.SimpleNamespace(api=DeadApi())
        assert await plugin2.try_get_nickname("123456", "20001", event2) == "退群的老王"
        print("[OK] 持久昵称库：接口全挂仍显示昵称")

        # 9. /邀请修复昵称 管理员可强制回写 inviter_name
        plugin.invite_data["aiocqhttp:GLOBAL"]["10002"]["inviter_name"] = "10001"
        event.message_str = "/邀请修复昵称"
        event.get_messages = lambda: []
        # FakeEvent 需 is_admin
        event.is_admin = lambda: True
        fixed = [out async for out in plugin.cmd_fix_nicknames(event)]
        assert plugin.invite_data["aiocqhttp:GLOBAL"]["10002"]["inviter_name"] == "小明", fixed
        print("[OK] /邀请修复昵称 强制回写邀请人昵称")


asyncio.run(main())
print("ALL TESTS PASSED")
