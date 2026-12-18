"""离线回归测试：图片卡片配色主题、base64 背景图与 CSS 注入。"""
import asyncio
import base64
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


fake_module("astrbot")
fake_module("astrbot.api")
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
        return lambda fn: fn

    for _n in ("command", "command_group", "event_message_type", "platform_adapter_type",
               "permission_type", "regex", "custom_filter", "llm_tool", "on_astrbot_loaded",
               "on_platform_loaded", "on_plugin_loaded", "on_plugin_unloaded", "on_plugin_error",
               "on_waiting_llm_request", "on_llm_request", "on_llm_response",
               "on_decorating_result", "after_message_sent"):
        locals()[_n] = _deco


event_mod.filter = _Filter()
event_mod.AstrMessageEvent = type("AstrMessageEvent", (), {})
event_mod.MessageEventResult = type("MessageEventResult", (), {})
event_mod.MessageChain = type("MessageChain", (), {})

star_mod = fake_module("astrbot.api.star")
star_mod.Context = type("Context", (), {})
star_mod.Star = type("Star", (), {"__init__": lambda self, context: setattr(self, "context", context)})
star_mod.register = lambda *a, **kw: (lambda cls: cls)

api_mod = fake_module("astrbot.api")
api_mod.logger = type("L", (), {k: (lambda self, *a: None) for k in ("debug", "info", "error", "warning")})()
api_mod.AstrBotConfig = type("AstrBotConfig", (dict,), {"__init__": lambda self, data=None, *a, **kw: dict.__init__(self, data or {})})

comp_mod = fake_module("astrbot.api.message_components")
for _name in ("Plain", "At", "Image", "Record", "Video", "File", "Reply", "Node", "Nodes", "Forward", "Poke", "Face", "Music"):
    setattr(comp_mod, _name, type(_name, (), {"__init__": lambda self, *a, **kw: None}))

spec = importlib.util.spec_from_file_location("card_theme_under_test", MOD_PATH)
plugin_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin_mod)


class FakeContext:
    def __init__(self, data_dir):
        self.data_dir = data_dir

    def get_platform_name(self):
        return "aiocqhttp"


class FakeEvent:
    def image_result(self, url):
        return ("image", url)

    def plain_result(self, text):
        return ("plain", text)


# 1x1 透明 PNG
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg=="
)


async def main():
    with tempfile.TemporaryDirectory() as tmp:
        ctx = FakeContext(tmp)
        plugin = plugin_mod.InviteQueryPlugin(ctx, api_mod.AstrBotConfig({"enable_image_render": True}))

        # 各主题都应输出鲜明渐变，而不是原来的浅米白
        for theme, marker in (("aurora", "#667eea"), ("ocean", "#2193b0"),
                              ("sunset", "#ff7e5f"), ("forest", "#11998e"),
                              ("classic", "#fdf6ee")):
            plugin.config["card_theme"] = theme
            css = plugin._theme_background_css()
            assert marker in css, f"{theme}: {css}"
        plugin.config["card_theme"] = "aurora"
        assert "#667eea" in plugin._theme_background_css()
        print("[OK] 5 套渐变主题可用，默认 aurora")

        # 自定义背景图走 base64 data URI，不再有 file://
        plugin.config.pop("card_theme", None)
        folder = os.path.join(tmp, "plugin-data", "invitecount_images")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "背景 图.png"), "wb") as f:
            f.write(TINY_PNG)
        css = plugin.get_background_css()
        assert "data:image/png;base64," in css, css
        assert "file://" not in css, css
        print("[OK] 自定义背景图转为 base64 data URI（中文/空格路径可用）")

        # try_render_html 注入页面底色并替换占位符
        captured = {}

        async def fake_html_render(html, data, return_url=False):
            captured["html"] = html
            return "https://example.com/card.png"

        plugin.html_render = fake_html_render
        body = "<div style='background:__BG__;'>卡片内容</div>"
        outputs = [out async for out in plugin.try_render_html(FakeEvent(), body, {}, " fallback")]
        assert len(outputs) == 1 and outputs[0][0] == "image", outputs
        html = captured["html"]
        assert "__BG__" not in html, html
        assert "<style>html,body{margin:0;padding:0;" in html, html
        assert "Microsoft YaHei" in html, html
        assert "data:image/png;base64," in html, html
        print("[OK] CSS 注入成功，占位符已替换，无白边")

        # 关闭渲染时仍回退纯文本
        plugin.config["enable_image_render"] = False
        outputs = [out async for out in plugin.try_render_html(FakeEvent(), body, {}, "fallback")]
        assert outputs == [("plain", "fallback")], outputs
        print("[OK] 关闭渲染时回退文本")


asyncio.run(main())
print("ALL TESTS PASSED")
