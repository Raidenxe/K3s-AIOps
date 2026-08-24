# K3s 双节点集群 + kube-prometheus-stack + Loki 监控日志部署文档

> 部署日期：2026-08-24
> 方案参考：
> - [K8s+Helm 部署 kube-prometheus-stack](https://raidenxe.github.io/archives/acc15af9.html)
> - [Full Observability on k3s: kube-prometheus-stack + Loki + Grafana](https://dev.to/dwoitzik/full-observability-on-k3s-kube-prometheus-stack-loki-grafana-oidc-1lec)

本方案采用业界最主流的组合方式：

- **监控（Metrics）**：`kube-prometheus-stack`（Prometheus + Alertmanager + Grafana + Node Exporter + kube-state-metrics + Prometheus Operator）
- **日志（Logs）**：`Loki`（集中式日志存储，SingleBinary 模式）+ `Promtail`（DaemonSet 逐节点采集 Pod 日志）
- **统一可视化**：Grafana（内置 Prometheus 数据源，并配置 Loki 日志数据源）

---

## 一、环境与拓扑

### 1.1 硬件/节点清单

| 角色 | 主机名 | IP | SSH 用户/密码 | 架构 | 系统 | 内存 | 磁盘 |
|---|---|---|---|---|---|---|---|
| control-plane (server) | `debian` | 192.168.10.195 | `raiden` / `<SSH_PASS>` | amd64 (x86_64) | Debian 13 | 10 GiB | 47 GiB 可用 |
| worker (agent) | `worker` | 192.168.10.178 | `raiden` / `<SSH_PASS>` | aarch64 (Raspberry Pi) | Debian 13 | 7.6 GiB | 39 GiB 可用 |

### 1.2 网络与访问

| 项 | 值 | 说明 |
|---|---|---|
| 内网代理 | `http://192.168.10.190:7890` | 拉取 k3s 二进制及 docker.io/quay.io 镜像 |
| k3s API | `https://192.168.10.195:6443` | server 监听 |
| Pod 网段 | `10.42.0.0/16` | flannel VXLAN |
| Service 网段 | `10.43.0.0/16` | ClusterIP |
| flannel VXLAN 端口 | UDP **8472** | 跨节点隧道 |

### 1.3 软件版本

| 组件 | 版本 |
|---|---|
| k3s | v1.36.3+k3s1（双节点一致） |
| kube-prometheus-stack (Helm chart) | prometheus-community/latest（2026-08-24 安装） |
| loki (Helm chart) | grafana/loki（SingleBinary 模式） |
| promtail (Helm chart) | grafana/promtail v6.17.1（Promtail 3.5.1） |
| Helm / kubectl | 预装于 server 节点 |

### 1.4 架构示意

```
Browser (LAN)
    │
    │ NodePort 30030 / 30090 / 30093
    ▼
kube-prometheus-stack (namespace: monitoring)
 ├── Prometheus ───► node-exporter(每节点) / kube-state-metrics / kubelet / apiserver / coredns
 ├── Alertmanager
 ├── Grafana ──► Prometheus（默认）＋ Loki（日志数据源）
 └── Prometheus Operator

Loki (namespace: monitoring)
 ├── loki-0           SingleBinary，本地文件系统持久化 (storageClass: local-path)
 ├── loki-gateway     nginx 网关（读写路由）
 └── promtail         DaemonSet，每节点采集所有容器日志 → Loki
```

---

## 二、部署前置

### 2.1 服务器基础信息核对

在每台节点确认基础环境：

```bash
hostname; uname -a
free -h | head -2
df -h / | tail -1
which curl helm kubectl
```

> 本环境 node 195 内存紧张（约 2.9 GiB 可用），已将监控组件配置了资源限制（见 4.3）。

### 2.2 网络可达性检查

```bash
# 走代理测试内网代理与镜像源
for u in https://registry-1.docker.io/v2/ https://github.com; do
  curl -sS -o /dev/null -w "$u => %{http_code}\n" --max-time 12 "$u"
done
```

> 本环境 `github.com`、`docker.io` **直连超时**，必须配置代理 `192.168.10.190:7890`。`get.k3s.io`、`get.helm.sh` 可直连。

---

## 三、部署 k3s 双节点集群

### 3.1 在 server（195）安装控制面

先写部署脚本并赋权执行。核心命令：

```bash
export http_proxy=http://192.168.10.190:7890
export https_proxy=http://192.168.10.190:7890
export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,.cluster.local,.svc,metadata

sudo bash k3s-server.sh   # 内容见 deploy/k3s-server.sh
```

`k3s-server.sh` 要点：
- `curl -sfL https://get.k3s.io | INSTALL_K3S_EXEC="server --write-kubeconfig-mode 644 --node-ip=192.168.10.195" sh -`
- 为 `k3s.service` 写 systemd drop-in 注入 `HTTP_PROXY/HTTPS_PROXY/NO_PROXY`，使内嵌 containerd 能拉取镜像
- 为 `raiden` 生成 `~/.kube/config`

验证：

```bash
systemctl is-active k3s                       # active
kubectl get nodes -o wide
# debian  Ready  control-plane  v1.36.3+k3s1
```

### 3.2 加入 worker（178）

获取 server 凭据 Token：

```bash
sudo cat /var/lib/rancher/k3s/server/node-token
# K10ad17798e5fbf2b2dd...::server:4f79abf9114...
```

在 worker 上执行：

```bash
sudo env K3S_TOKEN=<TOKEN> K3S_URL=https://192.168.10.195:6443 bash k3s-agent.sh
```

`k3s-agent.sh` 要点：
- `curl -sfL https://get.k3s.io | K3S_URL=https://192.168.10.195:6443 K3S_TOKEN=<TOKEN> K3S_EXEC="agent --node-ip=192.168.10.178" sh -`
- 同样为 `k3s-agent.service` 注入代理

验证集群：

```bash
kubectl get nodes -o wide
# debian   Ready  control-plane  192.168.10.195
# worker   Ready  <none>         192.168.10.178
```

### 3.3 关键排障：跨节点 Pod 网络不通（VXLAN/防火墙）

部署后曾出现 **跨节点 Pod 网络全断**（worker 无法解析 DNS、随后提示拉到的监控组件跨节点访问一律超时）：

- **表象**：`flannel.1` VTEP 互 ping（`10.42.0.0` ↔ `10.42.1.0`）100% 丢包。
- **根因**：worker 节点开启了 **UFW**，默认 INPUT 与 FORWARD 策略为 drop，仅放行 22/80；`10.42.x` 跨节点流量以 UDP 8472（VXLAN）封装到达 worker 时被丢弃，且 cni0↔flannel.1 的转发也被 FORWARD drop 阻断。
- **修复**（在 worker 上）：

```bash
sudo ufw default allow forward
sudo ufw allow 6443/tcp
sudo ufw allow 10250/tcp
sudo ufw allow 8472/udp
sudo ufw allow from 10.42.0.0/16 to 10.42.0.0/16
sudo ufw allow from 10.43.0.0/16 to 10.43.0.0/16
sudo ufw route allow from 10.42.0.0/16 to 10.42.0.0/16
sudo ufw route allow from 10.43.0.0/16 to 10.43.0.0/16
sudo ufw reload
```

修复后验证：

```bash
ping -c2 10.42.1.0   # 在 debian 上 → worker VTEP，0% 丢包
```

> 若 server（195）也装了 UFW 或 nftables，同样需放行 UDP 8472 与 Pod 网段转发。

---

## 四、部署监控 kube-prometheus-stack

本方案使用已生成的 Helm values 文件：`deploy/kube-prometheus-stack-values.yaml`。

### 4.1 添加 Helm 仓库

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo add grafana https://grafana.github.io/helm-charts
helm repo update
```

### 4.2 创建命名空间并安装

```bash
kubectl create namespace monitoring
export KUBECONFIG=/home/raiden/.kube/config
export http_proxy=http://192.168.10.190:7890
export https_proxy=http://192.168.10.190:7890

helm upgrade --install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
  -n monitoring -f kube-prometheus-stack-values.yaml
```

### 4.3 values 关键配置说明

| 配置 | 值 | 说明 |
|---|---|---|
| `prometheus.service.type` / `nodePort` | NodePort / 30090 | 宿主机访问 |
| `grafana.service` | NodePort / 30030 | |
| `alertmanager.service` | NodePort / 30093 | |
| `grafana.adminPassword` | `admin` | Grafana 登录密码 |
| `grafana.sidecar` | enabled + searchNamespace: ALL | 自动加载 Dashboard/数据源 ConfigMap |
| `grafana.additionalDataSources` | Loki @ `http://loki.monitoring.svc.cluster.local:3100` | 预置 Loki 数据源 |
| `prometheus.prometheusSpec.retention` | 7d | 指标保留周期 |
| `prometheus.prometheusSpec.resources` | 内存限制 2Gi | 内存受限环境必需 |
| `kubeEtcd/ControllerManager/Scheduler.enabled` | false | k3s 不暴露这些端点，避免误告警 |

### 4.4 验证

```bash
kubectl get pods -n monitoring
# 关键 Pod 应为 Running：
#   prometheus-kube-prometheus-stack-prometheus-0   2/2   Running
#   kube-prometheus-stack-grafana-xxx               3/3   Running
#   kube-prometheus-stack-alertmanager-0            2/2   Running
#   kube-prometheus-stack-prometheus-node-exporter-xxx  1/1 Running（每节点一个）
#   kube-prometheus-stack-kube-state-metrics-xxx    1/1   Running
#   kube-prometheus-stack-operator-xxx              1/1   Running
```

Prometheus 抓取目标健康检查（本部署结果 **17/17 up**）：

```bash
curl -s http://192.168.10.195:30090/api/v1/targets | jq '.data.activeTargets[]|{health,job}'
```

> 若 node-exporter 报 `bind: address already in use`（9100 端口被宿主机残留服务占用），停用旧服务：`sudo systemctl disable --now node_exporter`。

---

## 五、部署日志 Loki + Promtail

### 5.1 安装 Loki（SingleBinary + 本地存储）

```bash
helm upgrade --install loki grafana/loki -n monitoring -f loki-values.yaml
```

`loki-values.yaml` 关键配置：

| 配置 | 值 | 说明 |
|---|---|---|
| `deploymentMode` | `SingleBinary` | 单二进制，读写合一，适合小集群 |
| `loki.storage.type` | `filesystem` | 本地文件系统（未部署 S3 时可复用 local-path） |
| `loki.auth_enabled` | false | 集群内不鉴权，便于 Promtail 直推 |
| `limits_config.retention_period` | 720h | 日志保留 30 天 |
| `singleBinary.persistence.storageClass` | `local-path` | k3s 自带本地存储 |
| `read/write/backend.replicas` | 0 | 关闭未使用的微服务组件 |
| `lokiCanary/test.enabled` | false | 关闭测试组件 |

### 5.2 安装 Promtail（DaemonSet 采集）

```bash
helm upgrade --install promtail grafana/promtail -n monitoring -f promtail-values.yaml
```

`promtail-values.yaml`：只需指向 Loki 推送地址

```yaml
config:
  clients:
    - url: http://loki.monitoring.svc.cluster.local:3100/loki/api/v1/push
```

Promtail 通过 Kubernetes API 自动发现所有命名空间的所有 Pod 日志，无需逐服务配置。

### 5.3 验证日志入库

```bash
kubectl exec -n monitoring <任意 pod> -- \
  wget -qO- http://loki.monitoring.svc.cluster.local:3100/loki/api/v1/labels
# 返回 ["app","component","container","filename","instance","job","namespace","node_name","pod",...] 即日志已流入

# 查看各 node-exporter 等 Pod 均 Running 即正常
kubectl get pods -n monitoring -o wide
```

### 5.4 关于 Loki 服务地址

- **Grafana 数据源**（已预置）：`http://loki.monitoring.svc.cluster.local:3100`
- Loki 还提供 nginx 网关：`svc/loki-gateway:80`（读写路由），集群内也可直接使用
- 若需从集群外推送，可 `kubectl --namespace monitoring port-forward svc/loki-gateway 3100:80`

---

## 六、访问入口与凭证

在任意局域网设备浏览器访问（NodePort 绑定在各节点 IP 上）：

| 服务 | URL | 凭证 |
|---|---|---|
| **Grafana** | http://192.168.10.195:30030 | `admin` / `admin` |
| **Prometheus** | http://192.168.10.195:30090 | 无 |
| **Alertmanager** | http://192.168.10.195:30093 | 无 |

验证命令：

```bash
curl -I http://192.168.10.195:30030   # 302 → /login
curl -I http://192.168.10.195:30090   # 302 → /graph
curl -I http://192.168.10.195:30093   # 200
```

> 注意：worker（178）有 UFW 且仅放行特定端口，NodePort 访问请统一走 **192.168.10.195**，不要走 178。

---

## 七、部署 n8n 告警智能分析（Alertmanager → n8n → GLM-4.7-Flash）

本节在既有监控栈之上增加“告警智能分析”能力：当 Prometheus 触发告警后，Alertmanager 把告警推送
给 n8n（通过 webhook），n8n 调用免费的 GLM-4.7-Flash 大模型，生成中文智能分析（摘要/根因/影响/处置/
预防），把纯告警通知升级为可执行的运维判断。

### 7.1 架构链路

```
Prometheus ──触发──▶ Alertmanager ──webhook──▶ n8n(webhook) ──HTTP──▶ GLM-4.7-Flash(免费)
                                                   │
                                                   └─返回中文智能分析正文
```

- **n8n**：工作流自动化平台，本文以独立模式（standalone + SQLite）部署，对外暴露 **NodePort 30088**。
- **GLM-4.7-Flash**：智谱免费大模型，OpenAI 兼容端点 `https://open.bigmodel.cn/api/paas/v4`。
- **链路对外地址**（走 192.168.10.195）：
  - n8n 编辑器：http://192.168.10.195:30088
  - n8n webhook：http://192.168.10.195:30088/webhook/alertmanager

### 7.2 部署 n8n

```bash
export KUBECONFIG=/home/raiden/.kube/config
export http_proxy=http://192.168.10.190:7890 https_proxy=http://192.168.10.190:7890
export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,.cluster.local,.svc

kubectl create namespace n8n
helm repo add n8n https://helm.n8n.io
helm upgrade --install n8n oci://ghcr.io/n8n-io/n8n-helm-chart/n8n \
  -n n8n -f deploy/n8n-values.yaml
```

> 说明：实际镜像仓库为 `docker.n8n.io/n8nio/n8n:stable`，官方 chart 已适配。

### 7.3 n8n values 关键配置（`deploy/n8n-values.yaml`）

| 配置 | 值 | 作用 |
|---|---|---|
| `database.type` | `sqlite`（standalone） | 单主内存/文件库，无需外部 PG，适合轻量部署 |
| `service.type / port` | NodePort 30088 | 对外暴露编辑器与 webhook |
| `N8N_ENCRYPTION_KEY` | 固定值（`<N8N_ENCRYPTION_KEY>`） | **必须保持固定**，否则凭据加密解不开 → 启动报 `Mismatching encryption keys` |
| `GLM_API_KEY` / `GLM_BASE_URL` / `GLM_MODEL` | BigModel key / `.../paas/v4` / `glm-4.7-flash` | 供工作流 HTTP 节点读取 `$env.*` |
| `N8N_PUBLIC_API_DISABLED` | `false` | 启用公共 REST API 便于脚本激活工作流 |
| `N8N_SECURE_COOKIE` | `false` | HTTP（非 HTTPS）环境下 UI 登录 / API 会话才可用 |
| `N8N_BLOCK_ENV_ACCESS_IN_NODE` | `false` | 允许节点表达式访问 `$env`，工作流才能读到 GLM 相关环境变量 |

> 加密密钥写入 `secretRefs.env.N8N_ENCRYPTION_KEY`，升级/重启不要改动该值，避免历史凭据无法解密。

### 7.4 告警分析工作流（`deploy/n8n-alert-flow.json`）

工作流含两个节点：

1. **接收告警**（webhook，`POST /alertmanager`）：`responseMode: lastNode` —— webhook 响应直接返回
   最后一个节点（GLM）的输出，便于测试与后续被回调方消费。
2. **GLM智能分析**（HTTP Request → GLM `/chat/completions`）：
   - URL：`{{ $env.GLM_BASE_URL }}/chat/completions`，Header 带 `Bearer {{ $env.GLM_API_KEY }}`
   - Body：`messages` 含系统人设（资深 K8s/DevOps 告警分析专家）+ 用户告警 JSON（`$json.body`）
   - 输出结构：中文分点的告警摘要 / 可能根因 / 影响范围 / 处置建议 / 预防措施
   - `retryOnFail: true`、`maxTries: 4`、`waitBetweenTries: 15000`：应对免费模型偶发 **429** 限流
   - `onError: continueRegularOutput`：即使多次重试仍失败，也把错误以 JSON 返回（webhook 恒 200，避免
     Alertmanager 对 n8n 发起无效重试风暴）

导入并激活（webhook 需 `active=true` 才会注册路由）：

```bash
POD=$(kubectl get pod -n n8n -o jsonpath='{.items[0].metadata.name}')
kubectl cp deploy/n8n-alert-flow.json n8n/$POD:/tmp/alert-flow.json
kubectl exec -n n8n $POD -- n8n import:workflow --input=/tmp/alert-flow.json
kubectl delete pod -n n8n $POD            # 重启以注册 webhook 路由
kubectl rollout status deploy/n8n-main -n n8n --timeout=300s
```

> standalone 模式不支持 CLI 的 `--activeState=fromJson`，需登录后经内部 API 用 `versionId` 激活。
> 工作流 JSON 必须带顶层 `id`、webhook 节点必须带 `webhookId`，否则 SQLite 导入报错 / 路由不注册。
> 推荐直接运行 `deploy/reimport-webhookid.py` 一键完成“上传→重启→激活→验证”。

### 7.5 Alertmanager 告警转发到 n8n（`deploy/kube-prometheus-stack-values.yaml`）

默认 receiver 指向 n8n 分析 webhook：

```yaml
alertmanager:
  config:
    route:
      receiver: 'n8n-alert-analyze'        # 默认接收器指向 n8n
    receivers:
      - name: 'n8n-alert-analyze'
        webhook_configs:
          - url: 'http://192.168.10.195:30088/webhook/alertmanager'
            send_resolved: false
      - name: 'null'                        # Watchdog 等内部告警走空接收器
```

改值后重载：

```bash
helm upgrade --install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
  -n monitoring -f deploy/kube-prometheus-stack-values.yaml
```

### 7.6 端到端验证

**① 人工推送一条告警到 Alertmanager（真实触发路径）：**

```bash
curl -X POST http://192.168.10.195:30093/api/v2/alerts \
  -H 'Content-Type: application/json' -d '[{
    "labels":{"alertname":"DemoDiskPressure","namespace":"monitoring","severity":"warning"},
    "annotations":{"summary":"节点磁盘将满","description":"磁盘使用率达 92%，存在写入失败风险"},
    "startsAt":"2026-08-24T14:00:00Z"}]'
```

**② 查看 n8n 是否新增一次执行（工作流 ID `9f7c3e2a-...`）：**

```bash
# 浏览器登录 n8n，左侧“执行（Executions）”页签查看最新记录
# 或脚本 deploy/test-am-to-n8n.py 一键完成“推告警→读 n8n 执行→取 GLM 输出”
```

**③ 直接调用 webhook 验证 GLM 分析**（等价于 AM 转发，便于隔离排障）：

```bash
curl -X POST http://192.168.10.195:30088/webhook/alertmanager \
  -H 'Content-Type: application/json' \
  -d '{"version":"4","status":"firing",
       "groupLabels":{"alertname":"KubePodCrashLooping"},
       "commonLabels":{"alertname":"KubePodCrashLooping","namespace":"monitoring","severity":"critical"},
       "commonAnnotations":{"summary":"Pod反复崩溃","description":"prometheus-app-0 处于 CrashLoopBackOff，反复崩溃重启"},
       "alerts":[{"status":"firing",
         "labels":{"alertname":"KubePodCrashLooping","namespace":"monitoring","pod":"prometheus-app-0","severity":"critical"},
         "annotations":{"summary":"Pod反复崩溃","description":"prometheus-app-0 多次崩溃重启，处于 CrashLoopBackOff 状态，请立即排查"},
         "startsAt":"2026-08-24T10:00:00Z"}]}'
```

返回 `200`，`body.choices[0].message.content` 即为 GLM 智能分析正文（截取）——**链路打通验证样例**：

```text
基于提供的 Prometheus Alertmanager 告警 JSON，分析如下：
1. 告警摘要：监控命名空间(monitoring)下的 prometheus-app-0 Pod 处于 CrashLoopBackOff 状态……
2. 可能根因：应用代码异常退出 / 配置文件错误或环境变量缺失 / 依赖服务连接失败 /
   资源限制不足导致 OOM / 健康检查配置不当。
3. 影响范围：服务中断；若为核心组件可能影响整个 monitoring 命名空间下的其他工作负载。
4. 处置建议：kubectl logs/describe 定位报错，必要时 delete pod 触发重建，按日志修复。
5. 预防措施：合理配置 Liveness/Readiness Probe、设置资源 Requests/Limits、
   日志接入 Loki 便于排查、用 ConfigMap/Secret 管理配置。
```

### 7.7 GLM-4.7-Flash 免费额度限流的处理

**限流现象（本环境实测）**

- 免费模型对调用频率敏感：短时间连续调用即返回 HTTP `429`，错误码 `1305`（“该模型当前访问量过大，请您稍后再试”）。
- 限流以**出口 IP / 时间窗**为统计维度：本集群 n8n 走代理 `192.168.10.190:7890` 出去，出口 IP 固定，
  更容易触发并发限流；且直接调 GLM API 与 n8n 内调用会共享同一限流额度，测试脚本频繁触发会更早撞墙。
- 实测：`retryOnFail/maxTries:4/waitBetweenTries:15000`（约 1 分钟重试窗口）只能覆盖**短促**限流；
  若限流持续数分钟（高峰期），仍可能重试尽后失败。

**失败后的实际行为（重要）**

- 工作流 GLM 节点 `onError: continueRegularOutput`：多次重试仍失败时，不中断执行，而是把错误 JSON
  作为节点输出返回 → **webhook 恒返回 200**，避免 Alertmanager 对 n8n 产生无效重试风暴（AM 的
  `repeat_interval:1h` 本来也不会高频率重发）。
- 代价是：**此时返回的是 `{"error":{"message":"...status code 429"...}}`，并非分析正文**。也就是说告警
  分析在限流时会“静默降级”为错误对象，需结合 n8n 执行记录判断是否真正拿到了分析结果。

**缓解与兜底建议（按成本从低到高）**

1. **降低告警触发频率**：在 Alertmanager `route` 调大 `group_interval` / `repeat_interval`，减少 Webhook
   送入 n8n 的告警条数；对非关键告警（`severity=warning`）可先抑制（如 `inhibit_rules` 已对
   warning/info 做了抑制）。
2. **关键告警与低优先告警分级**：route 拆两个 receiver——critical 直接走分析 webhook，warning/info
   可合并或给更低优先级，控制同时落入模型的并发。
3. **工作流加“降级模板”兜底节点**：在 GLM 节点后用 `IF` 判断输出是否含 `choices`/报错，若为 429 错误
   则返回一段固定提示（“GLM 限流，本告警未生成智能分析，请人工查看原始告警”），让下游/日志语义清晰，
   而不是拿到难读的 Axios 错误对象。
4. **升高可用性**：额度允许时切换较大的付费模型（仅改 `GLM_MODEL`，如 `glm-4-plus` 等），或改为调用
   已购额度的同系列模型；也可引入简单队列削峰（n8n 队列模式 + Redis）。
5. **排障时的等待策略**：脚本连续命中 429（如 `deploy/scan-glm-success.py`）说明当前在限流，请停下
   等待一段时间再测；验证链路是否打通优先用一次“冷启动”请求，成功后勿立刻连环触发。

### 7.8 n8n 访问入口

| 服务 | URL | 凭证 |
|---|---|---|
| n8n 编辑器 | http://192.168.10.195:30088 | `admin@k3s.local` / `<N8N_PASSWORD>` |
| n8n webhook | http://192.168.10.195:30088/webhook/alertmanager | 无（POST） |

> 相关脚本位于 `deploy/`：`reimport-webhookid.py`、`end-to-end-full-test.py`、`test-am-to-n8n.py`、
> `webhook-glm-test.py`、`read-glm-resolved.py`、`scan-glm-success.py`、`verify-email-exec.py`。

### 7.9 邮件通知（GLM 分析结果发送到 163 邮箱）

在 GLM 分析之后追加“发送告警邮件”节点，把原始告警 + 分析正文投递到 `<SMTP_EMAIL>`。

**发送账号（SMTP）：**

| 项 | 值 |
|---|---|
| 服务器 / 端口 | `smtp.163.com` / `465`（SSL） |
| 发件人 / 收件人 | `<SMTP_EMAIL>` → `<SMTP_EMAIL>` |
| 认证 | 163 登录邮箱 + **SMTP 授权码**（在 163 邮箱设置中开启 SMTP 生成，非登录密码） |

**n8n 侧是怎么做的：**

1. **创建 SMTP 凭据**：通过 n8n 内部 API 程序化创建（type=`smtp`，name=`163-SMTP-告警`，id 见
   `deploy/create-smtp-cred.py`），避免在 UI 手输敏感信息。凭据数据加密后存于 n8n DB。
2. **工作流追加节点**：`n8n-nodes-base.emailSend`（typeVersion 1，凭据 `smtp`），配置：
   - `fromEmail` / `toEmail` = `<SMTP_EMAIL>`
   - `subject` = `【K3s告警分析】<alertname>`（取自 webhook 原始 body 的 `commonLabels/groupLabels.alertname`）
   - `text` 正文 = 原始告警 JSON（`$('接收告警').first().json.body`）+ `===== GLM 智能分析 =====` +
     GLM 正文（`$json.choices[0].message.content`）
   - 若 GLM 因限流未返回 `choices`，用 `JSON.stringify($json)` 降级为错误说明，邮件仍照常发出
   - `onError: continueRegularOutput`：SMTP 异常不使整个工作流/webhook 失败
3. 重新导入、重启、激活：`python deploy/reimport-webhookid.py`（一键上传→重启→激活→触发模拟告警）。

**验证（模拟告警已实测）：**

推送 `KubePodCrashLooping` 模拟告警后，webhook 返回 **200**，邮件节点输出：

```json
{"accepted":["<SMTP_EMAIL>"],"rejected":[],
 "response":"250 Mail OK queued ...","messageId":"<e62f007b-...@163.com>",
 "envelope":{"from":"<SMTP_EMAIL>","to":["<SMTP_EMAIL>"]}}
```

n8n 执行记录显示三节点顺序执行（接收告警 → GLM智能分析 → 发送告警邮件），`emailSend` 节点输出中
`accepted=[收件邮箱]`、`250 Mail OK queued` 即表示网易服务器已接收并排队，邮件成功投递。

> 提示：邮件正文是否包含完整的 AI 分析，取决于当前免费模型是否命中 429 限流（见 7.7）；
> 即便限流，邮件也会以“精简告警 + 可读的降级模板”送达，不会出现巨型错误对象、更不会丢告警。

### 7.10 告警模板优化（精简告警 + 限流降级兜底）

为避免“整个 Alertmanager 原始 JSON（经大量转义）直接作为 GLM 入参、以及限流时把巨型 `AxiosError`
塞进邮件”的粗糙体验，工作流做了如下优化。

**优化后的节点链：**

```
接收告警(webhook)
  → 精简告警(Code)       提取关键字段：receiver/status/alertname/severity/namespace/summary/description/startsAt
  → GLM智能分析(HTTP)    只把精简字段发给 glm-4.7-flash
  → GLM是否成功(If)      判断 $json.choices 是否非空（是否命中 429）
     ├─ true  → 用 GLM 分析正文
     └─ false → 降级分析(Code)：生成可读的中文处置模板
  → 发送告警邮件(emailSend)：正文 = 精简告警概览 + 分析正文（GLM 或降级模板）
```

- **精简告警**：`Code` 节点（`runOnceForEachItem`，用 `$input.item.json` / `$('精简告警').item.json`，
  不可用 `.first()`）从 webhook body 取 `alerts[0]` 与 `commonLabels` 重组为紧凑对象，显著减小 GLM 请求体。
- **限流识别**：`If` 节点（typeVersion 2，`$json.choices` 不为空）判断 GLM 是否返回有效分析。
- **降级模板**：命中 429 时，`Code` 节点按精简告警字段生成固定中文处置建议（摘要/逐级排查/升级机制），
  不再把 `AxiosError` 原文抛给用户。

**验证（真实 Alertmanager 告警 `InfoInhibitor` 触发，执行 #82 success）：**

- `GLM智能分析` 命中 429 → `GLM是否成功` 走 false → `降级分析` 生成了“告警摘要 / 基础处置建议 / 后续”的中文模板。
- `发送告警邮件` 输出 `accepted:[<SMTP_EMAIL>]`、`250 Mail OK queued`，邮件送达。
- 节点注意点：`If` 节点 n8n 2.35 可用类型为 `1, 2, 2.1, 2.2, 2.3`（不支持 `1.2`）；`Code` 节点
  `runOnceForEachItem` 模式下禁止 `.first()`。

---

## 八、使用说明

### 8.1 Grafana 视图

- **Dashboard**：自带 K8s 集群、Node、Pod、容器等成熟面板
- **数据源**：`Prometheus`（默认）+ `Loki`（日志，Explore 中切换数据源查询日志）
- **日志查询示例**（LogQL）：

```logql
{namespace="monitoring"} |= "error"
{job="k8s", namespace=~"kube-system|monitoring"}
sum(rate({job="k8s"}[5m])) by (namespace)
```

### 8.2 常用运维命令

```bash
export KUBECONFIG=/home/raiden/.kube/config

# 查看所有观测组件
kubectl get pods -n monitoring -o wide

# 查看指标抓取目标
kubectl get -n monitoring servicemonitors,probes,podmonitors

# Loki 日志实时查看
kubectl logs -n monitoring deploy/promtail

# 重启 Grafana 前查看数据源
kubectl logs -n monitoring -l app.kubernetes.io/name=grafana
```

```bash
# 重新加载某 release（改 values 后）
helm upgrade --install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
  -n monitoring -f kube-prometheus-stack-values.yaml
helm upgrade --install loki grafana/loki -n monitoring -f loki-values.yaml
helm upgrade --install promtail grafana/promtail -n monitoring -f promtail-values.yaml
```

### 8.3 卸载

```bash
helm uninstall -n monitoring kube-prometheus-stack loki promtail
kubectl delete namespace monitoring
```

---

## 九、故障排查速查

| 现象 | 排查方向 |
|---|---|
| node-exporter 9100 端口冲突 | 停用宿主机旧 `node_exporter.service` |
| 跨节点 Pod 不通 / DNS 超时 | 检查 flannel VXLAN（UDP 8472）与各节点 UFW/nftables 转发 |
| 个别监控 Pod 长期 Pending/ErrImagePull | 确认 k3s 服务代理注入成功，镜像可拉取 |
| loki-gateway 报 `host not found in resolver` | 启动早期 CoreDNS 未就绪的竞态，删除 Pod 等待重建即可 |
| promtail `error sending batch ... deadline exceeded` | 多为跨节点网络（同上），优先排查防火墙 |
| Grafana 数据源连不上 Loki | 确认 `loki` 或 `loki-gateway` Service 存在且 Pod Running |
| n8n 启动报 `Mismatching encryption keys` | 升级时改变了 `N8N_ENCRYPTION_KEY`；恢复为初始值并重启 |
| n8n webhook 返回 `not registered`(404) | 工作流未激活或缺 `webhookId`；用 `reimport-webhookid.py` 重建并激活 |
| n8n 调用 GLM 返回 429 / 1305 | 免费模型限流；工作流已内置重试，稍候再测或用 `scan-glm-success.py` 看历史成功样例 |
| n8n UI 无法登录(HTTP) | 需 `N8N_SECURE_COOKIE=false`，否则 Secure cookie 在 http 下不生效 |

---

## 十、生产环境优化建议

- **持久化**：当前 Prometheus 与 Loki 使用 `local-path`/默认存储；生产建议对接 Longhorn 或外部 S3（Loki 可改 `loki.storage.type=s3` + GCS/MinIO/Garage），避免单节点数据丢失
- **告警**：配置 Alertmanager 的 `route/receivers`（邮件/钉钉/Webhook），并自定义 PrometheusRule
- **访问控制**：K8s NodePort 适合小规模；生产建议 Ingress + 域名 + TLS，并为 Grafana 启用 OIDC 统一认证
- **资源与保留期**：按规模调整 Prometheus `retention` 与 Loki `retention_period`、ingestion 限速
- **Nodes 一致性**：本环境 worker 为 ARM（树莓派），注意确保所用镜像有 arm64 变体

---

## 十一、附录：本次部署实际信息

- k3s 版本：`v1.36.3+k3s1`（两节点一致，长期 stable channel）
- 命名空间：`monitoring`
- 关键资源：
  - `svc/kube-prometheus-stack-grafana` NodePort 30030
  - `svc/kube-prometheus-stack-prometheus` NodePort 30090
  - `svc/kube-prometheus-stack-alertmanager` NodePort 30093
  - `svc/loki` ClusterIP:3100（日志直推地址）
  - `svc/loki-gateway` ClusterIP:80（nginx 网关）
  - `svc/n8n-main` NodePort 30088（告警智能分析：n8n 编辑器 + webhook）
- 已预置 Grafana Loki 数据源，开箱即可 Explore 日志
- Prometheus 抓取目标：17/17 healthy up
- 全部配套脚本与 values 文件位于 `deploy/` 目录