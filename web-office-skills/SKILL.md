---
name: web-office-skills
description: 安装、运行、更新、打包或排查联邦 Web Office 私有多智能体工作台时使用。涵盖本机、SSH 与 Tailscale 手机访问，Codex 和 Claude Code 服务，会话分页与压缩、工具原文回查、团队委派续接和限定文件委派。
license: See LICENSE in the distributed package
metadata:
  version: 1.19.0
  owner: HTML大神
---

# 联邦 Web Office

使用随包固定源码和脚本管理私有多智能体工作台。功能总览见 [中文介绍](README.md)；所有操作命令集中在[脚本工作流](references/workflows.md)，按任务读取相应小节，优先执行脚本，不手工拼装依赖安装、前端复制或 ZIP。

## 首次安装与已有实例

支持原生 Windows、macOS 和 Linux，统一使用 Node.js 安装。首次安装确定**工作根目录**和默认界面 `office`（任务动画）或 `chat`（极简对话），然后按[首次安装流程](references/workflows.md#首次安装)执行。已有实例沿用其 `workspace.json`。

工作根同时是部署根和所有任务根，状态、项目、缓存、下载、临时文件和产物均留在其中。首次按 workflows 执行 doctor、install、start、pair。遇到已有无关文件或受管路径冲突先检查，不能删除整个目录；端口冲突换空闲端口，不停止无关服务。

已有安装先读取 `workspace.json`，沿用其根与偏好，不重新选择或覆盖安装。启动、状态、配对、停止、日志清理、构建、前端发布、更新/回滚、打包和核验都走对应脚本。仅构建或核验的请求不等于发布授权；在既有授权范围内完成具体工作，不重复索要已给过的选择。

## 环境、访问与凭据

机器需 Node.js 22+（`node:sqlite`）及所选执行器对应的 Codex/Claude Code CLI，doctor 检查至少一个受支持 CLI；包不携带外部 CLI 二进制或登录信息。Claude 使用本机 `CLAUDE_CLI`、PATH 或 `workspace.json` 的 `cliPaths["claude-code"]` 非秘密路径选择；不复制其他机器的路径、启动器、auth/settings 或全局登录。原生会话文件清理目前要求 Linux。

主机保持回环监听。需要电脑远程访问时，读 [SSH 与 VS Code 转发](references/access.md)。需要手机访问时，读 [Tailscale 配置与配对](README.md#手机远程访问)，检查 `mobileAccess` 的 HTTPS 地址、独立回环端口和所有者身份，并用 Tailscale Serve 提供私网入口。用目标实例的 `mobile-pair` 生成手机码，电脑使用 `pair`。

配对码仅供用户在本机查看，日志和报告不记录。API Key 和账户授权码在专门网页表单中输入。

Key/OAuth 只在运行期内存，停止/重启需重新提供或授权；浏览器固定 30 天登录独立保留。官方账户模式不接受任意中转 URL，不能把打开网站当授权成功。服务、模型与手动 1M 说明见[模型凭据](references/credentials.md)。

原生 Windows 新安装默认使用 `account` 执行模式。普通 Codex 和 Claude Code 任务继承 Web Office 服务进程的 Windows 用户权限，与同一账号、同一提权级别的本地 PowerShell 一致。权限由 Windows 进程身份决定。只读会议保留工具限制，模型服务仍按用户选择在本机独立授权。Linux 和 macOS 新安装默认使用 `sandboxed`。

## 功能和操作边界

- office/chat 互斥加载。不同聊天会话可并行，停止操作按会话绑定。Codex 有活动执行轮次时，可在原会话追加指示。同一会话仍保持顺序。并行会话默认共享伙伴工作目录。
- 保留会话隔离、原生线程映射、主动只读上下文及实际读取追踪。删除身份先移入小黑屋且保留配置；最终开除清配置并退出名单，会话留公司知识库。永久删除会话、待清理及显式重试见[服务与会话](references/services-conversations.md)。
- 现场指导时区分电脑和手机输入。电脑 Enter 发送、Alt+Enter 换行，手机回车换行并点发送。正文、图片、阅读和复制操作见[交互说明](references/interaction.md)。手机特有交互见[中文介绍](README.md#阅读输入和图片)。
- 前端发布与运行层升级分开。核心/依赖/数据库不兼容变化需要计划重启；只使用用户提供的可信本地包，不自动拉取任意上游。见[更新说明](references/updates.md)。

## 会话与工具输出

- 排查「有进度、没有答复」时，先按运行编号核对结束状态。阶段消息不能证明任务成功。聊天正文保留过程回复，历史查询仅展示成功的最终答复。旧会话仅在历史侧栏按运行编号保留最后一条伙伴回复，不能据此判断原消息被删除。见 [任务进度与最终答复](README.md#任务进度与最终答复)。

- 区分阅读和模型上下文：首屏读最近 10 条；压缩默认保留最近 15 条非空消息原文，受字符预算限制。历史记录不会因压缩而删除。排查分页时核对前后端版本，旧数字游标客户端需要刷新。
- 手动压缩前说明成本：截断不调用模型，语义摘要可能产生费用和延迟。以实际返回的方式为准，不能把回退截断说成语义摘要成功。详见 [上下文压缩](README.md#上下文压缩)。
- 文件用 `office_read_file` 先搜索再按 `nextOffset` 续读；可传上次的 `digest` 作为 `ifNoneMatch`。工具摘录不是全文。仅当当前任务提供 `office_read_tool_result` 时，按摘录 ID 检索原文；任务授权结束后不可再查。会议和 Codex 官方账号模式不提供代理摘录回查。

## 团队协作

1. 只传话用 `office_message`。用 `office_delegate` 新建独立任务时省略续接标识；续接时沿用同一伙伴、`taskKey` 和项目，或指定原 `conversationId`。只在发起委派的父会话中查询，归属不明时不要猜测。
2. 用 `office_task_list` 找到运行，按 `runId` 调用 `office_task_progress` 或 `office_task_wait`，把返回的 `nextSeq` 传给下一次的 `afterSeq`。等待超时不等于任务失败。仅被委派的任务可用 `office_task_report` 反馈进展。
3. 用 `office_steer` 追加指示，每条新指示使用唯一 `requestId`，重试复用原编号和内容。`uncertain` 时先核对进度，不换号重发；`queued` 时跟踪新运行。委派方不能扩大用户授权。
4. 限定委派只给 `office_delegate` 传 agentId、content 和 files。空数组只提供正文，其余路径相对当前工作目录。先核对材料授权，不与项目或续接参数混用。仅用于 Linux 可信实验，files 只限定输入副本，终端仍可能读取其他文件和联网。可用 `office_steer` 追加文字。失败不得移除 files 重试。成功后用 `office_task_progress` 的 runId 和 file 分页取回文本，先审核，不自动执行。详见 [限定文件委派](README.md#限定文件委派)。

## 长期记忆、技能与项目目录

- 安装后工作根会有 `company/rules.md`（全员规章）与 `company/dev-work-layout.md`（项目详细规范）。规章随员工长期记忆注入；详细规范在创建目录、设置开关、定稿、提交或打包前按需读取。
- 技能库 `skills/` 按 Anthropic 规范组织（方向目录 + SKILL.md）；agent 用 `office_list_skills` / `office_read_skill` 读取，改完跑 `node app/scripts/skills-index.mjs`。
- 开发岗用 `node app/scripts/work-layout.mjs` 生成 `work/<编号-项目>/{code,test,feature}` 骨架；提交以主特性为最小粒度（代码 + 拼接的《特性文档.md》）。
- 备份与迁移：`office.mjs backup`、`office.mjs migrate-layout`；Codex 旧线程路径修复用 `app/scripts/office-repair-codex-paths.mjs`。

阶段产出（同步源码 → 提交 → 打包）：可分发的 skill 由项目代码仓库维护，流程见 [workflows](references/workflows.md) 的「阶段产出：同步源码 → 提交 → 打包」；改完 skill 脚本或文档必须重新 `pack-source` 再 `package`。

## 记录与复用

在工作根 `docs/WORKLOG.md` 记录实际操作、失败、修复、结果和限制，保留历史证据；不写 Key、token、Cookie、授权码或配对码。匹配故障时读[排障参考](references/troubleshooting.md)。

分享前运行 workflows 的隐私扫描、打包与核验；保留许可证和第三方声明，不夹带状态、项目、工作根配置、登录资料、报告中的秘密或机器专属授权。记录实际包哈希与核验范围。脚本结构核验、编译/构建、短模型连通、完整浏览器流程、实际 1M 输入和 clean install 分别报告，不能互相替代；最终结果以本次实际报告为准，不把旧包安装证据套到新包。
