from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star, register
from astrbot.api import logger, AstrBotConfig
import base64
import html as html_lib
import json
import mimetypes
import os
from datetime import datetime, timedelta
import astrbot.api.message_components as Comp
from astrbot.api.message_components import At
import random

PLUGIN_NAME = "astrbot_plugin_Group_Invitation"


def _get_data_root(context):
    """定位 AstrBot 的 data 目录：优先 context.data_dir，否则向上递归查找。"""
    base = getattr(context, 'data_dir', None)
    if base and os.path.isdir(base):
        return base
    now = os.path.abspath(os.path.dirname(__file__))
    while True:
        if os.path.basename(now) == 'data':
            return now
        parent = os.path.dirname(now)
        if parent == now:
            return os.path.abspath(os.path.join(os.path.dirname(__file__), '../../../data'))
        now = parent


def get_global_plugin_data_file(context):
    """新版规范路径：data/plugin_data/<plugin_name>/invite_data.json"""
    plugin_data_dir = os.path.join(_get_data_root(context), 'plugin_data', PLUGIN_NAME)
    os.makedirs(plugin_data_dir, exist_ok=True)
    return os.path.join(plugin_data_dir, 'invite_data.json')


def get_legacy_data_file(context):
    """旧版扁平路径：data/plugin-data/invitecount.json（仅用于一次性迁移）"""
    return os.path.join(_get_data_root(context), 'plugin-data', 'invitecount.json')


def get_legacy_bgimg_folder(context):
    """旧版背景图目录：data/plugin-data/invitecount_images（只读兼容）"""
    return os.path.join(_get_data_root(context), 'plugin-data', 'invitecount_images')

@register("astrbot_plugin_Group_Invitation", "BUGAndANNs", "QQ群邀请统计插件", "1.1.7",
          repo="https://github.com/BUGAndANNs/astrbot_plugin_Group_Invitation")
class InviteQueryPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig = None):
        super().__init__(context)
        self.config = config or AstrBotConfig({"only_stat_valid": False, "allow_at_query": True, "show_inviter": True})
        logger.debug(f"[invite-plugin] 配置已注入/初始化: {dict(self.config or {})}")
        self.data_file = get_global_plugin_data_file(self.context)
        self.invite_data = self.load_data()
        # 群内展示名缓存，避免排行榜对每个邀请人重复调用协议端 API
        self._name_cache: dict[tuple[str, str], str] = {}
        # 持久昵称库：成员退群后群成员接口查不到，仍能从这里显示昵称
        self.nickname_cache: dict[str, str] = self.load_nickname_cache()
        # 最近通知事件环形缓冲（仅内存），用于 /邀请诊断 排查退群事件是否被捕获
        self._recent_notices: list[str] = []

    async def initialize(self):
        logger.debug(f"[invite] 配置已注入: {dict(self.config or {})}")
        logger.info(f"[invite] 数据文件: {self.data_file}，当前记录数: {len(self.invite_data)}")

    def load_data(self):
        # 新路径优先
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.error(f"加载邀请数据失败：{e}")
        # 一次性迁移旧版扁平文件到 plugin_data/<plugin_name>/ 下，不删除旧文件，便于回滚
        legacy = get_legacy_data_file(self.context)
        if os.path.exists(legacy):
            try:
                with open(legacy, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    with open(self.data_file, "w", encoding="utf-8") as f:
                        json.dump(data, f, ensure_ascii=False, indent=2, default=str)
                    logger.info(f"[invite] 已迁移旧版数据 {legacy} -> {self.data_file}（旧文件保留）")
                    return data
            except Exception as e:
                logger.error(f"迁移旧版邀请数据失败：{e}")
        return {}

    def save(self):
        try:
            with open(self.data_file, "w", encoding="utf-8") as f:
                json.dump(self.invite_data, f, ensure_ascii=False, indent=2, default=str)
        except Exception as e:
            logger.error(f"保存邀请数据失败：{e}")

    def get_nickname_cache_file(self):
        return os.path.join(os.path.dirname(self.data_file), 'nickname_cache.json')

    def load_nickname_cache(self):
        path = self.get_nickname_cache_file()
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return {str(k): str(v) for k, v in data.items() if str(v) and str(v) != str(k)}
            except Exception as e:
                logger.debug(f"[invite debug] 加载昵称库失败: {e}")
        return {}

    def save_nickname_cache(self):
        try:
            with open(self.get_nickname_cache_file(), "w", encoding="utf-8") as f:
                json.dump(self.nickname_cache, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.debug(f"[invite debug] 保存昵称库失败: {e}")

    def remember_name(self, user_id, name):
        """把任意来源得到的昵称写入持久昵称库（退群后仍可显示）。"""
        uid = str(user_id or "")
        if not uid or not name:
            return
        name = self._fix_mojibake(str(name).strip())
        if name and name != uid and self.nickname_cache.get(uid) != name:
            self.nickname_cache[uid] = name
            self.save_nickname_cache()

    def get_random_bgimg_path(self):
        """优先查新路径 plugin_data/<plugin_name>/invitecount_images/，兼容旧目录。"""
        folder = os.path.join(os.path.dirname(self.data_file), 'invitecount_images')
        candidates = [folder, get_legacy_bgimg_folder(self.context)]
        for path in candidates:
            if os.path.isdir(path):
                imgs = [f for f in os.listdir(path) if f.lower().endswith(('.png', '.jpg', '.jpeg', '.webp'))]
                if imgs:
                    return os.path.join(path, random.choice(imgs))
        try:
            os.makedirs(folder, exist_ok=True)
        except Exception:
            pass
        return None

    @staticmethod
    def _fix_mojibake(text: str) -> str:
        """修复 UTF-8 被按 Latin-1 解码造成的乱码昵称（如 Ã¥¥、&yýÿ）。"""
        markers = "ÃÂåæçèéêëìíîïðñòóôõöøùúûüýþÿ"
        if not any(ch in text for ch in markers):
            return text
        try:
            fixed = text.encode("latin-1").decode("utf-8")
            return fixed if fixed.strip() else text
        except (UnicodeEncodeError, UnicodeDecodeError):
            return text

    @staticmethod
    def _e(value) -> str:
        """HTML 转义，避免群昵称/备注里的尖括号破坏卡片渲染。"""
        return html_lib.escape("" if value is None else str(value), quote=True)

    def _extract_member_name(self, info) -> str | None:
        """从协议端返回的成员信息里取展示名：群名片 > 群昵称 > 备注 > 用户名。"""
        if not isinstance(info, dict):
            return None
        for key in ("card", "nickname", "remark", "displayname", "user_name", "name"):
            value = info.get(key)
            if value is None:
                continue
            value = str(value).strip()
            if value and value != "0":
                return self._fix_mojibake(value)
        return None

    async def _call_bot_api(self, event, action: str, **params):
        """通过事件绑定的平台 bot API 调用协议端（OneBot v11 / NapCat / Lagrange）。"""
        bot = getattr(event, "bot", None) if event is not None else None
        api = getattr(bot, "api", None)
        if api is None:
            return None
        try:
            result = await api.call_action(action, **params)
        except Exception as e:
            logger.debug(f"[invite debug] bot api {action} 调用失败: {e}")
            return None
        if isinstance(result, dict) and int(result.get("retcode", 0) or 0) != 0:
            return None
        if isinstance(result, dict) and "data" in result:
            result = result.get("data")
        elif hasattr(result, "data"):
            result = getattr(result, "data")
        return result

    async def fetch_member_name(self, event, group_id, user_id) -> str | None:
        """多路径获取群内展示名，成功结果写入内存缓存。"""
        if not user_id:
            return None
        uid = str(user_id)
        cache_key = (str(group_id or ""), uid)
        if cache_key in self._name_cache:
            return self._name_cache[cache_key]
        # 0) 持久昵称库优先（成员已退群时唯一可靠来源）
        if uid in self.nickname_cache:
            self._name_cache[cache_key] = self.nickname_cache[uid]
            return self.nickname_cache[uid]
        name = None

        # 1) OneBot v11 / NapCat / Lagrange：优先用事件上的 bot API
        info = await self._call_bot_api(event, "get_group_member_info", group_id=group_id, user_id=uid)
        name = self._extract_member_name(info)

        # 2) 单成员接口拿不到时用群成员列表兜底
        if not name:
            members = await self._call_bot_api(event, "get_group_member_list", group_id=group_id)
            if isinstance(members, dict):
                members = members.get("data", members)
            if isinstance(members, list):
                for member in members:
                    if isinstance(member, dict) and str(member.get("user_id")) == uid:
                        name = self._extract_member_name(member)
                        break

        # 3) 已退群成员：用陌生人资料接口取 QQ 昵称（OneBot v11 / NapCat 支持）
        if not name:
            info = await self._call_bot_api(event, "get_stranger_info", user_id=uid)
            name = self._extract_member_name(info)
            if name:
                logger.debug(f"[invite debug] 陌生人接口命中: {uid} -> {name}")

        # 4) 少数 AstrBot 版本/适配器在 Context 上提供了成员接口
        if not name:
            for method in ("get_group_member_info", "get_group_member_list"):
                fn = getattr(self.context, method, None)
                if fn is None:
                    continue
                try:
                    result = await fn(group_id, uid) if method.endswith("info") else await fn(group_id)
                    if isinstance(result, dict) and "data" in result:
                        result = result["data"]
                    if isinstance(result, dict):
                        name = self._extract_member_name(result)
                    elif isinstance(result, list):
                        for member in result:
                            if isinstance(member, dict) and str(member.get("user_id")) == uid:
                                name = self._extract_member_name(member)
                                break
                except Exception as e:
                    logger.debug(f"[invite debug] context.{method} 不可用: {e}")
                if name:
                    break

        # 5) 事件自带 sender 信息兜底（必须确认 sender 就是被查询的人，避免张冠李戴）
        if not name and event is not None:
            sender = getattr(getattr(event, "message_obj", None), "sender", None)
            sender_id = str(sender.get("user_id") or "") if isinstance(sender, dict) else str(getattr(sender, "user_id", "") or "")
            if sender_id == uid:
                if isinstance(sender, dict):
                    name = self._extract_member_name(sender)
                else:
                    for key in ("card", "nickname", "remark"):
                        value = getattr(sender, key, None)
                        if value:
                            name = self._fix_mojibake(str(value).strip())
                            break

        if name:
            self._name_cache[cache_key] = name
            self.remember_name(uid, name)
        logger.debug(f"[invite debug] 解析昵称 uid={uid} -> {name or '(未获取到)'}")
        return name

    async def try_get_nickname(self, group_id, user_id, event=None):
        """获取群内展示名；所有渠道失败时回退 QQ 号。"""
        return await self.fetch_member_name(event, group_id, user_id) or str(user_id)

    async def safe_get_member_name_by_list(self, event, group_id, user_id):
        """兼容旧调用点：统一走多路径昵称解析。"""
        return await self.try_get_nickname(group_id, user_id, event)

    def _iter_all_buckets(self) -> list[dict]:
        """遍历所有作用域数据桶；兼容旧版扁平结构。"""
        if not isinstance(self.invite_data, dict):
            return []
        buckets = [v for k, v in self.invite_data.items() if isinstance(k, str) and ":" in k and isinstance(v, dict)]
        if not buckets:
            buckets.append(self.invite_data)
        return buckets

    def _mark_member_leave(self, user_id: str, leave_label: str, time: str) -> int:
        """跨所有作用域桶标记某成员离群，返回标记的记录数。"""
        marked = 0
        for bucket in self._iter_all_buckets():
            record = bucket.get(str(user_id))
            if isinstance(record, dict):
                record["leave_type"] = leave_label
                record["leave_time"] = time
                marked += 1
        return marked

    async def sync_all_group_members(self, event, group_id):
        """拉取当前群成员列表，刷新所有作用域桶中已记录用户的昵称。"""
        if not group_id:
            return
        members = await self._call_bot_api(event, "get_group_member_list", group_id=group_id)
        if isinstance(members, dict):
            members = members.get("data", members)
        if not isinstance(members, list):
            return
        name_map = {}
        for member in members:
            if not isinstance(member, dict):
                continue
            uid = str(member.get("user_id") or "")
            name = self._extract_member_name(member)
            if uid and name:
                name_map[uid] = name
                self._name_cache[(str(group_id), uid)] = name
                # 记入持久昵称库：这些人日后退群，排行依然显示昵称
                self.remember_name(uid, name)
        if not name_map:
            return
        updated = 0
        for bucket in self._iter_all_buckets():
            for uid, record in bucket.items():
                if isinstance(record, dict) and uid in name_map and record.get("nickname") != name_map[uid]:
                    record["nickname"] = name_map[uid]
                    updated += 1
        if updated:
            self.save()
            logger.debug(f"[invite debug] 已同步 {updated} 条群昵称")

    def _ctx_id_for(self, event: AstrMessageEvent, group_id: str | None, user_id: str | None) -> str:
        """根据 storage_scope 生成上下文 ID。
        - global:  platform:GLOBAL
        - group:   platform:G:<group_id>
        - user:    platform:U:<user_id>
        注意：事件通知里没有 sender 的语义，这里以被记录用户 user_id 作为 user 作用域的锚点。
        """
        try:
            scope = str(self.config.get("storage_scope", "global")).lower()
        except Exception:
            scope = "global"
        platform = event.get_platform_name() if hasattr(event, "get_platform_name") else "default"
        if scope == "group":
            key = str(group_id or "default")
            return f"{platform}:G:{key}"
        if scope == "user":
            key = str(user_id or (event.get_sender_id() if hasattr(event, "get_sender_id") else "default"))
            return f"{platform}:U:{key}"
        return f"{platform}:GLOBAL"

    def _get_bucket_by_ctx(self, ctx_id: str) -> dict:
        return self.invite_data.setdefault(ctx_id, {}) if isinstance(self.invite_data, dict) else {}

    def _is_group_admin(self, event: AstrMessageEvent) -> bool:
        """检查是否为群管理员"""
        # 优先用 AstrBot 封装判定
        try:
            if event.is_admin():
                return True
        except Exception:
            pass
        # 兼容 OneBot v11：从 raw_message.sender.role 读取
        try:
            raw = event.message_obj.raw_message
            if isinstance(raw, dict):
                sender = raw.get("sender", {}) or {}
                role = str(sender.get("role", "")).lower()
                if role in {"owner", "admin"}:
                    return True
        except Exception:
            pass
        return False

    def _get_ctx_id(self, event: AstrMessageEvent) -> str:
        """根据配置的作用域返回上下文ID"""
        try:
            scope = (self.config.get("storage_scope") or "global").lower()
            platform = event.get_platform_name() if hasattr(event, "get_platform_name") else "default"
            if scope == "global":
                return f"{platform}:GLOBAL"
            if scope == "user":
                key = event.get_sender_id()
                return f"{platform}:U:{key}"
            # default group
            key = event.get_group_id() or event.get_session_id() or "default"
            return f"{platform}:G:{key}"
        except Exception:
            return "default"

    def _get_group_ctx_bucket(self, event: AstrMessageEvent) -> dict:
        """获取当前群维度的数据桶（用于管理员重置），不受 storage_scope 影响"""
        try:
            platform = event.get_platform_name() if hasattr(event, "get_platform_name") else "default"
            gid = event.get_group_id() or event.get_session_id() or "default"
            ctx_id = f"{platform}:G:{gid}"
            # 如果数据结构是嵌套的，返回对应bucket；否则返回整个invite_data
            if isinstance(self.invite_data.get(ctx_id), dict):
                return self.invite_data[ctx_id]
            # 兼容旧数据结构（扁平）
            return self.invite_data
        except Exception:
            return self.invite_data

    def _theme_background_css(self) -> str:
        """按配置返回渐变背景 CSS。"""
        themes = {
            "aurora": "linear-gradient(135deg,#667eea 0%,#764ba2 52%,#f093fb 100%)",
            "ocean": "linear-gradient(135deg,#2193b0 0%,#6dd5ed 100%)",
            "sunset": "linear-gradient(135deg,#ff7e5f 0%,#feb47b 100%)",
            "forest": "linear-gradient(135deg,#11998e 0%,#38ef7d 100%)",
            "classic": "linear-gradient(120deg,#fdf6ee 0%,#dbe9fa 100%)",
        }
        try:
            theme = str(self.config.get("card_theme", "aurora") or "aurora").strip().lower()
        except Exception:
            theme = "aurora"
        return f"background:{themes.get(theme, themes['aurora'])};"

    def get_background_css(self) -> str:
        """优先使用自定义背景图（base64 data URI），否则使用渐变主题。

        用 data URI 而不是 file:// 路径：无头浏览器沙箱里 file:// 经常加载失败，
        失败后整张图就变成白底；data URI 也不受中文/空格路径影响。
        """
        path = self.get_random_bgimg_path()
        if path:
            try:
                with open(path, "rb") as f:
                    raw = f.read()
                mime = mimetypes.guess_type(path)[0] or "image/png"
                uri = f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
                return (
                    f"background-image:url('{uri}');"
                    "background-size:cover;"
                    "background-repeat:no-repeat;"
                    "background-position:center center;"
                )
            except Exception as e:
                logger.debug(f'[invite debug] 背景图读取失败，回退渐变: {e}')
        return self._theme_background_css()

    async def try_render_html(self, event, html_body, data, fallback_text):
        """尝试用 AstrBot 图片渲染接口(html_render)输出，失败则返回文本。"""
        if not self.config.get("enable_image_render", False):
            yield event.plain_result(fallback_text)
            return
        bg_css = self.get_background_css()
        frame_css = (
            bg_css
            + "min-width:410px;max-width:560px;min-height:230px;"
            "box-sizing:border-box;border-radius:20px;"
            "box-shadow:0 6px 28px #1b2a4a33;"
            "overflow:hidden;padding:0;"
        )
        html_body = html_body.replace("background:__BG__;", frame_css)
        # 页面底色与卡片一致，避免截图四周出现白边
        html_body = (
            "<style>html,body{margin:0;padding:0;"
            'font-family:"Microsoft YaHei","PingFang SC","Noto Sans CJK SC",sans-serif;'
            f"{bg_css}}}</style>\n{html_body}"
        )
        try:
            url = await self.html_render(html_body, data, return_url=True)
            yield event.image_result(url)
        except Exception as e:
            logger.debug(f'[invite debug] 图片渲染失败: {e}')
            yield event.plain_result(fallback_text)

    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def handle_group_event(self, event: AstrMessageEvent):
        data = getattr(event.message_obj, 'raw_message', {})
        logger.debug(f"[invite debug] 收到群事件: {data}")
        if not isinstance(data, dict):
            logger.debug("[invite debug] 原始事件不是 dict，跳过")
            return

        # 每条群消息都顺手记下发送者昵称，日积月累形成昵称库。
        # 这样邀请人日后退群、协议端又查不到资料时，排行依然能显示名字。
        try:
            sender = data.get('sender')
            if isinstance(sender, dict):
                sid = str(sender.get('user_id') or '')
                sname = self._extract_member_name(sender)
                if sid and sname:
                    self.remember_name(sid, sname)
            sender_id = str(event.get_sender_id()) if hasattr(event, 'get_sender_id') else ''
            if sender_id and hasattr(event, 'get_sender_name'):
                try:
                    self.remember_name(sender_id, event.get_sender_name())
                except Exception:
                    pass
        except Exception as e:
            logger.debug(f"[invite debug] 记录发送者昵称失败: {e}")

        # 兼容多协议字段名（OneBot v11/v12、Napcat、Lagrange等）
        post_type = data.get('post_type') or data.get('type') or data.get('notice_type')
        raw_notice = data.get('notice_type') or data.get('event') or data.get('detail_type')
        sub_type = data.get('sub_type') or data.get('subEvent') or data.get('extra_type')

        # ID 归一化
        group_id = (
            data.get('group_id')
            or data.get('chat_id')
            or data.get('group')
            or data.get('groupId')
            or ''
        )
        user_id = (
            data.get('user_id')
            or data.get('target_id')
            or data.get('member_id')
            or data.get('userId')
            or data.get('member')
            or ''
        )
        operator_id = (
            data.get('operator_id')
            or data.get('inviter_id')
            or data.get('operator_user_id')
            or data.get('operatorUid')
            or data.get('inviter')
            or ''
        )

        group_id = str(group_id) if group_id is not None else ''
        user_id = str(user_id) if user_id is not None else ''
        operator_id = str(operator_id) if operator_id is not None else ''

        # 统一 notice_type 语义（放宽别名，覆盖 OneBot v11/v12、NapCat、Lagrange、QQ 官方）
        notice_type = str(raw_notice or "").lower()
        alias_increase = {"group_increase", "member_increase", "group_member_increase",
                          "group_member_increase_event", "group_join", "member_join", "group_add", "increase"}
        alias_decrease = {"group_decrease", "member_decrease", "group_member_decrease",
                          "group_member_decrease_event", "group_leave", "member_leave", "group_remove", "decrease"}
        if notice_type in alias_increase:
            notice_type = "group_increase"
        elif notice_type in alias_decrease:
            notice_type = "group_decrease"

        # 子类型归一化（统一小写）
        sub_type = str(sub_type or "").lower()
        if sub_type in {"join", "approve", "increase", "pass", "add", "active"}:
            sub_type = "approve"  # 主动加群/管理员同意
        elif sub_type in {"invite", "invited"}:
            sub_type = "invite"
        elif sub_type in {"leave", "quit", "exit", "withdraw", "self_quit", "left"}:
            sub_type = "leave"
        elif sub_type in {"kick", "kick_me", "ban", "remove", "kicked"}:
            sub_type = "kick"
        # 关键修复：退群事件若子类型未识别（空值/新协议值），默认按"自己退群"处理，
        # 否则会落入 else 分支什么都不做，导致退群仍算有效邀请。
        if notice_type == "group_decrease" and sub_type not in {"leave", "kick"}:
            logger.debug(f"[invite debug] 未识别减少子类型 {sub_type!r}，按自己退群处理")
            sub_type = "leave"

        logger.debug(
            f"[invite debug] 归一化: post_type={post_type}, notice_type={notice_type}, sub_type={sub_type}, "
            f"group_id={group_id}, user_id={user_id}, operator_id={operator_id}"
        )
        # 记录最近通知事件用于诊断（仅保留最近 12 条）
        try:
            if notice_type in {"group_increase", "group_decrease"}:
                self._recent_notices.append(
                    f"{datetime.now().strftime('%H:%M:%S')} {notice_type}/{sub_type} "
                    f"uid={user_id} op={operator_id} gid={group_id}"
                )
                self._recent_notices = self._recent_notices[-12:]
        except Exception:
            pass

        time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

        # 关键修复：不再强依赖 post_type == "notice"。
        # 部分协议端/事件里 post_type 缺失或为别名，只要识别出入群/退群就处理。
        if group_id and (notice_type in {"group_increase", "group_decrease"} or
                         post_type in {"notice", "group_notice"}):
            if notice_type == "group_increase":
                # 新成员进群
                try:
                    member_name = await self.try_get_nickname(group_id, user_id, event)
                except Exception as e:
                    logger.debug(f"[invite debug] 获取成员名异常: {e}")
                    member_name = user_id
                # 依据作用域选择数据桶
                ctx_id = self._ctx_id_for(event, group_id, user_id)
                bucket = self._get_bucket_by_ctx(ctx_id)
                if sub_type == "invite" and operator_id:
                    try:
                        operator_name = await self.try_get_nickname(group_id, operator_id, event)
                    except Exception as e:
                        logger.debug(f"[invite debug] 获取邀请人名异常: {e}")
                        operator_name = operator_id
                    bucket[str(user_id)] = {
                        "nickname": member_name,
                        "inviter": str(operator_id),
                        "inviter_name": operator_name,
                        "join_type": "邀请",
                        "join_time": time,
                        "leave_type": None,
                        "leave_time": None
                    }
                    logger.info(f"[invite debug] 邀请入群已记: user_id={user_id}, inviter={operator_id}")
                    self.save()
                else:
                    # 无 operator 视为主动或未识别，记为主动
                    bucket[str(user_id)] = {
                        "nickname": member_name,
                        "inviter": None,
                        "inviter_name": None,
                        "join_type": "主动",
                        "join_time": time,
                        "leave_type": None,
                        "leave_time": None
                    }
                    logger.info(f"[invite debug] 主动/未知方式入群已记: user_id={user_id}, sub_type={sub_type}")
                    self.save()
            elif notice_type == "group_decrease":
                # 成员退群/被踢：跨所有作用域桶查找并标记，避免作用域切换后记录遗漏
                leave_label = "自己退群" if sub_type == "leave" else f"被踢({operator_id})"
                marked = self._mark_member_leave(str(user_id), leave_label, time)
                if marked:
                    logger.info(f"[invite debug] 成员离群已标记: user_id={user_id}, {leave_label}, 共 {marked} 处")
                    self.save()
                else:
                    logger.debug(f"[invite debug] 退群用户未在记录中: user_id={user_id}（可能入群时未记录）")
        else:
            logger.debug(
                f"[invite debug] 非 notice 或缺少 group_id，post_type={post_type}, group_id={group_id}"
            )

    # ==== 查询统计命令 ====
    @filter.command("邀请查询")
    async def cmd_invite_query(self, event: AstrMessageEvent, qq: str = ""):
        user_id = None
        group_id = None
        if hasattr(event, 'get_group_id'):
            group_id = getattr(event, 'get_group_id', lambda: None)() or None
        if not group_id:
            raw = getattr(event.message_obj, 'raw_message', {})
            group_id = str(raw.get('group_id', None)) if raw else None
        await self.sync_all_group_members(event, group_id)
        from astrbot.api.message_components import At
        for seg in getattr(event.message_obj, "message", []):
            if isinstance(seg, At):
                user_id = str(seg.qq)
                break
            if getattr(seg, 'type', None) == 'at':
                data = getattr(seg, 'data', {})
                user_id = str(data.get('qq', '')) or str(getattr(seg, 'qq', ''))
                break
        if not user_id:
            arg_qq = qq.strip()
            if not arg_qq:
                args = (event.message_str or '').strip().split()
                if len(args) >= 2 and args[1].isdigit():
                    arg_qq = args[1]
            if arg_qq and arg_qq.isdigit():
                user_id = arg_qq
            else:
                user_id = event.get_sender_id()
        # 依据作用域选择数据桶
        ctx_id = self._ctx_id_for(event, group_id, user_id)
        bucket = self._get_bucket_by_ctx(ctx_id)
        member = bucket.get(str(user_id))
        created = False
        name = await self.try_get_nickname(group_id, user_id, event)
        if not member:
            member = {
                "nickname": name if name else user_id,
                "inviter": None,
                "inviter_name": None,
                "join_type": None,
                "join_time": None,
                "leave_type": None,
                "leave_time": None
            }
            bucket[str(user_id)] = member
            self.save()
            created = True
        # 始终刷新本地nickname缓存
        bucket[str(user_id)]["nickname"] = name if name else user_id
        self.save()
        inviter = member.get("inviter")
        inviter_name = None
        if self.config.get("show_inviter", True) and inviter:
            inviter_name = await self.safe_get_member_name_by_list(event, group_id, inviter)
        inviter_display = "自己/主动进群"
        if inviter and inviter_name:
            inviter_display = f"{inviter_name} ({inviter})"
        elif inviter:
            inviter_display = f"{inviter}"
        join_type = member.get("join_type") or "-"
        join_time = member.get("join_time") or "-"
        leave_type = member.get("leave_type")
        leave_time = member.get("leave_time")
        now = datetime.now()
        days_ago = "-"
        if join_time:
            try:
                join_dt = datetime.strptime(join_time, '%Y-%m-%d %H:%M:%S')
                days_ago = f"{(now - join_dt).days}天前({join_dt.strftime('%Y-%m-%d')})"
            except Exception:
                days_ago = join_time
        all_invited = [(u, v) for u, v in bucket.items() if isinstance(v, dict) and v.get("inviter") == str(user_id)]
        if self.config.get("only_stat_valid", False):
            invited = [item for item in all_invited if not item[1].get("leave_type")]
        else:
            invited = all_invited
        total_invite = len(all_invited)
        # 修正被踢人数和自己退群人数统计
        kicked = 0
        leave = 0
        for _, v in all_invited:
            lt = v.get("leave_type") or ""
            if lt.startswith("被踢"):
                kicked += 1
            elif lt == "自己退群":
                leave += 1
        valid_invite = len([item for item in all_invited if not item[1].get("leave_type")])
        logger.debug(
            f"[invite debug] 统计: user_id={user_id}, total={total_invite}, valid={valid_invite}, "
            f"kicked={kicked}, leave={leave}, only_stat_valid={self.config.get('only_stat_valid', False)}"
        )
        msg = f"====邀请统计====\n\n"
        msg += f"●被查用户：{name}\n"
        msg += f"●用户QQ：{user_id}\n"
        msg += f"●邀请人：{inviter_display}\n"
        msg += f"●进群方式：{join_type}\n"
        msg += f"●进群时间：{days_ago}\n"
        msg += f"●累计邀请：{total_invite} 人\n"
        msg += f"●被踢人数：{kicked} 人\n"
        msg += f"●自己退群：{leave} 人\n"
        msg += f"●有效邀请：{valid_invite} 人\n"
        msg += f"=================\n\n"
        msg += datetime.now().strftime('%Y/%m/%d %H:%M:%S')
        if created:
            msg = "【提示】该用户暂无数据，已帮你新建统计模板！\n" + msg
        # 新美观卡片布局
        html_body = f"""
<div style='background:__BG__;'>
  <div style='background:rgba(255,255,255,0.74);backdrop-filter: blur(7.2px);margin:18px 18px 14px 18px;padding:22px 22px 10px 20px;border-radius:15px;box-shadow:0 1.5px 8.5px #58ace266;'>
    <div style='display:flex;align-items:flex-end;justify-content:space-between;'>
      <div style='font-weight:800;font-size:1.47rem;color:#395db6;text-shadow:0 2px 10px #f4f8ff;margin-bottom:2px;letter-spacing:2px'>邀请统计</div>
      <div style='font-size:0.97rem;color:#888'>{datetime.now().strftime('%Y/%m/%d %H:%M:%S')}</div>
    </div>
    <hr style='border:none;border-top:1.3px solid #dbe7fe;margin:7.5px 0 13px 0'>
    <table style='width:100%;font-size:1.01rem;line-height:2.18em;color:#333;'>
        <tr><td style='color:#888;width:75px'>被查用户</td><td style='font-weight:bold'>{self._e(name)}</td></tr>
        <tr><td style='color:#888;'>用户QQ</td><td>{self._e(user_id)}</td></tr>
        <tr><td style='color:#888;'>邀请人</td><td>{self._e(inviter_display)}</td></tr>
        <tr><td style='color:#888;'>进群方式</td><td>{self._e(join_type)}</td></tr>
        <tr><td style='color:#888;'>进群时间</td><td>{self._e(days_ago)}</td></tr>
        <tr><td style='color:#888;'>累计邀请</td><td>{total_invite} 人</td></tr>
        <tr><td style='color:#888;'>被踢人数</td><td>{kicked} 人</td></tr>
        <tr><td style='color:#888;'>自己退群</td><td>{leave} 人</td></tr>
        <tr><td style='color:#de5d62;'>有效邀请</td><td><b>{valid_invite} 人</b></td></tr>
    </table>
  </div>
</div>
"""
        async for result in self.try_render_html(event, html_body, {}, msg):
            yield result

    @filter.command("我的邀请")
    async def cmd_my_invite(self, event: AstrMessageEvent):
        """查询自己的邀请数据（不改写事件消息，避免影响后续处理器）"""
        user_id = str(event.get_sender_id())
        async for r in self.cmd_invite_query(event, qq=user_id):
            yield r

    @filter.command("邀请排行")
    async def cmd_invite_rank(self, event: AstrMessageEvent, mode: str = ""):
        """排行模式说明:
        /邀请排行         # 有效邀请排行（全量）
        /邀请排行 总      # 总邀请排行
        /邀请排行 差      # 无效邀请排行
        /邀请排行 周      # 最近7天新邀请有效人数排行
        /邀请排行 月      # 最近30天新邀请有效人数排行
        /邀请排行 帮助    # 帮助
        """
        text = "====邀请排行====\n"
        args = (event.message_str or '').strip().split()
        if len(args) >= 2:
            mode = args[1].strip()
        if mode in {"help", "帮助", "h", "?"}:
            text += (
                "/邀请排行              —— 全量有效邀请排行\n"
                "/邀请排行 总（或 总人数）—— 总邀请排行\n"
                "/邀请排行 差（或 无效人数）—— 无效邀请排行\n"
                "/邀请排行 周            —— 最近7天邀请排行\n"
                "/邀请排行 月            —— 最近30天邀请排行\n"
                "/邀请排行 帮助         —— 显示本帮助\n"
            )
            yield event.plain_result(text)
            return
        # 统计范围选择
        now = datetime.now()
        cutoff = None
        period_display = "全量"
        if mode in {"周","week"}:
            cutoff = now - timedelta(days=7)
            period_display = "最近7天"
        elif mode in {"月","month"}:
            cutoff = now - timedelta(days=30)
            period_display = "最近30天"
        # 依据作用域选择数据桶（需要提供当前群ID，避免 group 模式落入 default 桶）
        sender_uid = event.get_sender_id() if hasattr(event, 'get_sender_id') else None
        curr_group_id = None
        if hasattr(event, 'get_group_id'):
            try:
                curr_group_id = getattr(event, 'get_group_id', lambda: None)() or None
            except Exception:
                curr_group_id = None
        if not curr_group_id:
            raw = getattr(event.message_obj, 'raw_message', {})
            curr_group_id = str(raw.get('group_id', None)) if raw else None
        ctx_id_rank = self._ctx_id_for(event, group_id=curr_group_id, user_id=sender_uid)
        bucket_rank = self._get_bucket_by_ctx(ctx_id_rank)
        # 排行前先同步群名片，避免只显示 QQ 号
        await self.sync_all_group_members(event, curr_group_id)

        # 汇总数据生成（当前作用域桶）
        count_map = {}  # inviter: [有效, 总, 无效]
        inviter_name_map = {}
        for v in bucket_rank.values():
            inviter = v.get("inviter")
            # 历史记录里保存过邀请人昵称时先拿出来兜底（邀请人自己通常不在当前桶里）
            if inviter and v.get("inviter_name") and not inviter_name_map.get(inviter):
                inviter_name_map[inviter] = v["inviter_name"]
            join_time_str = v.get("join_time")
            # 判断是否在时间窗口内
            in_time = True
            if cutoff and join_time_str:
                try:
                    join_dt = datetime.strptime(join_time_str, '%Y-%m-%d %H:%M:%S')
                    in_time = join_dt >= cutoff
                except Exception:
                    in_time = False
            if not inviter or (cutoff and not in_time):
                continue
            is_invalid = (v.get("leave_type") is not None)
            if inviter not in count_map:
                count_map[inviter] = [0, 0, 0]  # 有效, 总, 无效
            count_map[inviter][1] += 1  # 总
            if not is_invalid:
                count_map[inviter][0] += 1  # 有效
            else:
                count_map[inviter][2] += 1  # 无效
            if inviter not in inviter_name_map or not inviter_name_map[inviter]:
                inviter_record = bucket_rank.get(inviter, {})
                inviter_name_map[inviter] = (
                    inviter_record.get("nickname")
                    or inviter_record.get("inviter_name")
                    or inviter
                )
        # 排序模式
        display_mode = "有效邀请"
        if mode in {"总", "全部", "all", "人数", "总人数"}:
            sort_key = 1  # 总
            display_mode = "总邀请"
        elif mode in {"差", "失效", "无效", "无效人数"}:
            sort_key = 2  # 无效
            display_mode = "无效邀请"
        else:
            sort_key = 0  # 有效
            display_mode = f"{period_display}{display_mode}"
        sorted_list = sorted(count_map.items(), key=lambda x: -x[1][sort_key])
        # 排行前刷新 TOP10 邀请人的实时群名片；拿不到时使用缓存，最后才回退 QQ 号
        name_changed = False
        for uid, _ in sorted_list[:10]:
            fresh_name = await self.try_get_nickname(curr_group_id, uid, event)
            if fresh_name and fresh_name != uid:
                inviter_name_map[uid] = fresh_name
                for bucket in self._iter_all_buckets():
                    for record in bucket.values():
                        if isinstance(record, dict) and str(record.get("inviter")) == str(uid):
                            record["inviter_name"] = fresh_name
                            name_changed = True
        if name_changed:
            self.save()
        text += f"({display_mode}排行，前10)\n"
        for idx, (uid, tpl) in enumerate(sorted_list[:10], 1):
            name = inviter_name_map.get(uid, uid)
            text += (
                f"{idx}. {name}({uid}) | 有效:{tpl[0]} 总:{tpl[1]} 无效:{tpl[2]}\n"
            )
        if not sorted_list:
            text += "无邀请记录\n"
        # HTML榜模板
        rows_html = "".join(
            f"<tr>"
            f"<td style='font-weight:bold;font-size:1.08em;color:{'#f5ad2e' if idx==1 else ('#bebebe' if idx==2 else ('#e3925d' if idx==3 else '#30b88d'))};'>{idx}.</td>"
            f"<td style='font-weight:bold;color:#204891'>{self._e(inviter_name_map.get(uid,uid))}</td>"
            f"<td style='color:#988;font-size:0.92em'>({self._e(uid)})</td>"
            f"<td style='padding-left:10px;color:#319c5b'>有效:{tpl[0]}</td>"
            f"<td style='color:#356bb6'>总:{tpl[1]}</td>"
            f"<td style='color:#b85d36'>无效:{tpl[2]}</td>"
            f"</tr>"
            for idx, (uid, tpl) in enumerate(sorted_list[:10], 1)
        )
        html_body = f"""
<div style='background:__BG__;'>
  <div style='background:rgba(255,255,255,0.72);backdrop-filter: blur(6.6px);margin:14px 17px 17px 17px;padding:17px 18px 16px 17px;border-radius:15px;'>
    <div style='font-weight:800;font-size:1.32rem;color:#30b88d;letter-spacing:1.5px;margin-bottom:2.7px;text-shadow:0 2px 12px #eaffeeab;'>🎉 邀请排行榜 TOP10</div>
    <hr style='border:none;border-top:1.1px solid #c6efe2;margin:6.5px 0 12px 0'>
    <table style='width:100%;font-size:1.05rem;line-height:1.9em;'>
    {rows_html if rows_html else "<tr><td colspan='6' style='color:#bbb'>暂无邀请记录</td></tr>"}
    </table>
    <div style='color:#999;font-size:0.91rem;text-align:right;margin-top:7.5px;'>
        {datetime.now().strftime('%Y/%m/%d %H:%M:%S')}</div>
  </div>
</div>
"""
        async for result in self.try_render_html(event, html_body, {}, text):
            yield result

    @filter.command("邀请修复昵称")
    async def cmd_fix_nicknames(self, event: AstrMessageEvent):
        """强制刷新邀请榜里仍显示为 QQ 号的昵称（管理员可用）"""
        if not self._is_group_admin(event):
            yield event.plain_result("仅群管理员可执行此操作")
            return
        gid = None
        if hasattr(event, 'get_group_id'):
            try:
                gid = event.get_group_id() or None
            except Exception:
                gid = None
        if not gid:
            raw = getattr(event.message_obj, 'raw_message', {})
            gid = str(raw.get('group_id', None)) if raw else None

        # 先同步当前群成员（覆盖仍在群里的人）
        await self.sync_all_group_members(event, gid)

        # 收集所有邀请人 ID，逐个强制解析（含陌生人接口，覆盖已退群的人）
        inviter_ids = set()
        for bucket in self._iter_all_buckets():
            for record in bucket.values():
                if isinstance(record, dict) and record.get("inviter"):
                    inviter_ids.add(str(record["inviter"]))
        fixed = 0
        failed = 0
        for uid in inviter_ids:
            # 强制重查：跳过内存缓存
            self._name_cache.pop((str(gid or ""), uid), None)
            self.nickname_cache.pop(uid, None)
            name = await self.fetch_member_name(event, gid, uid)
            if name and name != uid:
                for bucket in self._iter_all_buckets():
                    for record in bucket.values():
                        if isinstance(record, dict) and str(record.get("inviter")) == uid:
                            record["inviter_name"] = name
                            if record.get("nickname") == uid:
                                record["nickname"] = name
                fixed += 1
            else:
                failed += 1
        self.save()
        yield event.plain_result(
            f"昵称修复完成：成功 {fixed} 人，仍显示 QQ 号 {failed} 人。\n"
            "若仍失败，说明协议端也取不到资料（如已注销/非好友），可手动检查日志。"
        )

    @filter.command("邀请设昵称")
    async def cmd_set_nickname(self, event: AstrMessageEvent, 目标: str = "", 昵称: str = ""):
        """管理员手动给 QQ 号绑定昵称，立即写入昵称库并回写所有邀请记录"""
        if not self._is_group_admin(event):
            yield event.plain_result("仅群管理员可执行此操作")
            return
        uid = ''.join(ch for ch in str(目标) if ch.isdigit())
        name = str(昵称 or '').strip()
        if not uid or not name:
            yield event.plain_result("用法：/邀请设昵称 QQ号 昵称\n例：/邀请设昵称 2083356927 张三")
            return
        # 写入持久昵称库与内存缓存
        self.nickname_cache[uid] = name
        self.save_nickname_cache()
        gid = None
        if hasattr(event, 'get_group_id'):
            try:
                gid = event.get_group_id() or None
            except Exception:
                gid = None
        self._name_cache[(str(gid or ""), uid)] = name
        # 回写所有记录
        updated = 0
        for bucket in self._iter_all_buckets():
            for record in bucket.values():
                if not isinstance(record, dict):
                    continue
                if str(record.get("inviter")) == uid:
                    record["inviter_name"] = name
                    updated += 1
                if str(record.get("nickname")) == uid:
                    record["nickname"] = name
                    updated += 1
        self.save()
        yield event.plain_result(f"已绑定 {uid} → {name}，回写 {updated} 处记录。排行中会立即显示昵称。")

    @filter.command("邀请诊断")
    async def cmd_diagnose(self, event: AstrMessageEvent, 目标: str = ""):
        """查看昵称解析链路的原始返回，用于排查为何只显示 QQ 号"""
        uid = ''.join(ch for ch in str(目标) if ch.isdigit()) or str(event.get_sender_id())
        gid = None
        if hasattr(event, 'get_group_id'):
            try:
                gid = event.get_group_id() or None
            except Exception:
                gid = None
        lines = [
            "====邀请昵称诊断====",
            f"目标QQ: {uid}",
            f"群号: {gid}",
            f"平台: {event.get_platform_name() if hasattr(event, 'get_platform_name') else '?'}",
            f"事件类: {type(event).__name__}",
            f"event.bot: {'有' if getattr(event, 'bot', None) is not None else '无'}",
            f"bot.api: {'有' if getattr(getattr(event, 'bot', None), 'api', None) is not None else '无'}",
            f"昵称库命中: {self.nickname_cache.get(uid, '无')}",
        ]
        for action, params in (
            ("get_group_member_info", {"group_id": gid, "user_id": uid}),
            ("get_stranger_info", {"user_id": uid}),
        ):
            try:
                raw = await self._call_bot_api(event, action, **params)
                lines.append(f"{action}: {str(raw)[:300]}")
            except Exception as e:
                lines.append(f"{action}: 异常 {e}")
        lines.append("若接口返回空/QQ号，说明协议端也取不到资料，请用 /邀请设昵称 手动绑定。")
        lines.append("——最近群通知事件（看退群是否被捕获）——")
        if self._recent_notices:
            lines.extend(self._recent_notices[-8:])
        else:
            lines.append("暂无。让某人退群后再执行本命令查看。")
        yield event.plain_result("\n".join(lines))

    @filter.command("邀请标记退群")
    async def cmd_mark_leave(self, event: AstrMessageEvent, 目标: str = ""):
        """管理员手动把某成员标记为已退群，使其不计入有效邀请"""
        if not self._is_group_admin(event):
            yield event.plain_result("仅群管理员可执行此操作")
            return
        uid = ''.join(ch for ch in str(目标) if ch.isdigit())
        if not uid:
            yield event.plain_result("用法：/邀请标记退群 QQ号")
            return
        marked = self._mark_member_leave(uid, "手动标记退群", datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        if marked:
            self.save()
            yield event.plain_result(f"已将 {uid} 标记为退群（{marked} 处记录），不再计入有效邀请。")
        else:
            yield event.plain_result(f"未找到 {uid} 的邀请记录（可能入群时未被记录）。")

    @filter.command("邀请奖励")
    async def cmd_invite_reward(self, event: AstrMessageEvent):
        msg = self.config.get("reward_message", "暂无奖励内容\n请联系管理员在WebUI配置奖励说明")
        # 提前处理html内容中的换行
        msg_html = msg.replace("\n", "<br>")
        html_body = f"""
<div style='background:__BG__;'>
  <div style='background:rgba(255,255,255,0.80);backdrop-filter: blur(5.5px);margin:17px 23px 18px 18px;padding:16px 17px 15px 19px;border-radius:14px;'>
    <div style='text-align:center;font-weight:bold;color:#f49a1e;font-size:1.38rem;letter-spacing:2px;text-shadow:0 3px 22px #ffe6bf91;'>🎁邀请奖励</div>
    <hr style='border:none;border-top:1px solid #fae5be;margin:9.5px 0 13px 0'>
    <div style='font-size:1.07rem;color:#8d5a19;padding:6px 3px 10px 3px;'>{msg_html}</div>
    <div style='text-align:right;font-size:.91rem;color:#b7ab7d;margin-top:13px;'>奖励内容由WebUI配置</div>
  </div>
</div>
"""
        async for result in self.try_render_html(event, html_body, {}, msg):
            yield result

    @filter.command("邀请重置")
    async def reset_self(self, event: AstrMessageEvent, 目标: str = ""):
        """重置指定成员的邀请数据"""
        try:
            # 仅群管理员可用
            if not self._is_group_admin(event):
                yield event.plain_result("仅群管理员可执行此操作")
                return

            # 识别重置对象：优先从 @ 提取，其次解析参数为 QQ
            target_uid = None
            try:
                for comp in event.get_messages():
                    if isinstance(comp, Comp.At) and comp.qq:
                        target_uid = str(comp.qq)
                        break
            except Exception:
                pass

            if not target_uid and 目标:
                # 去除非数字字符，尝试作为 QQ 号
                digits = ''.join(ch for ch in str(目标) if ch.isdigit())
                if digits:
                    target_uid = digits

            # 默认目标为自己
            if not target_uid:
                target_uid = event.get_sender_id()

            # 获取群维度数据桶
            bucket = self._get_group_ctx_bucket(event)
            
            # 获取群ID用于获取用户名
            group_id = None
            if hasattr(event, 'get_group_id'):
                group_id = getattr(event, 'get_group_id', lambda: None)() or None
            if not group_id:
                raw = getattr(event.message_obj, 'raw_message', {})
                group_id = str(raw.get('group_id', None)) if raw else None

            if str(target_uid) in bucket:
                username = bucket[str(target_uid)].get("nickname", "")
                if not username:
                    username = await self.safe_get_member_name_by_list(event, group_id, target_uid)
                
                # 重置为默认值
                bucket[str(target_uid)] = {
                    "nickname": username if username else str(target_uid),
                    "inviter": None,
                    "inviter_name": None,
                    "join_type": None,
                    "join_time": None,
                    "leave_type": None,
                    "leave_time": None
                }
                self.save()
                yield event.plain_result(f"已重置成员 {username or target_uid} 的邀请数据")
                return
            # 若群维度未命中，回退到当前 storage_scope 对应的数据桶
            ctx_id2 = self._ctx_id_for(event, group_id, target_uid)
            bucket2 = self._get_bucket_by_ctx(ctx_id2)
            if str(target_uid) in bucket2:
                username = bucket2[str(target_uid)].get("nickname", "")
                if not username:
                    username = await self.safe_get_member_name_by_list(event, group_id, target_uid)
                bucket2[str(target_uid)] = {
                    "nickname": username if username else str(target_uid),
                    "inviter": None,
                    "inviter_name": None,
                    "join_type": None,
                    "join_time": None,
                    "leave_type": None,
                    "leave_time": None
                }
                self.save()
                yield event.plain_result(f"已重置成员 {username or target_uid} 的邀请数据")
                return
            yield event.plain_result("未找到该成员的邀请数据")
        except Exception as e:
            logger.error(f"重置失败: {e}")
            yield event.plain_result("重置失败，请稍后再试")

    @filter.command("全局邀请重置")
    async def reset_all(self, event: AstrMessageEvent):
        """清空全局邀请数据"""
        try:
            # 管理员才能执行（全局清空较危险）
            if not self._is_group_admin(event):
                yield event.plain_result("仅群管理员可执行此操作")
                return
            self.invite_data.clear()
            self.save()
            yield event.plain_result("已清空全局邀请数据")
        except Exception as e:
            logger.error(f"全局重置失败: {e}")
            yield event.plain_result("全局重置失败，请稍后再试")

    async def terminate(self):
        # 卸载插件时可扩展资源释放逻辑
        pass

    @filter.command("邀请迁移")
    async def migrate_invite_data(self, event: AstrMessageEvent, 目标: str = "group"):
        """将旧版扁平结构邀请数据迁移到作用域桶。
        用法：
        /邀请迁移                 # 默认迁移到当前群的 group 桶
        /邀请迁移 group           # 迁移到当前群的 group 桶
        /邀请迁移 user            # 迁移到 user 桶（为每个用户建立独立桶）
        /邀请迁移 global          # 迁移到 global 桶（全局共享）
        /邀请迁移 帮助            # 显示帮助
        仅群管理员可执行。
        """
        try:
            if str(目标).strip() in {"help", "帮助", "?"}:
                help_text = (
                    "用法:\n"
                    "/邀请迁移              —— 默认迁移到当前群的 group 桶\n"
                    "/邀请迁移 group        —— 迁移到当前群的 group 桶\n"
                    "/邀请迁移 user         —— 迁移到 user 桶（每用户独立）\n"
                    "/邀请迁移 global       —— 迁移到 global 桶（全局共享）\n"
                )
                yield event.plain_result(help_text)
                return

            # 仅管理员
            if not self._is_group_admin(event):
                yield event.plain_result("仅群管理员可执行此操作")
                return

            # 识别 legacy：顶层 key 为用户ID、value 为包含 nickname/join_type 的 dict，且 key 不含 ':'
            legacy = {}
            for k, v in list(self.invite_data.items()):
                if isinstance(k, str) and isinstance(v, dict) and \
                   ("nickname" in v or "join_type" in v) and \
                   (":" not in k):
                    legacy[k] = v

            if not legacy:
                yield event.plain_result("未发现可迁移的旧版数据（或已迁移）")
                return

            mode = str(目标 or "group").strip().lower()
            platform = event.get_platform_name() if hasattr(event, "get_platform_name") else "default"

            moved = 0
            skipped = 0

            if mode == "group":
                # 迁移到当前群 group 桶
                gid = None
                if hasattr(event, 'get_group_id'):
                    gid = getattr(event, 'get_group_id', lambda: None)() or None
                if not gid:
                    raw = getattr(event.message_obj, 'raw_message', {})
                    gid = str(raw.get('group_id', None)) if raw else None
                if not gid:
                    yield event.plain_result("无法确定当前群ID，无法迁移到群桶")
                    return

                target_ctx = f"{platform}:G:{gid}"
                target_bucket = self.invite_data.setdefault(target_ctx, {})

                # 优先用群成员列表过滤，仅迁移当前群内相关用户（无法获取则全部迁移）
                group_members = None
                try:
                    if hasattr(self.context, 'get_group_member_list'):
                        members = await self.context.get_group_member_list(str(gid))
                        group_members = {str(m.get('user_id')) for m in members}
                except Exception:
                    group_members = None

                for uid, rec in legacy.items():
                    if group_members is not None and uid not in group_members:
                        skipped += 1
                        continue
                    target_bucket[uid] = rec
                    moved += 1
                    # 从顶层移除旧记录
                    self.invite_data.pop(uid, None)

            elif mode == "user":
                # 每个用户独立 user 桶
                for uid, rec in legacy.items():
                    ctx = f"{platform}:U:{uid}"
                    bucket = self.invite_data.setdefault(ctx, {})
                    bucket[uid] = rec
                    moved += 1
                    self.invite_data.pop(uid, None)

            elif mode == "global":
                ctx = f"{platform}:GLOBAL"
                bucket = self.invite_data.setdefault(ctx, {})
                for uid, rec in legacy.items():
                    bucket[uid] = rec
                    moved += 1
                    self.invite_data.pop(uid, None)
            else:
                yield event.plain_result("无效参数，请使用 group/user/global 之一或查看 /邀请迁移 帮助")
                return

            self.save()
            msg = f"迁移完成：已迁移 {moved} 条，跳过 {skipped} 条"
            if mode == "group" and skipped:
                msg += "（非本群成员跳过）"
            yield event.plain_result(msg)
        except Exception as e:
            logger.error(f"邀请数据迁移失败: {e}")
            yield event.plain_result("迁移失败，请查看日志")
