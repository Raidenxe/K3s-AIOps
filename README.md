# K3s-AIOps

## 📖 项目简介

K3s-AIOps 是一个基于 Kubernetes（K3s）的智能运维平台参考实现。项目以 **"感知 → 决策 → 交付"** 三层能力模型为核心，将传统被动监控升级为主动智能分析、自助运维与声明式 GitOps 交付体系。

> **项目性质**：本项目为演示/实验性质，旨在展示如何在资源受限的 K3s 环境中落地 AIOps 理念。所有地址（IP、NodePort）均为演示环境占位，部署前请按实际环境替换。

---

## 🏗️ 架构概览

```
┌─────────────────────────────────────────────────────────────────┐
│                      交付层 · GitOps                           │
│         ArgoCD（Git 即事实来源 · 自动同步 · 自愈回滚）           │
├─────────────────────────────────────────────────────────────────┤
│                      决策层 · 自动化                            │
│      n8n（LLM 根因分析 · 自助运维 · Webhook 编排）              │
├─────────────────────────────────────────────────────────────────┤
│                      感知层 · 可观测性                          │
│      审计日志 → Loki · Headlamp 资源可视化 · Prometheus 指标    │
├─────────────────────────────────────────────────────────────────┤
│                        基础设施底座                             │
│    K3s 集群 · kube-prometheus-stack · Loki · Promtail          │
└─────────────────────────────────────────────────────────────────┘
```

---

## ✨ 核心能力

| 层级   | 能力           | 说明                                                                                                                               |
| ------ | -------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| 感知层 | 审计日志采集   | API Server 审计日志（敏感/写操作记录 RequestResponse，读操作记录 Metadata）经 Promtail 汇入 Loki，支持 LogQL 实时查询               |
| 感知层 | 资源可视化     | Headlamp 提供轻量级 Kubernetes 资源管理界面                                                                                         |
| 决策层 | AI 根因分析    | 告警触发后，自动拉取 Prometheus 指标 + Loki 日志，交由 LLM（glm-4-flash）分析，输出根因与修复建议并发送通知                        |
| 决策层 | 自助运维       | 通过 Webhook 触发扩缩容/重启操作，由最小权限 ServiceAccount 调用 Kube API，全程操作留痕                                             |
| 交付层 | GitOps 持续交付 | ArgoCD App-of-Apps 模式，配合 selfHeal 与 Git revert 实现版本回滚，自动同步收敛终态                                                |

---

## 🧰 技术栈

| 维度           | 技术组件                                                                                              |
| -------------- | ----------------------------------------------------------------------------------------------------- |
| 容器运行时     | K3s · Containerd · 多架构镜像（amd64 / arm64）                                                        |
| 应用交付       | Helm · ArgoCD（App-of-Apps / auto-sync / selfHeal）                                                   |
| 可观测性       | kube-prometheus-stack（Prometheus / Alertmanager / Grafana / Node Exporter）· Loki（SingleBinary）· Promtail · Headlamp · PromQL / LogQL |
| 自动化与 AI    | n8n（Webhook 编排 + 工作流）· glm-4-flash（LLM）· JSONata                                             |
| 安全           | 最小权限 ServiceAccount（RBAC）· Kubernetes 审计策略                                                  |
| 工具链         | Python（paramiko / requests）· Bash · Git · kubectl / helm                                            |

---

## 📂 目录结构

```
k3s-aiops/
├── README.md
├── configs/                      # 配置文件（与脚本分离）
│   ├── monitoring/               # kube-prometheus-stack Helm values
│   ├── loki/                     # Loki Helm values
│   ├── promtail/                 # Promtail Helm values
│   ├── n8n/                      # n8n Helm values（含环境变量占位）
│   ├── manifests/                # 审计策略 / Headlamp / ServiceAccount
│   └── flows/                    # n8n 工作流定义（告警分析 / 自助扩缩容）
├── scripts/                      # 运维脚本
│   ├── install/                  # K3s 安装 / 防火墙 / 观测初始化
│   ├── platform/                 # P0+P1 编排（审计→Promtail→Headlamp→n8n）
│   ├── gitops/                   # P2 ArgoCD 落地与仓库编排
│   └── test/                     # 一键验证 / 端到端测试
├── docs/
│   └── reports/                  # 测试与验证报告
└── archive/                      # 一次性诊断脚本（已 .gitignore）
```

> **说明**：旧 `deploy/` 目录已按"配置 / 脚本"拆分为 `configs/` 与 `scripts/`。阶段改造文档（P0/P1/P2）为内部记录，未纳入版本库。

---

## 🚀 快速开始

按层级推进，关键流程均通过 `scripts/` 中的编排脚本实现，配置项统一存放于 `configs/`。

### 前置条件

- 已部署 K3s 集群（控制面 amd64 + worker ARM 多架构）
- 节点间网络互通，防火墙开放所需端口
- 已安装 `kubectl`、`helm`、`git`

### 部署步骤

| 阶段         | 操作                                                | 脚本/目录                  |
| ------------ | --------------------------------------------------- | -------------------------- |
| 底座观测     | 部署 K3s 集群 + kube-prometheus-stack + Loki + Promtail | `scripts/install/`         |
| 感知与决策   | 配置审计策略 → Promtail → Headlamp → n8n 并导入工作流  | `python scripts/platform/apply-p0p1.py` |
| 自助运维     | 创建最小权限 ServiceAccount + 部署扩缩容工作流         | `python scripts/platform/apply-selfservice.py` |
| GitOps 交付  | 安装 ArgoCD、配置 App-of-Apps、验证自愈/回滚           | `scripts/gitops/`          |

### 配置占位符

各脚本顶部包含以下演示环境占位变量，运行前请替换为实际值：

```bash
HOST= <PLACEHOLDER>         # K3s 集群节点 IP
USER= <PLACEHOLDER>         # SSH 登录用户
PASSW= <PLACEHOLDER>        # SSH 登录密码
EMAIL= <PLACEHOLDER>        # 邮箱（用于 n8n 登录等）
PASSWORD= <PLACEHOLDER>     # 密码
LLM_API_KEY= <PLACEHOLDER>  # LLM 服务 API Key
```

> **建议**：生产环境应通过环境变量或 Kubernetes Secret 注入，而非硬编码于脚本中。

---

## 🔐 安全与合规

本项目为公开仓库，已采取以下安全措施：

- ✅ 所有硬编码凭据（SSH 密码、n8n 密码、LLM API Key、K8s SA Token、Git 令牌、邮箱）均脱敏为 `<PLACEHOLDER>`
- ✅ `archive/`（含一期调试脚本）及阶段改造文档已通过 `.gitignore` 排除，不随仓库分发

> ⚠️ **重要提醒**：
> - 演示环境使用 HTTP + TLS 校验禁用，仅适用于实验/测试环境。
> - 生产环境必须：
>   - 启用 HTTPS / TLS
>   - 敏感配置存放于 Kubernetes Secret 并限制访问权限
>   - 配置 RBAC 最小权限策略
>   - 开启审计日志持久化

---

## 📊 功能验证状态

| 阶段 | 功能                          | 交付物                              | 访问/接口              | 状态             |
| ---- | ----------------------------- | ----------------------------------- | ---------------------- | ---------------- |
| P0   | API 审计日志 → Loki           | audit-policy.yaml + Promtail        | `{job="kube-audit"}`   | ✅ 可查          |
| P0   | Headlamp 资源管理 UI          | headlamp.yaml                       | http://<IP>:30089      | ✅ 可浏览        |
| P1   | n8n 根因分析（AI）            | n8n-alert-flow-enhanced.json        | n8n :30088             | ✅ 实测通过      |
| P1   | n8n 自助运维（扩缩容/重启）    | ops-bot-sa.yaml + 工作流            | POST /webhook/ops/scale| ✅ 1→5 实测通过  |
| P2   | ArgoCD GitOps 应用交付        | 根 App + ops-nginx                  | :30080                  | ✅ Synced/Healthy|
| P2   | 自愈 / 回滚 / 版本收敛        | selfHeal + Git revert               | —                       | ✅ B-1~B-4 全通过|

**三层协同关系：**

```
感知层（P0） → 决策层（P1） → 交付层（P2）
     ↓              ↓              ↓
  审计+可视化    AI分析+自助运维   GitOps+自愈
```

观测栈版本与应用版本统一由 Git 管理；n8n 仅承担运行期应急伸缩操作；ArgoCD 负责终态收敛，确保集群状态与 Git 声明一致。

---

## 🤝 贡献

欢迎提交 Issue 和 Pull Request。提交前请确保：

- 代码/配置中不包含硬编码的敏感信息
- 已通过 `scripts/test/` 中的验证脚本
- 更新相应文档

---

## 📄 许可证

[MIT](LICENSE)
