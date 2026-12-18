# 群邀请统计插件 · astrbot_plugin_Group_Invitation

> 本项目基于 [bvzrays/astrbot_plugin_invitecount](https://github.com/bvzrays/astrbot_plugin_invitecount) 修复而来，遵循原项目 **GNU AGPL-3.0** 许可证。
> **修改说明（2026-12-18）**：修复了 `/邀请排行` 等界面只显示 QQ 号、不显示群昵称/群名片的问题。

---

## 修复了什么

原插件在记录入群事件与展示排行榜时，昵称取自 `Context.get_group_member_info()` / `Context.get_group_member_list()`。AstrBot 的 `Context` 并不提供这两个成员接口，调用全部失败，于是把 QQ 号当成昵称写进了缓存；排行榜又只读取这份缓存，最终出现 `1. 312503424(312503424)` 这种「名字和号码一样」的显示。

本版本改为：

1. 通过事件绑定的平台机器人 API（`event.bot.api.call_action`，OneBot v11 / NapCat / Lagrange 通用）调用 `get_group_member_info`，并兼容群成员列表及 Context 可选接口多级兜底。
2. 昵称优先级：**群名片 card > 群昵称 nickname > 备注 remark > 平台用户名**；自动修复 UTF-8 被按 Latin-1 解码产生的乱码昵称。
3. `/邀请排行` 在渲染前主动同步当前群成员昵称，并对 TOP10 邀请人逐个刷新，写回持久化缓存——已存在的旧数据无需删库也会逐步恢复显示昵称。
4. 增加内存缓存，避免同一邀请人被重复查询协议端。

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
| `storage_scope` | `group` / `user` / `global` | `global` |

数据保存在 `data/plugin-data/invitecount.json`（沿用原文件名，升级不丢数据）；自定义背景放 `data/plugin-data/invitecount_images/`。

---

## 开发测试

`py -3 tests/test_nickname.py` 可离线验证昵称多路径解析、旧缓存刷新、排行榜显示与内存缓存，无需启动 AstrBot。

---

## 许可

本项目为 AGPL-3.0 许可下的修改版本，完整许可证见 [LICENSE](./LICENSE)。
原作者 bvzrays 的版权与本项目的修改声明均予保留；如需再发布，请继续遵守 AGPL-3.0 第 5 条的修改标注要求。
