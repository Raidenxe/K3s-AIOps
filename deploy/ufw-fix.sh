#!/bin/bash
set -e
# k3s worker 防火墙放行
ufw default allow forward
ufw allow 6443/tcp
ufw allow 10250/tcp
ufw allow 8472/udp
ufw allow from 10.42.0.0/16 to 10.42.0.0/16
ufw allow from 10.43.0.0/16 to 10.43.0.0/16
ufw route allow from 10.42.0.0/16 to 10.42.0.0/16
ufw route allow from 10.43.0.0/16 to 10.43.0.0/16
ufw reload
echo "#### ufw status ####"
ufw status verbose