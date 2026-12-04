# 特性文档 · 04-Windows账户模式

- 项目：02-web-office源码
- 生成时间：2026-12-04T08:27:07.064Z

**目录**

1. [一、设计文档](#一设计文档)
2. [二、实现文档](#二实现文档)
3. [三、测试文档](#三测试文档)

## 一、设计文档

- 角色：主特性

### 背景与目标

将运行目录的 Windows 账户模式纳入源代码历史，避免发布后退回旧行为。

### 方案概述

Windows 新装默认使用 `account`，普通任务继承服务进程的 Windows 用户权限。账户模式按既有白名单转发所需的主目录和 SSH 代理环境。Windows、macOS 和 Linux 沿用相同的 Node.js 安装命令。

### 关键设计

### 风险与取舍

账户模式使用服务进程的系统用户权限。macOS 和 Linux 新装默认使用 `sandboxed`。已安装实例沿用本机配置，会议保留原有只读策略。

---

## 二、实现文档

- 角色：主特性

### 实现概述

### 关键改动

- `runtime-host.ts` 允许 Windows 使用既有 `account` 配置。
- `run-registry.ts` 有条件地转发 Windows 白名单环境，并同步说明工作区与访问权限。
- `codex-account-driver.ts` 通过 Codex 的 shell 环境策略转发上述环境；不记录环境值。
- `doctor.mjs` 支持原生 Windows，并查找本机 Codex、Claude Code 和 Git for Windows。
- `install.mjs` 写入检测到的本机 CLI 路径和 Windows 新装账户模式，缩短 Windows 安装暂存路径。
- `runtime-tools.mjs` 直接使用 Node.js 启动 Windows 的 npm 或 Corepack 入口，并以支持移动暂存目录的布局安装锁定依赖。

### 配置与开关

复用 `executionMode`，不新增开关，不修改当前运行配置。

### 已知限制

---

## 三、测试文档

- 角色：主特性

### 测试范围

运行目录差异比对和服务端类型检查。

### 用例与结果

| 序号 | 用例 | 结果 | 备注 |
| --- | --- | --- | --- |
| 1 | 三个运行模块迁移与差异检查 | 通过 | 内容与运行目录一致，忽略换行差异 |
| 2 | 服务端 TypeScript 检查 | 通过 | `tsc -p tsconfig.node.json` |
| 3 | Windows 独立目录安装与构建 | 通过 | 从技能包执行 `doctor` 和 `install --mode office`，得到 `executionMode: account` 及两个前端入口 |
| 4 | 附件、移动访问、Codex 账号回归 | 通过 | 8 项测试 |

### 结论

Windows 安装链路已验证。真实模型登录与 Agent 进程权限的端到端验证仍待完成。
