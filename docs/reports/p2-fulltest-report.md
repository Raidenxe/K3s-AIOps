# P2 全流程测试报告（ArgoCD GitOps）

- 日期：2026-08-24
- 集群：K3s 双节点（195 控制面 amd64 / 178 worker ARM）
- 被测对象：`ops/ops-nginx`（AppProject：ops，Git 仓库：`https://gitee.com/raidenex/k3stest.git`）
- 终态基线：两 App（`k3s-gitops-root` / `ops-nginx`）均 Synced / Healthy，`ops-nginx` replicas=2/2、image=nginx:1.27

## 测试矩阵与结果

| 编号 | 场景 | 脚本/方式 | 本节点关键证据 | 结果 |
|---|---|---|---|---|
| B-1 | ArgoCD 版本迭变（同步蓝绿态） | `p2-fulltest-partA.py` / `.sh` | 镜像 `1.26 ↔ 1.27` 随 Git 提交 auto-sync 收敛，终态一致无漂移 | ✅ |
| B-2 | Git 拉取失败安全回退 | `p2-fulltest-partA.py` / `.sh` | Git 短暂不可达 → 同步失败但保留上次运行态，恢复后自动重同步 | ✅ |
| B-3 | 审计日志落 Loki 可查 | `p2-audit-pf2.py` | `count_over_time({job="kube-audit"}[1h])`=14 条；抽取最近条含 `verb=watch`、`argocd-application-controller` 调用上下文 | ✅ |
| B-4 | n8n 自助扩缩容 → GitOps 自愈收敛 | `p2-fulltest-B2.py` | webhook `replicas=5` 立即返回 `resultReplicas=5`；≤8s selfHeal 收敛回 2/2 img=nginx:1.27；n8n exec id=161 success | ✅ |

## 关键用例

### B-3 审计日志（LogQL 实证）
```text
count_over_time({job="kube-audit"}[1h])
  → {detected_level="debug", filename="/var/log/kubernetes/audit/audit.log",
     job="kube-audit", service_name="kube-audit"} = 14

最近 1 条抽取：
  {"apiVersion":"audit.k8s.io/v1","level":"Metadata","verb":"watch",
   "requestURI":"/api/v1/namespaces/argocd/configmaps?allowWatchBookmarks=true&labelSelector=app.kubernetes.io%2Fpart-of%3Dargocd...",
   "user":{"username":"system:serviceaccount:argocd:argocd-application-controller",
            "groups":["system:serviceaccounts",...],"extra":{...pod-name":"argocd-application-controller-0"}}}
```
前置修复：审计 RequestResponse 单条可达 1MB+，超 Loki 默认 `max_line_size`(256KB) 被 400 拒收，见 [loki-values.yaml](file:///d:/马哥教育/k3s/deploy/loki-values.yaml#L19-L24)。

### B-4 n8n 自助扩缩容 → selfHeal 收敛
```text
n8n http: 200
前置终态: replicas=2/ready2/img=nginx:1.27
POST /webhook/ops/scale {"namespace":"ops","deployment":"ops-nginx","replicas":5}
  → 200 {"ok":true,"status":200,"requested":5,"resultReplicas":5,"detail":{"kind":"Scale","spec":{"replicas":5},...}}
8s 后:  replicas=2/ready2   # ArgoCD selfHeal 已拉回 Git 终态
FINAL:  replicas=2 ready=2/2 img=nginx:1.27
apps:   k3s-gitops-root  Synced Healthy  | ops-nginx Synced Healthy
n8n 执行: id=161 status=success mode=webhook
```

## 结论

- **Git as source of truth 成立**：版本迭变、Git 故障回退、n8n 临时扩缩容后，ArgoCD 均秒级把运行态收敛到 Git 声明终态，无拉锯。
- **审计可观测**：安全敏感 API 操作以持久审计日志落 Loki，LogQL 可查操作者、谓词与目标对象。
- **n8n 分工**：n8n 负责运行期应急伸缩（即时生效），ArgoCD 负责终态收敛；应急操作如需持久化须回写 Git（PR → 同步），避免误用一次性覆盖。

## 已知注意点

- 已开启 `automated.selfHeal` 的 App 请勿用 `argocd app rollback`（会被 selfHeal 拉回当前 HEAD，形成拉锯）；回滚一律走 **Git revert**。
- 审计策略 `omitStages: RequestReceived` 以压缩体量；`RequestResponse` 仅覆盖安全敏感与写操作，读操作为 `Metadata`。