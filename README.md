# K3s-AIOps

面向 **Kubernetes（K3s）集群**的智能运维平台。以“感知 → 决策 → 交付”三层能力，把被动监控升级为主动的智能分析、自助运维与声明式 GitOps 交付。

> 本项目为演示/实验性质，落地于 K3s 多节点集群（控制面 amd64 + worker ARM，多架构镜像）。文中地址均为演示环境内网 IP 与 NodePort，部署前请按自家环境替换。

## 概览

```text
┌──────────────────────────────────────────────────────────────┐
│ 交付层  GitOps  ArgoCD【Git 即事实来源 · 自动同步 · 自愈】    │
├──────────────────────────────────────────────────────────────┤
│ 决策层  自动化  n8n【智能告警分析(LLM) + 自助运维(扩缩容/重启)】│
├──────────────────────────────────────────────────────────────┤
│ 感知层  观测    Kubernetes 审计日志→Loki + Headlamp 资源 UI  │
├──────────────────────────────────────────────────────────────┤
│ 底座   K3s 集群 · kube-prometheus-stack · Loki · Promtail     │
└──────────────────────────────────────────────────────────────┘
```

## 核心能力

| 层 | 能力 | 说明 |
|---|---|---|
| 感知 | 审计日志 | API Server 审计（敏感/写操作 RequestResponse，读操作 Metadata）经 Promtail 入 Loki，LogQL 可查 |
| 感知 | 资源管理 UI | Headlamp 轻量 K8s 资源管理界面 |
| 决策 | 根因分析 | 告警 → 自动查 Prometheus 指标 + Loki 日志 → 喂 LLM(glm-4-flash) → 通知 |
| 决策 | 自助运维 | Webhook 触发扩缩容/重启，经最小权限 SA 调用 KubeAPI，全程留痕 |
| 交付 | GitOps | ArgoCD App-of-Apps + 自愈 selfHeal + Git revert 回滚，版本迭变自动同步收敛 |

## 技术栈

| 维度 | 技术 |
|---|---|
| 运行时 | Kubernetes（K3s）、Containerd、多架构镜像（amd64 / arm64） |
| 应用交付 | Helm、ArgoCD（App-of-Apps / auto-sync / selfHeal） |
| 观测 | kube-prometheus-stack（Prometheus / Alertmanager / Grafana / Node Exporter）、Loki（SingleBinary）、Promtail、Headlamp、PromQL / LogQL |
| 自动化决策 | n8n（Webhook 编排 + 自我服务流）、glm-4-flash（LLM）、JSONata |
| 安全 | 最小权限 ServiceAccount（RBAC）、K8s 审计策略 |
| 语言/工具 | Python（paramiko / requests）、Bash、Git，kubectl / helm |

## 目录结构

```text
k3s/
├── README.md
├── configs/                      # 配置文件（与脚本分离存放）
│   ├── monitoring/               # kube-prometheus-stack Helm values
│   ├── loki/                     # Loki Helm values
│   ├── promtail/                 # Promtail Helm values
│   ├── n8n/                      # n8n Helm values（含 env 占位）
│   ├── manifests/                # 审计策略 / Headlamp / SA 清单
│   └── flows/                    # n8n 工作流定义（告警分析 / 自助扩缩容）
├── scripts/                      # 脚本
│   ├── install/                  # K3s 安装 / 防火墙 / 观测初始化 shell
│   ├── platform/                 # P0+P1 编排（审计→promtail→headlamp→n8n）
│   ├── gitops/                   # P2 ArgoCD 落地与仓库编排
│   └── test/                     # 一键验证 / 全流程测试
├── docs/
│   └── reports/                  # 测试与验证报告
└── archive/                      # 一次性诊断脚本归档（不入库）
```

> 旧 `deploy/` 目录已按“配置 / 脚本”拆分为 `configs/` 与 `scripts/`；阶段改造文档（P0/P1/P2）为内部记录，未纳入版本库。

## 快速开始

按层推进，每层的关键流程见 `scripts/` 内编排脚本，配置项见 `configs/`：

1. **底座观测**：`scripts/install/`（K3s 集群 + Monitoring + Loki + Promtail）
2. **感知与决策**：`python scripts/platform/apply-p0p1.py`（审计 → promtail → headlamp → n8n + 工作流）
3. **自助运维**：`python scripts/platform/apply-selfservice.py`（SA + 扩缩容流）
4. **GitOps 交付**：`scripts/gitops/`（ArgoCD 安装、仓库编排、自愈/回滚验证）

> 各脚本顶部 `HOST / USER / PASSW / EMAIL / PASSWORD` 等为演示环境占位 `<PLACEHOLDER>`，运行前请填入你的值或改为从环境变量读取。

## 安全与合规

- 本仓库为**公开仓库**：硬编码凭据（SSH 密码、n8n 密码、LLM API Key、K8s SA Token、Git 令牌、邮箱）已脱敏为 `<PLACEHOLDER>`。
- 演示环境使用 HTTP + 关闭 TLS 校验，仅用于实验；生产请启用 HTTPS、将敏感配置放入 Kubernetes Secret 并限制访问。
- `archive/`（含一期调试脚本）与阶段改造文档已通过 `.gitignore` 排除，不随仓库分发。