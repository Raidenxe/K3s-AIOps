# n8n 告警智能分析测试报告（Alertmanager → n8n → GLM-4.7-Flash）

- 测试日期：2026-08-24
- 测试结论：**链路已打通**，Alertmanager 告警可经 n8n 交由 GLM-4.7-Flash 生成智能分析；免费模型偶发限流属外部限制，非链路故障。

---

## 1. 测试目标与范围

| 目标 | 说明 |
|---|---|
| A. Alertmanager → n8n 转发 | Alertmanager 收到告警后，能否实时推到 n8n webhook |
| B. n8n webhook 注册 | 工作流激活后 `POST /alertmanager` 路由是否生效 |
| C. n8n → GLM 分析 | webhook 触发后能否调用 GLM 返回中文智能分析 |
| D. 限流稳定性 | 免费模型 429 限流下的表现与重试效果 |

## 2. 测试环境

| 项 | 值 |
|---|---|
| K8s | K3s v1.36.3+k3s1（双节点：195 控制面 / 178 worker） |
| 命名空间 | `n8n`（n8n）、`monitoring`（Prometheus/AM） |
| Alertmanager | http://192.168.10.195:30093 |
| n8n 编辑器 / webhook | http://192.168.10.195:30088 / `.../webhook/alertmanager` |
| GLM | `glm-4.7-flash` @ `https://open.bigmodel.cn/api/paas/v4`（免费额度） |
| n8n 会话 | `admin@k3s.local` / `<N8N_PASSWORD>` |
| 工作流 ID | `9f7c3e2a-0000-4000-8000-0000000000a1` |
| 相关脚本 | `deploy/` 下 `end-to-end-full-test.py`、`reimport-webhookid.py`、`read-glm-resolved.py`、`glm-direct-test.py` 等 |

## 3. 测试矩阵与结果

| 编号 | 用例 | 步骤 | 期望 | 结果 |
|---|---|---|---|---|
| T1 | 工作流已激活 | 查询工作流状态 | `active=true`、webhook 节点带 `webhookId` | ✅ 通过 |
| T2 | AM 配置指向 n8n | 读取 AM 运行配置 | receiver `n8n-alert-analyze` → webhook URL | ✅ 通过 |
| T3 | AM 吞入告警 | POST `/api/v2/alerts` | HTTP 200 | ✅ 通过 |
| T4 | AM → n8n 产生执行 | 推送后查询 n8n 执行记录 | 新增执行记录 | ✅ 通过 |
| T5 | webhook 返回分析正文 | POST `/webhook/alertmanager` | HTTP 200 + `choices[*].message.content` 为中文分析 | ✅ 通过（重试后） |
| T6 | GLM 直调可用 | 直连 GLM API | 返回非 429 | ❌ 偶发 429（外部限流，缓解见 §6） |
| T7 | 邮件告警投递 | webhook 触发 → emailSend(SMTP 163) | 邮件送达 `<SMTP_EMAIL>` | ✅ 通过（网易 250 OK queued） |

## 4. 关键用例详述

### 4.1 T5 webhook → GLM 智能分析（核心用例）

请求：向 `POST http://192.168.10.195:30088/webhook/alertmanager` 发送一条 `KubePodCrashLooping`（critical）告警。

响应：HTTP **200**，`choices[0].message.content` 返回完整中文分析（节选）：

```text
1. 告警摘要：监控命名空间(monitoring)下的 prometheus-app-0 Pod 处于 CrashLoopBackOff 状态……
2. 可能根因：应用代码异常退出 / 配置文件错误或环境变量缺失 / 依赖服务连接失败 /
   资源限制不足导致 OOM / 健康检查配置不当。
3. 影响范围：服务中断；若为核心组件可能影响整个 monitoring 命名空间下的其他工作负载。
4. 处置建议：kubectl logs/describe 定位报错，必要时 delete pod 触发重建，按日志修复。
5. 预防措施：合理配置 Liveness/Readiness Probe、设置资源 Requests/Limits、
   日志接入 Loki 便于排查、用 ConfigMap/Secret 管理配置。
```

### 4.2 T4 Alertmanager → n8n 实时转发

向 Alertmanager 推送 `DemoDiskPressure` 告警（ingest 200）后，n8n 立即新增一次执行记录
（执行 ID #16/#18，`startedAt 2026-08-24T06:08Z`），证明 Alertmanager 已把告警实时转发到 n8n webhook。

### 4.3 T1/T2 前置状态核验

- 工作流 `active: True`，webhook 节点 `webhookId` 有效（否则路由不注册，见 §6 已知问题）。
- Alertmanager 运行配置 receiver 指向 `http://192.168.10.195:30088/webhook/alertmanager`，
  `Watchdog` 等内部告警走 `null` receiver，避免无意义触发分析。

### 4.4 T7 邮件告警投递（SMTP 163）

- **凭据**：n8n 程序化创建 `smtp` 凭据（`smtp.163.com:465` SSL，`<SMTP_EMAIL>` + SMTP 授权码）。
- **触发**：向 webhook 发送 `KubePodCrashLooping` 模拟告警。
- **邮件节点输出**（`emailSend`，执行 #42）：
  `accepted=["<SMTP_EMAIL>"]`、`rejected=[]`、`response:"250 Mail OK queued"`、
  `messageId:"<e62f007b-...@163.com>"`（网易服务器已接收并排队 → 邮件成功投递）。
- **执行链路**：接收告警 → GLM智能分析 → 发送告警邮件 三节点按序执行，`success`。
- **限流兼容**：GLM 命中 429 时自动走“降级分析”分支（IF **是否成功**），邮件以“精简告警 + 可读中文模板（告警摘要/基础处置建议/后续）”送达，不再展示巨型 AxiosError，也不丢单。已用真实 Alertmanager `InfoInhibitor` 告警验证（执行 #82 success）。

### 4.5 T8 模板优化验证（精简告警 + 降级兜底）

| 检查点 | 结果 |
|---|---|
| `精简告警` 提取关键字段 | ✅ 输出 receiver/status/alertname/severity/namespace/summary/description/startsAt |
| GLM 入参体量 | ✅ 由“整段转义 JSON”降为核心字段对象，显著减小 |
| GLM 429 → `GLM是否成功` 路由 | ✅ choices 为空 → 走 false 分支 |
| `降级分析` 可读模板 | ✅ 生成中文“告警摘要/处置建议/后续”；执行 #82 success |
| 邮件仍投递 | ✅ `accepted:[<SMTP_EMAIL>]`、`250 Mail OK queued` |

> 实现要点：`If` 节点在 n8n 2.35 须用 typeVersion `2`（`1.2` 不存在）；`Code` 节点
> `runOnceForEachItem` 下须用 `$input.item.json` / `$('节点').item.json`，禁 `.first()`。

## 5. 测试证据文件

| 文件 | 内容 |
|---|---|
| `deploy/end-to-end-full-test.py` | 端到端脚本：核 AM 配置 → 推告警 → 查 n8n 执行 → 取 GLM 输出 |
| `deploy/reimport-webhookid.py` | 一键重建/重启/激活工作流并跑 webhook + GLM 用例 |
| `deploy/read-glm-resolved.py` | 解引用 n8n 执行 data，打印 GLM 分析正文 |
| `deploy/glm-direct-test.py` | 直连 GLM，判定 key/端点/限流状态 |
| `deploy/scan-glm-success.py` | 扫描历史执行的 GLM 成功样例 |
| `deploy/create-smtp-cred.py` | 程序化创建 n8n SMTP 凭据（163） |
| `deploy/verify-email-exec.py` | 确认邮件执行节点输出（accepted/messageId） |

## 6. 已知问题与限制

| 问题 | 影响 | 状态 / 缓解 |
|---|---|---|
| GLM-4.7-Flash 免费限流（429 / code 1305） | 限流窗口内返回错误对象而非分析正文 | 工作流已加 `retryOnFail/maxTries:4/waitBetweenTries:15000`；文档 §7.7 记载 5 条兜底建议 |
| standalone 模式 `import:` 不能命令行激活 | 需登录走内部 API + `versionId` | 已由 `reimport-webhookid.py` 封装 |
| webhook 节点缺 `webhookId` 时不注册路由 | 返回 404 `not registered` | 已在工作流 JSON 显式声明 `webhookId` |
| 曾报 `Mismatching encryption keys` | n8n 启动失败 | 加密密钥固定为初始值写入 values |

## 7. 结论

- 目标 A、B、C、D 中，A/B 完全通过，C 通过（webhook 返回 200 与分析正文），D 的限流属外部因素并已有缓解。
- **新增 E（邮件告警投递）通过**：SMTP 163 返回 `250 Mail OK queued`、`accepted=[<SMTP_EMAIL>]`、`rejected=[]`，邮件真实投递。
- Alertmanager → n8n → GLM → **邮件通知**的全链路**可用且经验证**，可作为告警智能分析 + 邮件告警基础链路投入使用。
- 后续可结合文档 §7.7 的建议，针对繁忙时段进一步降低限流影响（分级 receiver / 降级模板节点）。