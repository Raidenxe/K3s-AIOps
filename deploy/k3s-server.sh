#!/bin/bash
set -e
PROXY=http://192.168.10.190:7890
export http_proxy=$PROXY
export https_proxy=$PROXY
export no_proxy=localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,.cluster.local,.svc,metadata

# 安装 k3s server（控制面），目标 IP 192.168.10.195
curl -sfL https://get.k3s.io | INSTALL_K3S_EXEC="server --write-kubeconfig-mode 644 --node-ip=192.168.10.195" sh -

# 为 k3s 服务注入代理，使 containerd 能拉取 docker.io / quay.io 镜像
mkdir -p /etc/systemd/system/k3s.service.d
cat > /etc/systemd/system/k3s.service.d/proxy.conf <<EOF
[Service]
Environment="HTTP_PROXY=$PROXY"
Environment="HTTPS_PROXY=$PROXY"
Environment="NO_PROXY=$no_proxy"
EOF
systemctl daemon-reload
systemctl restart k3s

# 为 raiden 用户准备 kubeconfig
mkdir -p /home/raiden/.kube
install -m 644 /etc/rancher/k3s/k3s.yaml /home/raiden/.kube/config
chown -R raiden:raiden /home/raiden/.kube

echo "K3S_SERVER_DONE"