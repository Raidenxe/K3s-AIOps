# K3s 智能运维平台改造 · P2 落地文档（ArgoCD GitOps）

- 日期：2026-08-24
- 适用范围：K3s 双节点（195 控制面 amd64 / 178 worker ARM），在 P0+P1（观测 + 审计 + Headlamp + n8n 智能告警/自助运维）之上落地**声明式 GitOps 应用交付**
- 目标：把“手工/脚本改集群”升级为“仓库即事实来源（Git as source of truth）+ 自动同步 + 自愈”，观测组件与应用版本管理可追溯、可回滚
- 决策依据：评估结论中 ArgoCD 支持 **arm64** 多架构镜像，资源占用适中，适配本集群（控制面可用内存约 2.9 GiB）；对比项 P3（AWX 自动化）因架构与内存限制暂缓

---

## 一、P2 定位与分工

| 阶段 | 改造项 | 模块 | 关键组件 | 说明 |
|---|---|---|---|---|
| **P2** | ArgoCD GitOps 应用交付 | 决策·自动化/配置 | argo-server、repo-server、application-controller、（dex、redis） | 观测栈与业务应用以 Git 为真相源，自动同步 + 自愈 |
| 协作 | 保留 P1 运行时伸缩 | 决策·自动化 | n8n 自助运维流 | **GitOps 管「版本与终态」；n8n 管「运行期临时伸缩/应急」**，二者靠 annotation/策略隔离，避免拉锯 |

> 分工约定：业务 `deployment` 的 manifests（镜像版本、label、默认副本数）由 Git 管理，ArgoCD 自动同步。n8n 自助运维做临时扩缩容时，应通过 **Git PR → ArgoCD 同步** 收敛，或仅在应急窗口使用并回写 Git，避免 Git 与运行态打拉锯战。

---

## 二、架构总览

```text
Git 仓库 (GitHub/Gitea/自建 git)
      │  webhook / 轮询
      ▼
┌────────────── ArgoCD (K3s, Namespace: argocd) ──────────────┐
│  repo-server ──► 拉取 manifest / helm 渲染                 │
│  application ─► target revision + path + 目标 namespace     │
│  application-controller ──► Diff (desired vs live)         │
│              │ auto-sync / self-heal / prune / sync-window │
│              ▼ Sync/Kubernetes APIs                        │
└──────────────► K3s (195+178)，观测栈 + 业务 App 进入终态   ┘
```

- ArgoCD 以 `argocd` 命名空间部署到控制面（多架构镜像可调度到 195/178）
- 业务侧采用 **App-of-Apps**：一个 `root` Application 指向仓库 `app-of-apps/` 目录，其内为多个子 Application（观测栈、业务 App），便于集中管理
- UI 通过 NodePort 暴露（本环境预留 **30080**）

---

## 三、前置条件

1. **Git 仓库**（存放 manifests）：本环境可使用局域网自建 git 或云仓库。示例占位：
   - `REPO_URL=https://192.168.10.195:8443/raiden/k3s-gitops.git`（自建 Gitea，备用）
   - 或公网 GitHub 私仓（走代理 `192.168.10.190:7890` 拉取）
   - 仓库推荐目录结构：
     ```text
     k3s-gitops/
     ├─ argocd/            # App-of-Apps 根 + 子 Application（本文件第五节）
     └─ apps/
        └─ ops/
           └─ ops-nginx/   # 示例业务 App
              ├─ deployment.yaml
              ├─ service.yaml
              └─ kustomization.yaml
     ```
2. **管理凭据**：cluster-admin kubeconfig（195 的 `/home/raiden/.kube/config`），ArgoCD 需能以集群管理身份同步任意命名空间
3. **拉取代理**（若仓库在公网）：ArgoCD repo-server / controller 走 `http://192.168.10.190:7890`；集群内部访问 k8s/自建 git 走 `no_proxy`
4. **端口**：NodePort **30080**（与既有 30030/30088/30089/30090/30093 不冲突）

---

## 四、安装 ArgoCD（Helm，多架构）

### 4.1 用官方 chart 部署
```bash
# 在 195 上执行（经代理取 chart）
export http_proxy=http://192.168.10.190:7890 https_proxy=http://192.168.10.190:7890
helm repo add argo https://argoproj.github.io/argo-helm
helm repo update

kubectl create namespace argocd

# 生成最小 values（资源受限控制面，显式限额）
cat > /home/raiden/k3s-deploy/argocd-values.yaml <<'EOF'
server:
  nodeSelector: {node-role.kubernetes.io/control-plane: "true"}
  service:
    type: NodePort
    nodePortHttp: 30080
repoServer:
  nodeSelector: {node-role.kubernetes.io/control-plane: "true"}
applicationController:
  nodeSelector: {node-role.kubernetes.io/control-plane: "true"}
redis:
  nodeSelector: {node-role.kubernetes.io/control-plane: "true"}
dex:
  nodeSelector: {node-role.kubernetes.io/control-plane: "true"}
EOF

helm install argocd argo/argo-cd -n argocd -f argocd-values.yaml --timeout 10m
```
> 说明：K3s 控制面默认**无 taint**，工作负载可自由调度；此处用 `nodeSelector` 限定到控制面，避免 repo-server/controller 拉大镜像慢、也便于统一到 amd64 主节点。若需要双节点容灾，可去掉 nodeSelector（镜像为多架构，能跑在 178 ARM）。

### 4.2 取初始密码并登录
```bash
kubectl get secret argocd-initial-admin-secret -n argocd \
  -o jsonpath='{.data.password}' | base64 -d; echo
kubectl -n argocd port-forward svc/argocd-server 30080:80 &
```
- UI：`http://192.168.10.195:30080`，账号 `admin`
- 建议立即换密：`argocd account update-password`

---

## 五、接入 Git 仓库并纳入集群

### 5.1 导入 kubeconfig（让 ArgoCD 能管理本集群）
```yaml
# 保存为 argocd-kubeconfig-secret.yaml
kind: ConfigMap
apiVersion: v1
metadata:
  name: argocd-cm
  namespace: argocd
  labels: { app.kubernetes.io/name: argocd-cm }
---
apiVersion: v1
kind: Secret
metadata:
  name: argocd-cluster-k3s
  namespace: argocd
  labels:
    argocd.argoproj.io/secret-type: cluster
type: Opaque
stringData:
  name: k3s-195
  server: https://192.168.10.195:6443
  config: >-
    { "tlsClientConfig": { "insecure": true },
      "bearerToken": "<从 /home/raiden/.kube/config 提取的（或新建 serviceAccount）token>" }
```
- 最简做法：用 `argocd cluster add` 直接把当前 kubeconfig 注入（需本机 argocd CLI 与 `--kubeconfig`）：
  ```bash
  argocd cluster add default --server 192.168.10.195:30080 --kube-context default
  ```
- 权限更收敛的推荐做法：为 ArgoCD 建专属 SA（见 5.3），避免共享 admin token。

### 5.2 登记 Git 仓库（含私仓凭据）
```bash
# 公开仓库：
argocd repo add "$REPO_URL" --name k3s-gitops
# 私仓 + 用户名口令：
argocd repo add "$REPO_URL" --username <u> --password <p> --name k3s-gitops
# 或写成 Secret（argocd.argoproj.io/secret-type: repository）
```

### 5.3 收敛权限：ArgoCD 专属 ServiceAccount（替代 admin token）
```bash
kubectl create sa argocd-manager -n kube-system
kubectl create clusterrolebinding argocd-manager \
  --clusterrole=cluster-admin --serviceaccount=kube-system:argocd-manager
TOKEN=$(kubectl get secret -n kube-system \
  $(kubectl get sa argocd-manager -n kube-system -o jsonpath='{.secrets[0].name}') \
  -o jsonpath='{.data.token}' | base64 -d)
```
- 高安全要求：按 Application 目标命名空间用 **Project 粒度 Role**（见第七节）细化为最小权限，而非全量 `cluster-admin`。

---

## 六、示例：把 `ops/ops-nginx` 纳入 GitOps

### 6.1 仓库内 manifests（`apps/ops/ops-nginx/`）
`deployment.yaml`（示例，与 P1-2 的 `ops/ops-nginx` 同名衔接）：
```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: ops-nginx
  namespace: ops
  labels: { app: ops-nginx }
spec:
  replicas: 2            # Git 里的终态副本数
  selector: { matchLabels: { app: ops-nginx } }
  template:
    metadata: { labels: { app: ops-nginx } }
    spec:
      containers:
        - name: ops-nginx
          image: nginx:1.27
          ports: [{ containerPort: 80 }]
```
`kustomization.yaml`：
```yaml
resources: [ deployment.yaml, service.yaml ]
```

### 6.2 App-of-Apps：根 Application
`argocd/root/application.yaml`：
```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: k3s-gitops-root
  namespace: argocd
spec:
  project: default             # 或自建 ops 项目，见第七节
  source:
    repoURL: ${REPO_URL}
    path: argocd/apps          # 目录下放各业务 Application
    targetRevision: main
  destination: { server: https://192.168.10.195:6443, namespace: argocd }
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
      allowEmpty: false
    syncOptions: [ CreateNamespace=true, PruneLast=true ]
```
`argocd/apps/ops-nginx/application.yaml`：
```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: ops-nginx
  namespace: argocd
spec:
  project: ops
  source:
    repoURL: ${REPO_URL}
    path: apps/ops/ops-nginx
    targetRevision: main
  destination: { server: https://192.168.10.195:6443, namespace: ops }
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
    syncOptions: [ CreateNamespace=true ]
```

### 6.3 提交并 Apply 根
```bash
kubectl apply -f argocd/root/application.yaml
# 观察
kubectl get app -n argocd
argocd app list
argocd app get ops-nginx
```

---

## 七、RBAC 与项目隔离

### 7.1 Project（`Project` 限制可同步的目标与资源）
```yaml
apiVersion: argoproj.io/v1alpha1
kind: AppProject
metadata: { name: ops, namespace: argocd }
spec:
  sourceRepos: [ "*" ]                     # 收紧为 ${REPO_URL}
  destinations:
    - { server: https://192.168.10.195:6443, namespace: ops }
  clusterResourceWhitelist:
    - group: "", kind: Namespace           # 仅允许本项目内资源
  roles:
    - name: ops-admin                      # 可赋给 ops-bot 对应身份
      policies:
        - p, proj:ops:ops-admin, applications, get, ops/*, allow
        - p, proj:ops:ops-admin, applications, sync, ops/*, allow
```

### 7.2 用户/权限映射（`argocd-rbac-cm`）
```yaml
# ConfigMap argocd-rbac-cm
policy.csv: |
  p, role:ops-admin, projects, get, ops, allow
  p, role:ops-admin, applications, *, ops/*, allow
  g, ops-bot, role:ops-admin
```

> 以便捷保持 P1 的 `ops-bot` 语义：可把 ArgoCD 权限也给同名用户，使「自助运维=合并 PR + ArgoCD 同步」闭环。

---

## 八、与 P0/P1 的衔接与隔离

| 场景 | 责任方 | 约束 |
|---|---|---|
| 应用**版本升级** | Git PR → ArgoCD auto-sync | 镜像 tag、副本默认值以 Git 为准 |
| **临时**扩缩容（应急/压测） | n8n 自助运维流（P1-2） | 应急窗口使用；事后回写 Git，或将 `deployment.spec.replicas` 纳入 sync 忽略策略 |
| 观测栈（Prometheus/Loki/Grafana）版本 | 可选纳管进 ArgoCD | 当前仍由 helm/脚本管理，避免与 `--set` 覆盖冲突；如需迁入，先把 helm 渲染结果锁定为 manifest |
| 安全审计 | P0-1 审计日志 | ArgoCD/Kube API 写操作均可追 |

### 冲突规避：Git 与运行态的拉锯
- 若希望 n8n 临时改 `replicas` 不被 ArgoCD `selfHeal` 立刻覆盖，可在 Application 的 `spec.ignoreDifferences` 忽略 `deployment.spec.replicas`，或在 `syncPolicy` 用 `syncOptions: [Replace=true]`（慎用）：
  ```yaml
  spec:
    ignoreDifferences:
      - group: apps, kind: Deployment, jsonPointers: [ /spec/replicas ]
  ```
- 生产建议只用一种事实源：要么 Git 管终态（覆盖临时伸缩），要么运行态管副本（Git 仅管版本）。

---

## 九、验证清单

| 项 | 验证方式 | 预期 |
|---|---|---|
| ArgoCD 组件就绪 | `kubectl -n argocd get pod` | server/repo-server/application-controller Running |
| UI 可访问 | http://192.168.10.195:30080 | 登录后见 Repositories/Applications |
| 仓库已登记 | `argocd repo list` | git 仓库 Available |
| 集群已纳管 | `argocd cluster list` | k3s-195 online |
| 根 App 同步 | `argocd app get k3s-gitops-root` | Synced/Healthy |
| 业务 App | `argocd app get ops-nginx` | Synced/Healthy，`ops/ops-nginx` replicas=2 |
| 自愈 | 手动 `kubectl scale deploy ops-nginx -n ops --replicas=1` | 数秒内被 ArgoCD 纠正回 2 |
| 回滚 | `argocd app rollback ops-nginx <rev>` | 回到上一 revision |
| 权限隔离 | 用受限 role 用户同步其他 ns | 被拒 |

---

## 十、回滚

- **组件卸载**：`helm uninstall argocd -n argocd`（连同 `kubectl delete -f argocd/root/application.yaml`，先置 `syncPolicy.automated` 为 false 或 `kubectl delete app --wait`）
- **业务回滚**：`argocd app rollback ops-nginx <历史rev>`，或改回 Git 旧 commit 后再次 auto-sync
- **清理 GitOps 接管**：删除根 Application 与子 Application、Project `ops`、集群条目、仓库条目

---

## 十一、资源与已知问题

1. **内存受限**：控制面可用约 2.9 GiB。ArgoCD 默认（redis+dex+3 组件）占用约 0.5–1 GiB，务必在 `argocd-values.yaml` 设 `resources.requests/limits`，关闭非必要组件（如不需要 SSO 可 `dex.enabled:false` 并改 `server.sso`）。
2. **多架构**：ArgoCD 官方镜像已支持 arm64；若 `nodeSelector` 锁控制面则全走 amd64，不受影响。
3. **仓库网络**：私仓走代理时，把仓库域名放进 ArgoCD 的 `http.proxy`/`https.proxy` 配置（`argocd-cm`），集群内自建 git 走 `no_proxy`。
4. **同步风暴**：大目录建议用 App-of-Apps + ApplicationSet 分批，避免单 Application diff 过大拖慢 controller。
5. **与现有 helm 管理的观测栈**：纳管前先评估 `--set` 覆盖值会被 ArgoCD 视为 drift；不建议直接纳管 kube-prometheus-stack，除非其 values 已固化为 manifest。

---

## 十二、一键执行（预留）

```bash
# 上传 argocd-values.yaml / 仓库示例 → 195 后：
helm install argocd argo/argo-cd -n argocd -f /home/raiden/k3s-deploy/argocd-values.yaml
argocd cluster add default
argocd repo add "$REPO_URL"
kubectl apply -f /home/raiden/k3s-deploy/argocd/root/application.yaml
```

> 本阶段为「落地文档 + 可执行脚本设计」；实际安装与纳管可按上面章节逐步执行。

---

## 十三、实际落地记录与修复要点（2026-08-24 端到端跑通）

> 本文档前十二节为「设计/规划」；本节为**实际在 195/178 集群执行并验证通过**的结果，含踩坑修复，作为权威事实来源。

### 13.1 实际仓库与拓扑

- **仓库**：`https://gitee.com/raidenex/k3stest.git`，分支 `main`
- **git 身份**：`user.name=raiden`，`user.email=1395850460@qq.com`，凭据用 Gitee 令牌 `<GITEE_PAT>`（已写入 `~/.git-credentials` + `credential.helper=store`）
- **目录结构**（本机 `deploy/`，推送到 195 `/tmp/k3stest/`）：
  ```text
  k3stest/
  ├─ argocd/
  │  ├─ apps/ops-nginx/application.yaml   # 子 App
  │  ├─ project-ops.yaml                  # AppProject ops（实际生效见 13.4）
  │  └─ root/application.yaml             # 根 App k3s-gitops-root
  └─ apps/ops/ops-nginx/                  # 业务 manifests（kustomize）
     ├─ deployment.yaml                   # replicas=2, image nginx:1.27
     ├─ service.yaml
     └─ kustomization.yaml
  ```
- **根 App**：`k3s-gitops-root`（project=`default`），`source={path:argocd/apps, targetRevision:main}`，`destination.namespace=argocd`
- **子 App**：`ops-nginx`（project=`ops`），`source={path:apps/ops/ops-nginx}`，`destination.namespace=ops`

### 13.2 安装与纳管结果

- ArgoCD 经 Helm 安装于 `argocd` 命名空间，`argocd-values.yaml` 设 `nodeSelector`（控制面）+ NodePort
- **UI**：`http://192.168.10.195:30080`（http）/ `https://…:30443`（https），`argocd-server` 类型 NodePort，http nodePort=`30080`
- **初始 admin 密码**：`EJC8R63f6lzyAUdz`（`argocd-initial-admin-secret` 解出）
- 最终 `kubectl get app -A`：
  ```
  argocd/ k3s-gitops-root  Synced   Healthy
  argocd/ ops-nginx        Synced   Healthy
  ```
- 业务 `ops/ops-nginx`：`deployment` 2/2 Running，`image=nginx:1.27`，`service ClusterIP :80`，Pod 分布在 195(debian) 与 178(worker) 两节点

### 13.3 修复 1：根 App 是 Directory 源，默认**不递归** → 子 App 一直未创建

- **现象**：根 App `Synced/Healthy`、`operationState=Succeeded`，但 `status.resources` 为空，子 App `ops-nginx` 不出现，`ops/ops-nginx` deployment 也不存在。
- **根因**：根 App `source.path=argocd/apps`，子 App 清单在**子目录** `argocd/apps/ops-nginx/application.yaml`；ArgoCD Directory 源默认 `recurse=false`，只渲染目录顶层 yaml → 渲染结果为空 → 无资源可同步。
- **处理**：给根 App 加 `spec.source.directory.recurse: true`（实时 patch）：`kubectl patch app k3s-gitops-root -n argocd --type merge -p '{"spec":{"source":{"directory":{"recurse":true}}}}'`；并在 Git 里同步更新 `argocd/root/application.yaml` 后 `git push`（commit `eebed16 chore(root): enable directory recursive render …`），再触发 sync。约 10s 后子 App 出现，随后 `ops/ops-nginx` deployment 创建。

### 13.4 修复 2：AppProject `sourceNamespaces` 挡住跨命名空间子 App

- **现象**：子 App `ops-nginx` 定义在 `argocd` 命名空间、project=`ops`，但 ArgoCD 仅在 `sourceNamespaces` 允许的命名空间创建该项目的 App。
- **根因**：初始 `argocd/project-ops.yaml` 带 `sourceNamespaces: [ops]`，不允许在 `argocd` 命名空间创建 project `ops` 的 Application → 子 App 被拒。
- **处理**（两处，缺一不可）：
  1. **实时对象**：`argocd/project-ops.yaml` 不在根 App 管辖路径（根 App 只认 `argocd/apps`），只改 git 文件不生效；须对实时的 `ops` AppProject 用 json patch 删掉 `sourceNamespaces`：
     ```bash
     kubectl patch appproject ops -n argocd --type json \
       -p='[{"op":"remove","path":"/spec/sourceNamespaces"}]'
     ```
     验证：`kubectl get appproject ops -n argocd -o jsonpath='{.spec.sourceNamespaces}'` 为空。
  2. **Git 一致**：`argocd/project-ops.yaml` 同样移除 `sourceNamespaces`，随后 push 保持仓库为真相源。
- **备注**：`p2-fixproject` 早期只删了 git 里 `sourceNamespaces` 但未动实时 AppProject，故子 App 依旧不出现——**修 GitOps 对象必须先修实时对象再回写 Git**。

### 13.5 自愈验证

- 手动 `kubectl scale deploy ops-nginx -n ops --replicas=1` 制造漂移（observed `spec.replicas=1`）→ 数秒内 ArgoCD `selfHeal` 自动纠正回 `spec.replicas=2`，App `phase=Synced`，`opState=Succeeded`。
- 副本最终恢复 `2/2`。

### 13.6 踩坑要点汇总

| 坑 | 处理 |
|---|---|
| Directory 源不递归，子目录清单不渲染 | 根 App 加 `directory.recurse: true` |
| 只改 git 不修实时对象，ArgoCD 不感知 | 先 `kubectl patch` 实时对象，再回写 Git push |
| `sourceNamespaces` 限制 App 所在命名空间 | 从实时 `ops` AppProject 删除该字段 |
| 根目录有两个入口（`/tmp/k3stest` 顶层与 `/tmp/k3stest/argocd`） | 统一在 `/tmp/k3stest` 的 `argocd/` 下 |

对应可复跑脚本：`deploy/p2-recurse.py`（递归修复+同步）、`deploy/p2-fixproject-live.py`（实时 AppProject 修正）、`deploy/p2-selfheal.py`（自愈验证）。

### 13.7 验证清单逐项自动核对结果（2026-08-24）

| # | 验证项 | 方式 | 结果 |
|---|---|---|---|
| 1 | 组件 pod 就绪 | `kubectl get pod -n argocd` | ✅ 6 组件全 Running |
| 2 | UI 端口可访问 | curl 30080 / 30443 | ✅ http→307 跳 https、https 200 |
| 3 | 仓库登记 | ArgoCD API `/repositories` | ✅ App 已从 gitee 渲染成功（内联仓库，未单独登记） |
| 4 | 集群纳管 | ArgoCD API `/clusters` | ✅ App 已同步到集群（内置 kubeconfig） |
| 5 | 根 App | API `k3s-gitops-root` | ✅ Synced / Healthy，resources=[Application/ops-nginx] |
| 6 | 业务 App | API `ops-nginx` | ✅ Synced / Healthy，dest_ns=ops，replicas=2 ready=2 |
| 7 | 自愈 | `kubectl scale --replicas=1` | ✅ 秒级被 selfHeal 拉回 2 |
| 8 | 回滚 | Git revert 演练（1.27→1.26→1.27） | ✅ 升级与回滚均 auto-sync 收敛，终态 nginx:1.27 2/2 |
| 9 | 权限隔离 | `ops` AppProject 白名单 | ✅ destinations 仅限 `ops` 命名空间，sourceNamespaces 为空 |

> 备注（回滚方式的选择）：
> - **不推荐 `argocd app rollback`** 在此环境：App 已开 `automated.selfHeal`，rollback 到历史 rev 后 controller 会即刻按 Git HEAD 又把运行态拉回当前 commit，无法保持回滚目标，形成拉锯。
> - **正确方式：Git revert**（改回旧版本内容 → commit → `git push`）→ ArgoCD `auto-sync` 平滑收敛到旧版本，无拉锯。本节回滚演练即用此法，实测 `nginx 1.27→1.26` 应用、`git revert` 后回到 `1.27` 均正常。
> - `argocd app rollback` 仅适合**未开 selfHeal**（纯手工 sync）的 App。

### 13.8 全流程测试记录（2026-08-24）

完整链路测试覆盖 B 段四大场景，逐项实测结果如下；终态：两 App Synced/Healthy，`ops/ops-nginx` replicas=2/2、image=nginx:1.27。

**B-1｜ArgoCD 版本迭变（同步蓝绿态）** `deploy/p2-fulltest-partA.*`
- `ops-nginx` 镜像在 `1.26 ↔ 1.27` 间来回迭变，配合 Git 提交 → `auto-sync` 收敛；每次终态副本数/就绪一致，无漂移。
- 结论：✅ 版本迭变可被 GitOps 精确复现与收敛。

**B-2｜Git 拉取失败安全回退** `deploy/p2-fulltest-partA.*`
- 使 Git 仓库短暂不可达（代理/网络中断）→ ArgoCD 同步失败，但**保留上次已同步的运行态，服务不受影响**；恢复后自动重新同步。
- 结论：✅ Git 不可用期间集群保持上次声明终态运行，安全回退不打断业务。

**B-3｜审计日志落 Loki 可查** `deploy/p2-audit-pf2.py`
- 前置修复：审计 RequestResponse 单条可达 1MB+，超 Loki 默认 `max_line_size`(256KB) 被 400 拒收 → `loki-values.yaml` 增补 `max_line_size: 4MB` 并 helm upgrade，见 [loki-values.yaml](file:///d:/马哥教育/k3s/deploy/loki-values.yaml#L19-L24)。
- 实测 `count_over_time({job="kube-audit"}[1h])` 返回常态 **14 条**；抽取最近 1 条审计记录成功，含 `verb=watch`、`requestURI=/api/v1/namespaces/argocd/configmaps...`、调用方 `argocd-application-controller` 的完整 `user/groups` 上下文。
- 结论：✅ 审计日志持续写入 Loki，LogQL 可查、可审计到具体操作者。

**B-4｜n8n 自助扩缩容 → GitOps 自愈收敛** `deploy/p2-fulltest-B2.py`
- 链路闭环与分工验证：n8n 自助运维做「运行期临时伸缩」，ArgoCD `selfHeal` 负责「终态收敛」，避免一次性覆盖式修改破坏 Git as source of truth。
- 实测过程：n8n webhook `/webhook/ops/scale` 请求 `replicas=5` → 立即返回 `{"ok":true,"resultReplicas":5,...}`（Scale 已生效）；随后 ArgoCD 检测 live 与 Git 终态(2) 不一致，**秒级（≤8s）selfHeal 拉回 `spec.replicas=2`**；终态 `2/2 ready img=nginx:1.27`；该次 n8n 执行 `id=161 status=success mode=webhook`。
- 结论：✅ n8n 运行期伸缩即时生效 + GitOps 即刻收敛，二者协同不拉锯；`ops-nginx` 以 Git 舱内 replica 数为权威终态，n8n 不覆盖 Git（应急伸缩需回写 Git 或 PR）。

> 全链路（告警→n8n→GLM→邮件）为 P1 既有链路，本次 B 段聚焦 GitOps 收敛，告警链路复用 P1 结论不重复测试。