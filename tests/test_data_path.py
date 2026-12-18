"""离线回归测试：数据目录规范路径与旧版数据自动迁移。"""
import importlib.util
import json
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


fake_module("astrbot")
fake_module("astrbot.api")
ev = fake_module("astrbot.api.event")


class _F:
    class EventMessageType:
        GROUP_MESSAGE = "group"
        ALL = "all"
        PRIVATE_MESSAGE = "private"

    class PlatformAdapterType:
        ALL = "all"
        AIOCQHTTP = "aiocqhttp"

    class PermissionType:
        ADMIN = "admin"

    def _deco(self, *a, **kw):
        return lambda fn: fn

    for _n in ("command", "command_group", "event_message_type", "platform_adapter_type",
               "permission_type", "regex", "custom_filter", "llm_tool", "on_astrbot_loaded",
               "on_platform_loaded", "on_plugin_loaded", "on_plugin_unloaded", "on_plugin_error",
               "on_waiting_llm_request", "on_llm_request", "on_llm_response",
               "on_decorating_result", "after_message_sent"):
        locals()[_n] = _deco


ev.filter = _F()
ev.AstrMessageEvent = type("AstrMessageEvent", (), {})
ev.MessageEventResult = type("MessageEventResult", (), {})
ev.MessageChain = type("MessageChain", (), {})

st = fake_module("astrbot.api.star")
st.Context = type("Context", (), {})
st.Star = type("Star", (), {"__init__": lambda self, context: setattr(self, "context", context)})
st.register = lambda *a, **kw: (lambda cls: cls)

api = fake_module("astrbot.api")
api.logger = type("L", (), {k: (lambda self, *a: None) for k in ("debug", "info", "error", "warning")})()
api.AstrBotConfig = type("AstrBotConfig", (dict,), {"__init__": lambda self, data=None, *a, **kw: dict.__init__(self, data or {})})

comp = fake_module("astrbot.api.message_components")
for _n in ("Plain", "At", "Image", "Record", "Video", "File", "Reply", "Node", "Nodes", "Forward", "Poke", "Face", "Music"):
    setattr(comp, _n, type(_n, (), {"__init__": lambda self, *a, **kw: None}))

spec = importlib.util.spec_from_file_location("data_path_under_test", MOD_PATH)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class FakeContext:
    def __init__(self, data_dir):
        self.data_dir = data_dir


with tempfile.TemporaryDirectory() as tmp:
    ctx = FakeContext(tmp)
    # 1. 新路径规范：data/plugin_data/<plugin_name>/invite_data.json
    new_file = mod.get_global_plugin_data_file(ctx)
    expected = os.path.join(tmp, "plugin_data", "astrbot_plugin_Group_Invitation", "invite_data.json")
    assert new_file == expected, new_file
    assert os.path.isdir(os.path.dirname(new_file))
    print("[OK] 数据文件路径符合规范:", os.path.relpath(new_file, tmp))

    # 2. 旧版扁平文件自动迁移，旧文件保留
    legacy_dir = os.path.join(tmp, "plugin-data")
    os.makedirs(legacy_dir, exist_ok=True)
    legacy_file = os.path.join(legacy_dir, "invitecount.json")
    legacy_data = {"10001": {"nickname": "小明", "inviter": None}}
    with open(legacy_file, "w", encoding="utf-8") as f:
        json.dump(legacy_data, f, ensure_ascii=False)
    plugin = mod.InviteQueryPlugin(ctx, api.AstrBotConfig())
    assert plugin.invite_data == legacy_data, plugin.invite_data
    assert os.path.exists(legacy_file), "旧文件应保留以便回滚"
    with open(new_file, encoding="utf-8") as f:
        assert json.load(f) == legacy_data
    print("[OK] 旧数据自动迁移到新路径，旧文件保留")

    # 3. 迁移后再次加载不会重复覆盖
    plugin.invite_data["10002"] = {"nickname": "小红", "inviter": "10001"}
    plugin.save()
    plugin2 = mod.InviteQueryPlugin(ctx, api.AstrBotConfig())
    assert "10002" in plugin2.invite_data, plugin2.invite_data
    print("[OK] 新路径数据优先加载")

    # 4. 背景图目录：旧目录仍可读
    legacy_img_dir = os.path.join(legacy_dir, "invitecount_images")
    os.makedirs(legacy_img_dir, exist_ok=True)
    img = os.path.join(legacy_img_dir, "bg.png")
    with open(img, "wb") as f:
        f.write(b"png")
    assert plugin2.get_random_bgimg_path() == img
    print("[OK] 旧背景图目录兼容")

print("ALL TESTS PASSED")
