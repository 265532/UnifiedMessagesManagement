#!/usr/bin/env bash
# 临时测速脚本：比较 apt 镜像源吞吐（演练辅助，非交付物）
for m in mirrors.aliyun.com mirrors.tuna.tsinghua.edu.cn mirrors.cloud.tencent.com; do
  echo "== $m"
  curl -o /dev/null -s -w 'speed=%{speed_download} B/s time=%{time_total}s\n' --max-time 25 \
    "http://$m/ubuntu/pool/main/g/git/git_2.34.1-1ubuntu1.20_amd64.deb" || echo FAIL
done