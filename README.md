# QQ群邀请统计 · astrbot_plugin_Group_Invitation

> 作者：BUGAndANNs（插件 ID：`BUGAndANNs/astrbot_plugin_Group_Invitation`）
>
> 本项目基于 [bvzrays/astrbot_plugin_invitecount](https://github.com/bvzrays/astrbot_plugin_invitecount) 修复而来，遵循原项目 **GNU AGPL-3.0** 许可证。
> **修改说明（2026-12-18）**：修复了 `/邀请排行` 等界面只显示 QQ 号、不显示群昵称/群名片的问题（含**已退群成员**）；修复图片卡片输出近乎白底、自定义背景不生效的问题；并做了健壮性与代码清理优化。

---

## 修复了什么

原插件在记录入群事件与展示排行榜时，昵称取自 `Context.get_group_member_info()` / `Context.get_group_member_list()`。AstrBot 的 `Context` 并不提供这两个成员接口，调用全部失败，于是把 QQ 号当成昵称写进了缓存；排行榜又只读取这份缓存，最终出现 `1. 312503424(312503424)` 这种「名字和号码一样」的显示。

本版本改为：

1. 通过事件绑定的平台机器人 API（`event.bot.api.call_action`，OneBot v11 / NapCat / Lagrange 通用）调用 `get_group_member_info`，并兼容群成员列表及 Context 可选接口多级兜底。
2. 昵称优先级：**群名片 card > 群昵称 nickname > 备注 remark > 平台用户名**；自动修复 UTF-8 被按 Latin-1 解码产生的乱码昵称。
3. `/邀请排行` 在渲染前主动同步当前群成员昵称，并对 TOP10 邀请人逐个刷新，写回持久化缓存——已存在的旧数据无需删库也会逐步恢复显示昵称。
4. **已退群成员**：群成员接口查不到时，自动调用 `get_stranger_info`（陌生人资料）取 QQ 昵称；并把所有见过的昵称写入 `nickname_cache.json` 持久昵称库，日后退群、甚至协议端临时故障都能显示昵称。
5. 增加内存缓存，避免同一邀请人被重复查询协议端。
6. 新增 `/邀请修复昵称`：管理员执行后强制重查所有邀请人（含已退群者）并回写数据，用于一次性修复历史遗留的 QQ 号。
7. **每条群消息都会顺手记录发送者昵称**进持久库，日积月累形成昵称库——以后即使成员退群、协议端也查不到，排行仍能显示。若协议端和昵称库都没有（例如历史遗留），用 `/邀请设昵称` 手动绑定；用 `/邀请诊断 QQ号` 查看原始返回定位问题。
8. **退群统计修复（v1.1.7）**：修复了「被邀请人退群后仍计入有效邀请」的问题——原逻辑强依赖 `post_type=notice`、退群子类型未识别就忽略、且只在单个数据桶里找记录。现在：放宽通知类型别名、未识别的退群子类型默认按退群处理、跨所有作用域桶标记离群。退群/被踢的人计为**无效**，不再计入有效邀请。新增 `/邀请标记退群 QQ号`（管理员手动补标记）与 `/邀请诊断` 中显示最近通知事件，便于确认退群事件是否被捕获。

---

## 图片卡片为什么发白 / 怎么美化

`enable_image_render: true` 才会以图片输出。原实现默认只铺一层极浅的米白→淡蓝渐变（`#fdf6ee → #dbe9fa`），卡片内层又是 80%~92% 不透明白色，叠加后基本就是白底；另外自定义背景用 `file:///E:/...` 路径传给无头浏览器，中文/空格路径或沙箱限制下经常加载失败，也会退回白底。

v1.1.1 起：

- 背景图改为 **base64 data URI** 内联，不再依赖 `file://`，中文路径也能用；
- 内置 5 套鲜明渐变主题（`aurora` 蓝紫 / `ocean` 青蓝 / `sunset` 橙粉 / `forest` 青绿 / `classic` 原浅色），默认 `aurora`，在 WebUI 的 `card_theme` 里切换；
- 卡片内层透明度降到 72%~80%，让底色真正透出来；截图页面本身也铺同色背景，四周不再有白边。

想用自己的图：把 1:1 或横版图片放进 `data/plugin_data/astrbot_plugin_Group_Invitation/invitecount_images/`，插件会随机选一张铺满卡片；此时 `card_theme` 不生效。旧目录 `data/plugin-data/invitecount_images/` 仍会读取，方便平滑迁移。

---

## 其他优化（v1.1.2）

- 展示名改为 **QQ群邀请统计**（包名/仓库名仍是 `astrbot_plugin_Group_Invitation`）。
- 排行榜增加历史 `inviter_name` 兜底：邀请人已退群、实时接口查不到时，仍能显示上次记录的昵称。
- 图片卡片对群昵称、QQ 号、邀请人等动态文本做 HTML 转义，避免昵称里含 `<`、`&` 时卡片渲染错位；并指定中文字体族，减少方块字。
- `/我的邀请` 不再改写 `event.message_str`，避免污染后续处理器/LLM 的输入。
- 清理未使用的模块级数据路径与死代码，减少启动时的无用文件操作。
- 数据文件路径改为规范的 `data/plugin_data/astrbot_plugin_Group_Invitation/`，自动迁移旧版扁平文件且保留原件。

---

## 功能

- 邀请统计：查询成员邀请数、有效邀请、退群/被踢记录
- `/邀请排行`：支持有效 / 总邀请 / 无效 / 近 7 天 / 近 30 天，TOP10 彩色榜单
- 支持 `@` 或 QQ 号查询，支持查自己
- 管理员重置单个成员或全局数据
- 三种数据作用域：按群 / 按用户 / 全局
- 可选图片卡片渲染，支持自定义背景图
- WebUI 可视化配置

---

## 安装

把整个 `astrbot_plugin_Group_Invitation` 目录放到 `AstrBot/data/plugins/` 下，重启或在 WebUI 插件页点击「重载插件」。

---

## 指令

| 指令 | 作用 |
|---|---|
| `/邀请查询 [@成员\|QQ]` | 查询指定成员邀请详情，省略时查自己 |
| `/我的邀请` | 查询本人邀请状态 |
| `/邀请排行 [总\|差\|周\|月\|帮助]` | 邀请排行榜，默认有效邀请 |
| `/邀请奖励` | 展示 WebUI 配置的奖励说明 |
| `/邀请重置 [@成员\|QQ]` | 仅管理员可用，重置指定成员数据 |
| `/邀请修复昵称` | 仅管理员可用，强制重查并回写所有邀请人昵称（含已退群者） |
| `/邀请设昵称 QQ号 昵称` | 仅管理员可用，手动绑定昵称（协议端也查不到时的最终兜底） |
| `/邀请标记退群 QQ号` | 仅管理员可用，手动标记成员退群，使其不计入有效邀请 |
| `/邀请诊断 [QQ号]` | 查看昵称解析链路的原始返回 + 最近群通知事件，排查昵称与退群统计 |
| `/全局邀请重置` | 仅管理员可用，清空所有邀请数据 |
| `/邀请迁移 [group\|user\|global]` | 仅管理员可用，旧版数据迁移 |

---

## 配置（`_conf_schema.json` / WebUI）

| 项 | 说明 | 默认 |
|---|---|---|
| `show_inviter` | 是否显示邀请人 | `true` |
| `only_stat_valid` | 是否只统计有效邀请 | `false` |
| `reward_message` | 邀请奖励内容，支持多行 | 暂无奖励… |
| `enable_image_render` | 是否以图片卡片输出 | `false` |
| `card_theme` | 卡片配色：`aurora` / `ocean` / `sunset` / `forest` / `classic` | `aurora` |
| `storage_scope` | `group` / `user` / `global` | `global` |

数据保存在 `data/plugin_data/astrbot_plugin_Group_Invitation/invite_data.json`（符合 AstrBot 插件数据目录规范）。从旧版 `data/plugin-data/invitecount.json` 升级时会自动一次性迁移到新路径，旧文件保留不删除，可用于回滚；昵称库在同目录 `nickname_cache.json`；自定义背景放 `data/plugin_data/astrbot_plugin_Group_Invitation/invitecount_images/`。

---

## 开发测试

- `py -3 tests/test_nickname.py`：昵称多路径解析、旧缓存刷新、排行榜显示与内存缓存
- `py -3 tests/test_card_theme.py`：渐变主题、base64 背景图、卡片 CSS 注入
- `py -3 tests/test_data_path.py`：规范数据路径、旧数据迁移、旧背景图目录兼容
- `py -3 tests/test_leave.py`：退群/被踢识别、跨桶标记、退群不计入有效邀请

均无需启动 AstrBot。

---

## 许可

本项目为 AGPL-3.0 许可下的修改版本，完整许可证见 [LICENSE](./LICENSE)。
原作者 bvzrays 的版权与本项目的修改声明均予保留；如需再发布，请继续遵守 AGPL-3.0 第 5 条的修改标注要求。
