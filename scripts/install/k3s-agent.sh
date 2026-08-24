#!/bin/bash
set -e
PROXY=http://192.168.10.190:7890
export http_proxy=$PROXY
export https_proxy=$PROXY
export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,.cluster.local,.svc,metadata

# 安装 k3s agent（worker），加入 192.168.10.195 集群
curl -sfL https://get.k3s.io | K3S_URL=https://192.168.10.195:6443 K3S_TOKEN="$K3S_TOKEN" K3S_EXEC="agent --node-ip=192.168.10.178" sh -

# 为 k3s-agent 服务注入代理
mkdir -p /etc/systemd/system/k3s-agent.service.d
cat > /etc/systemd/system/k3s-agent.service.d/proxy.conf <<EOF
[Service]
Environment="HTTP_PROXY=$PROXY"
Environment="HTTPS_PROXY=$PROXY"
Environment="NO_PROXY=$no_proxy"
EOF
systemctl daemon-reload
systemctl restart k3s-agent

echo "K3S_AGENT_DONE"