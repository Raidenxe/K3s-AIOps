# K3s 智能运维平台改造 · P0+P1 落地文档

- 日期：2026-08-24
- 适用范围：K3s 双节点（195 控制面 / 178 worker ARM），monitoring + n8n 现有观测链路之上
- 目标：把“被动监控”升级为“主动智能分析”，补齐感知层审计能力、决策层资源管理与根因分析
- 对应工件全部位于 `deploy/`：`audit-policy.yaml`、`headlamp.yaml`、`n8n-alert-flow-enhanced.json`、`ops-bot-sa.yaml`、`apply-p0p1.py`，以及改动后的 `n8n-values.yaml`

---

## 一、范围与优先级

| 阶段 | 改造项 | 模块 | 工件 | 说明 |
|---|---|---|---|---|
| **P0** | K8s API 审计日志 → Loki | 感知·事件审计 | `audit-policy.yaml` | API Server 审计持久化，供安全审计与根因分析 |
| **P0** | Headlamp 资源管理 UI | 决策·可视化 | `headlamp.yaml` | 日常 K8s 资源管理界面 |
| **P1** | n8n 根因分析增强（自动查 Prometheus+Loki） | 决策·AI根因 | `n8n-alert-flow-enhanced.json` | 告警→自动取指标/日志→喂 LLM→邮件 |
| **P1** | n8n 自助运维流（扩缩容/重启，含审批） | 决策·自动化 | `ops-bot-sa.yaml` + 工作流模板 | 受控、可审计的标准化操作 |

> P2（ArgoCD GitOps）、P3（AWX）不在本次范围；决策依据见评估结论（资源受限：AWX 硬件不满足，LLM 建议云端）。

---

## 二、P0-1：开启 K3s API Audit Logging 并入 Loki

### 2.1 原理
K3s 将 `--kube-apiserver-arg` 透传给 kube-apiserver，通过 `audit-policy-file` 控制审计等级，`audit-log-path` 落盘；再由 Promtail 以 Job 方式采集该日志文件推入 Loki。

### 2.2 审计策略 `deploy/audit-policy.yaml`
- 敏感操作（`pods/exec`、`attach`、`portforward`）→ **RequestResponse**（含请求/响应体）
- 写操作（`create/update/patch/delete`）→ **RequestResponse**
- 读操作（`get/list/watch`）→ **Metadata**
- 兜底 → Metadata（保证审计完整）
- 通过 `omitStages: [RequestReceived]` 压缩体量

### 2.3 在 server（195）启用
```bash
# 1) 拷贝策略
sudo install -m 0644 /home/raiden/k3s-deploy/audit-policy.yaml \
  /etc/rancher/k3s/k3s-audit-policy.yaml

# 2) 追加 k3s 配置（幂等）
CONF=/etc/rancher/k3s/config.yaml; [ -f $CONF ] || touch $CONF
grep -q 'audit-policy-file' $CONF || printf '
kube-apiserver-arg:
  - audit-log-path=/var/log/kubernetes/audit/audit.log
  - audit-log-maxsize=100
  - audit-log-maxbackup=5
  - audit-policy-file=/etc/rancher/k3s/k3s-audit-policy.yaml
' >> $CONF

# 3) 建目录并重启（重启期间 API 短暂不可用，属预期）
sudo mkdir -p /var/log/kubernetes/audit
sudo systemctl restart k3s
sudo systemctl is-active k3s
tail -n 3 /var/log/kubernetes/audit/audit.log   # 应看到 JSON 审计行
```

### 2.4 Promtail 采集审计日志
`deploy/promtail-values.yaml` 追加（幂等，`grep -q kube-audit $V || printf ... >> $V`）：
```yaml
extraVolumes:
  - name: kube-audit
    hostPath:
      path: /var/log/kubernetes/audit
extraVolumeMounts:
  - name: kube-audit
    mountPath: /var/log/kubernetes/audit
config:
  snippets:
    extraScrapeConfigs: |
      - job_name: kube-audit
        static_configs:
          - targets: [localhost]
            labels:
              job: kube-audit
              __path__: /var/log/kubernetes/audit/audit.log
        pipeline_stages:
          - json:
              expressions:
                verb: verb
                objectRef_name: objectRef.name
```
> ⚠️ 校验：`helm show values grafana/promtail | grep -cE 'extraVolumeMounts|extraScrapeConfigs'` 应 ≥2。hostPath 仅 Server 节点存在该目录；如遇 arm64 worker 挂载空目录报错，用 `nodeSelector` 限定 Job 到 label `node-role.kubernetes.io/control-plane`。

```bash
helm upgrade --install promtail grafana/promtail -n monitoring \
  -f /home/raiden/k3s-deploy/promtail-values.yaml
```

### 2.5 验证
```bash
# Loki 能查到 kube-audit job
curl -s 'http://loki-gateway.monitoring:80/loki/api/v1/labels' | grep audit
# 或 Grafana Explore → 数据源 Loki，查询 {job="kube-audit"} |= "create"
```

---

## 三、P0-2：部署 Headlamp（资源管理 UI）

### 3.1 使用 `deploy/headlamp.yaml`（单文件多文档）
- Namespace `headlamp` + SA + ClusterRoleBinding(cluster-admin) + Deployment + NodePort Service
- `arg --insecure` + in-cluster 模式；镜像为多架构（含 arm64）
- NodePort **30089**

```bash
kubectl apply -f /home/raiden/k3s-deploy/headlamp.yaml
kubectl rollout status deploy/headlamp -n headlamp --timeout=120s
# 访问 http://192.168.10.195:30089
```

### 3.2 说明
- v0.30.0 为示例 tag，部署前确认最新版：`curl -s --proxy http://192.168.10.190:7890 https://api.github.com/repos/headlamp-k8s/headlamp/releases/latest | grep tag_name`
- 演示环境绑 cluster-admin；生产建议按需改为受限 Role。

---

## 四、P1-1：n8n 根因分析增强（自动查 Prometheus + Loki）

### 4.1 改造思路
在原工作流 `精简告警 → 是否Info告警` 之后，新增一个 **“查询并汇总上下文”** Code 节点，用 `this.helpers.httpRequest` 同步查询：
1. **Prometheus** `GET /api/v1/query`，按告警 namespace 拼 CPU 使用率 PromQL
2. **Loki** `GET /loki/api/v1/query_range`，按告警 namespace + alertname 拉最近 30 条日志

再把 `{alert, metrics, logs}` 作为上下文传给 GLM 做根因分析。这样把“被动告警”变成“有证据的主动根因”。

```text
接收告警 → 精简告警 → 是否Info告警 →(非info)→ 查询并汇总上下文 → GLM智能分析
                                                    │                │
                                     GLM是否成功 ←─────┘  成功→发送告警邮件
                                                    │
                                                    失败→降级分析→发送告警邮件
```

### 4.2 环境变量（`deploy/n8n-values.yaml` 已追加）
```yaml
- name: PROM_URL
  value: "http://kube-prometheus-stack-prometheus.monitoring:9090"
- name: LOKI_URL
  value: "http://loki-gateway.monitoring:80"
```
> 集群内访问走 `no_proxy`（10.0.0.0/8、.cluster.local），不会误走代理。

### 4.3 关键节点说明（`deploy/n8n-alert-flow-enhanced.json`，覆盖原工作流 ID `...0a1`）
- **查询并汇总上下文**（Code v2，`runOnceForAllItems`）：使用 `await this.helpers.httpRequest(...)` 顺序查询指标与日志，输出 `{alert, metrics, logs}`。
- **GLM智能分析**：user content 改为 `JSON.stringify($json)`（即整个上下文）；system prompt 强调“结合指标与日志证据”。
- **降级分析**：限流(429/code 1305)时输出基础处置建议，并附已采集的 PromQL 与指标/日志条数，方便人工到 Grafana 复核。
- 模型沿用 **glm-4-flash**（`$env.GLM_MODEL`）。

### 4.4 部署与激活
```bash
helm upgrade --install n8n oci://ghcr.io/n8n-io/n8n-helm-chart/n8n \
  -n n8n -f /home/raiden/k3s-deploy/n8n-values.yaml
# 上传 + import + 激活：见 apply-p0p1.py 的 flow 步骤（或用既有 reimport-webhookid.py 流程改 JSON 路径）
```

---

## 五、P1-2：n8n 自助运维流（扩缩容 / 重启，含 RBAC）

### 5.1 身份：`deploy/ops-bot-sa.yaml`
- Namespace `ops` + SA `ops-bot`
- ClusterRole `ops-bot-readonly-ops`（最小权限）：可读 Pod/Deployment/Node，可对 Deployment 做 `patch/update/scale`；**不**授予 delete/exec
- 重启采用 `patch Deployment annotation(kubectl.kubernetes.io/restartedAt)`，避免直接删 Pod

```bash
kubectl apply -f /home/raiden/k3s-deploy/ops-bot-sa.yaml
# 取 token（注入 n8n 环境变量 OPS_SA_TOKEN / KUBE_API）
TOKEN=$(kubectl get secret -n ops \
  $(kubectl get sa ops-bot -n ops -o jsonpath='{.secrets[0].name}') \
  -o jsonpath='{.data.token}' | base64 -d)
echo "$TOKEN"
```

### 5.2 落地实施要点与修复记录（2026-08-24 端到端跑通）

已按 `deploy/ops-scale-flow.json`（工作流 ID `...00d1`）实际跑通 **Webhook(ops/scale) → 解析参数 → 调用KubeAPI扩缩容 → 邮件通知 → 汇总校验**，`spec.replicas` 由 1→5 成功生效、邮件送达。期间遇到并修复两个关键问题：

**修复 1：n8n Code 沙箱禁用 Node `https` 内置模块**
- 现象：Code 节点执行报 `Module 'https' is disallowed [line 1]`，节点整段失败；配合 `onError: continueRegularOutput` 兜底输出 `{json:{error:...}}`，下游读到 `raw` 为 `undefined`，汇总显示 `detail:"undefined"`。
- 原因：n8n Code 节点在受限沙箱运行，默认不加载 `https` 等内置模块。
- 处理：改用 n8n 自带的 `this.helpers.httpRequest(...)` 发 `PATCH .../scale`（与 P1-1 “查询并汇总上下文”节点同款写法）。请求体以**字符串 + `json:false`** 传参，并显式头 `Content-Type: application/strategic-merge-patch+json` 与 `Authorization: Bearer <OPS_SA_TOKEN>`；`rejectUnauthorized:false` 兜底。

**修复 2：k3s apiserver 自签证书被 TLS 校验拒**
- 现象：切到 httpRequest 后报 `self-signed certificate in certificate chain`，`spec.replicas` 未变化。
- 原因：k3s apiserver 用自签 CA，`this.helpers.httpRequest` 的 `rejectUnauthorized:false` 未被透传生效。
- 处理：在 `deploy/n8n-values.yaml` 的 `config.extraEnv` 注入 `NODE_TLS_REJECT_UNAUTHORIZED=0`（进程级关闭 TLS 校验），然后 `helm upgrade --install n8n ... -f n8n-values.yaml` 生效。

> 补充约定：`KUBE_API` 必须用节点 IP `https://192.168.10.195:6443`，**不要**用 ClusterIP `10.43.0.1`（n8n pod 内不可达，会超时）。`OPS_SA_TOKEN` 用 5.1 生成的 ops-bot token。授权：`kubectl auth can-i patch deployments/scale --as=system:serviceaccount:ops:ops-bot -n ops` → `yes`。

```bash
# 重推 API 调用 Code 节点（基于 this.helpers.httpRequest 的最新版）并激活
python reimport-ops-workflow.py
# 端到端自检：扩缩容 1→5 并邮件通知
python probe-scale.py
```

### 5.3 工作流设计（参考模板，最终以 `ops-scale-flow.json` 为准）
```json
// 扩缩容自助流：Webhook(ops/scale) → 解析参数(deployment,namespace,replicas)
//               → 审批(手动确认) → HTTP PATCH scale → 结果通知(邮件/Webhook)
{
  "nodes": [
    { "name": "接收请求", "type": "n8n-nodes-base.webhook", "typeVersion": 2,
      "id": "<SSH_PASS><SSH_PASS>-<SSH_PASS>-<SSH_PASS>-<SSH_PASS>-<SSH_PASS><SSH_PASS>00c1", "position": [0,0],
      "parameters": { "httpMethod": "POST", "path": "ops/scale", "responseMode": "lastNode" } },
    { "name": "审批", "type": "n8n-nodes-base.wait", "typeVersion": 1,
      "id": "<SSH_PASS><SSH_PASS>-<SSH_PASS>-<SSH_PASS>-<SSH_PASS>-<SSH_PASS><SSH_PASS>00c2", "position": [240,0],
      "parameters": { "resume": "webhook" } },
    { "name": "调用KubeAPI扩缩容", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2,
      "id": "<SSH_PASS><SSH_PASS>-<SSH_PASS>-<SSH_PASS>-<SSH_PASS>-<SSH_PASS><SSH_PASS>00c3", "position": [480,0],
      "parameters": { "method": "PATCH",
        "url": "={{ $env.KUBE_API }}/apis/apps/v1/namespaces/{{ $json.namespace }}/deployments/{{ $json.deployment }}/scale",
        "sendHeaders": true,
        "headerParameters": { "parameters": [
          {"name":"Authorization","value":"=Bearer {{ $env.OPS_SA_TOKEN }}"},
          {"name":"Content-Type","value":"application/strategic-merge-patch+json"}]},
        "sendBody": true, "specifyBody": "json",
        "jsonBody": "={{ JSON.stringify({ spec: { replicas: {{ $json.replicas }} } }) }}",
        "options": { "timeout": 3<SSH_PASS> } } },
    { "name": "通知", "type": "n8n-nodes-base.emailSend", "typeVersion": 1,
      "id": "<SSH_PASS><SSH_PASS>-<SSH_PASS>-<SSH_PASS>-<SSH_PASS>-<SSH_PASS><SSH_PASS>00c4", "position": [720,0],
      "parameters": { "fromEmail": "<SMTP_EMAIL>", "toEmail": "<SMTP_EMAIL>",
        "subject": "=扩缩容执行结果 {{ $json.deployment }}",
        "text": "={{ JSON.stringify($json) }}", "emailFormat": "text" } }
  ],
  "connections": {
    "接收请求":    { "main": [ [{ "node":"审批", "type":"main","index":0 }] ] },
    "审批":        { "main": [ [{ "node":"调用KubeAPI扩缩容", "type":"main","index":0 }] ] },
    "调用KubeAPI扩缩容": { "main": [ [{ "node":"通知", "type":"main","index":0 }] ] }
  },
  "active": true,
  "settings": { "executionOrder": "v1" }
}
```
> 重启流同理，仅把 PATCH target 改为 `/apis/apps/v1/namespaces/{ns}/deployments/{d}`，body 用 `{"spec":{"template":{"metadata":{"annotations":{"kubectl.kubernetes.io/restartedAt":"{{ $now }}..."}}}}}`。

### 5.4 权限边界与审计
- 所有自助运维经 `ops-bot` 身份在 Kube API 留痕，配合 P0-1 审计日志可完整追溯。
- 生产环境建议：按 namespace 限制 Role 范围、在审批节点引入二次确认或值班排班。

---

## 六、一键执行

编排脚本 `deploy/apply-p0p1.py` 在 Windows 本机运行，通过 SSH 操作 195：

```bash
python apply-p0p1.py            # 全量：audit→promtail→headlamp→n8n→flow+test
python apply-p0p1.py audit      # 仅开启审计（可选任意步骤：audit/promtail/headlamp/n8n/flow）
```
- `flow` 步骤会在脚本内 import+激活增强工作流，并发送 info / critical 两条测试告警验证。
- 注意：`audit` 步骤会重启控制面 k3s（API 短暂不可用，属预期）。

---

## 七、验证清单

| 项 | 验证方式 | 预期 |
|---|---|---|
| 审计日志写入 | server 上 `tail audit.log` | 出现 JSON 审计行 |
| 审计入 Loki | Grafana Explore 查 `{job="kube-audit"}` | 有数据 |
| Headlamp | http://192.168.10.195:30089 | UI 可浏览资源 |
| 增强工作流已激活 | n8n 工作流列表 | 节点含“查询并汇总上下文” |
| info 告警 | deploy/test-am-to-n8n.py | 不发邮件 |
| critical 告警 | 同上 | 先查指标/日志→GLM 分析→发邮件 |
| 自助运维 | 触发 ops/scale webhook | replicas 生效 + 邮件（已验收 1→5，ok:true） |

---

## 八、回滚

- **审计**：从 `config.yaml` 删除 `kube-apiserver-arg` 审计项 → `systemctl restart k3s`
- **Promtail**：从 `promtail-values.yaml` 删除 kube-audit 段 → 升级回滚
- **Headlamp**：`kubectl delete -f headlamp.yaml`
- **n8n 工作流**：切回旧 `n8n-alert-flow.json` 重新 import/激活