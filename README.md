# K3s-AIOps

面向 Kubernetes（K3s）双节点集群的智能运维平台。以“感知 → 决策 → 交付”三层能力，把被动监控升级为主动的智能分析、自助运维与声明式 GitOps 交付。

> 本项目为演示/实验性质，落地于一个 K3s 双节点集群（控制面 + worker ARM），所有访问地址均为演示环境内网 IP 与 NodePort，部署前请按自家环境替换。

## 概览

```text
┌──────────────────────────────────────────────────────────────┐
│ 交付层  P2  ArgoCD GitOps（Git 即事实来源 · 自动同步 · 自愈） │
├──────────────────────────────────────────────────────────────┤
│ 决策层  P1  n8n 智能告警分析(LLM)  +  自助运维流(扩缩容/重启) │
├──────────────────────────────────────────────────────────────┤
│ 感知层  P0  K8s 审计日志→Loki     +   Headlamp 资源管理 UI    │
├──────────────────────────────────────────────────────────────┤
│ 底座   K3s 双节点 · kube-prometheus-stack · Loki · Promtail   │
└──────────────────────────────────────────────────────────────┘
```

## 核心能力

| 阶段 | 能力 | 说明 |
|---|---|---|
| P0 | API 审计日志 | API Server 审计策略（敏感/写操作 RequestResponse，读操作 Metadata）持久化，经 Promtail 入 Loki，LogQL 可查 |
| P0 | Headlamp UI | 轻量 K8s 资源管理界面（NodePort 30089） |
| P1 | 根因分析增强 | 告警 → 自动查 Prometheus 指标 + Loki 日志 → 喂 LLM(glm-4-flash) → 邮件 |
| P1 | 自助运维流 | Webhook 触发扩缩容/重启，经 `ops-bot` SA 最小权限调用 KubeAPI，全程留痕 |
| P2 | GitOps 交付 | ArgoCD App-of-Apps + 自愈 selfHeal + Git revert 回滚，版本迭变自动同步收敛 |

## 目录结构

```text
k3s/
├── k3s-observability-deployment.md     # P0 基线：K3s + 观测(监控/Loki) 部署
├── k3s-intelligent-ops-p0p1-20260824.md # P0+P1：审计 + Headlamp + n8n 智能/自助
├── k3s-intelligent-ops-p2-20260824.md   # P2：ArgoCD GitOps 落地+验证+全流程测试
└── deploy/
    ├── *.values.yaml                    # Helm values（monitoring / loki / promtail / n8n / argocd）
    ├── *.yaml                           # audit-policy / headlamp / ops-bot-sa
    ├── *.json                           # n8n 工作流定义（告警分析 / 自助扩缩容）
    ├── *.sh                             # k3s 安装、监测、ufw 等 shell 脚本
    ├── *.py                             # 编排与一键验证脚本（apply-p0p1 / p2-*）
    └── archive/                         # 一次性诊断脚本归档（不入版本库）
```

## 快速开始

按阶段推进，每份文档包含完整命令、坑位修复与验证清单：

1. **底座观测**：见 `k3s-observability-deployment.md`（K3s 双节点 + Monitoring + Loki + Promtail）
2. **P0/P1 智能运维**：`python deploy/apply-p0p1.py` 全量编排（审计→promtail→headlamp→n8n→flow+test）
3. **P2 GitOps**：见 `k3s-intelligent-ops-p2-20260824.md`，经 Helm 部署 ArgoCD，App-of-Apps 接入 Git 仓库

> 留意各脚本顶部 `HOST / USER / PASSW / EMAIL / PASSWORD` 等变量：本仓库已把真实凭据替换为 `<PLACEHOLDER>` 占位，运行前请填入你自己的值或改为从环境变量读取。

## 文档索引

- [P0+P1 智能运维改造](k3s-intelligent-ops-p0p1-20260824.md)
- [P2 ArgoCD GitOps 落地](k3s-intelligent-ops-p2-20260824.md)
- [观测栈部署](k3s-observability-deployment.md)

## 安全与合规

- 本仓库为**公开仓库**，所有硬编码凭据（SSH 密码、n8n 密码、LLM API Key、K8s SA Token、Git 令牌、邮箱）已脱敏为 `<PLACEHOLDER>`。
- 演示环境使用 HTTP + 关闭 TLS 校验，仅用于实验；生产请启用 HTTPS、将敏感配置放入 Kubernetes Secret 并限制访问。
- `deploy/archive/` 含演示环境的调试脚本，已通过 `.gitignore` 排除，不随仓库分发。

## 环境

- K3s 双节点（控制面 amd64 / worker ARM，多架构镜像）
- 数据平面：kube-prometheus-stack、Loki(SingleBinary)、Promtail
- 决策自动：n8n、ArgoCD、glm-4-flash（LLM）