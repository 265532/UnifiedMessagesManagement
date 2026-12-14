#!/usr/bin/env bash
# DP-02 纯净环境部署演练执行器（在全新导入的 WSL2 发行版内以 root 运行）。
#
# 用法:
#   bash deploy_drill_wsl.sh <证据输出目录> <演练编号 1|2> <env_id> [仓库URL] [本地回退仓库路径]
#
# 职责边界（与 scripts/deploy_health_check.py 一致）：
# - 只执行并如实记录。每条命令的 phase / exit_code / 耗时写入 steps.tsv，
#   全部输出带时间戳写入 session.log；失败不删除、不掩盖，由组装器记入 failures。
# - 演练用 .env 取值为本环境一次性随机数，绝不回显到日志；证据不含任何真实平台凭据。
# - 本脚本运行结果不等于比赛指定服务器实测；最终确认属决赛现场演示与人工批准。
set -u
export DEBIAN_FRONTEND=noninteractive

OUT="$1"; N="$2"; ENV_ID="$3"
URL="${4:-https://github.com/265532/UnifiedMessagesManagement.git}"
# 2026-12-14：仓库已从 E:\WorkBuddyChats 迁移到 C:\doc\project，回退路径同步更新
FALLBACK="${5:-/mnt/c/doc/project/UnifiedMessagesManagement}"
REPO=/opt/umm
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

mkdir -p "$OUT"
LOG="$OUT/session.log"
STEPS="$OUT/steps.tsv"
if [ -s "$STEPS" ]; then
  mv "$STEPS" "$OUT/steps-attempt-$(date +%s).tsv"
fi
: > "$STEPS"
exec > >(tee -a "$LOG") 2>&1

ts() { date -Is; }
date -Is > "$OUT/started_at.txt"
echo "$ENV_ID" > "$OUT/env-id.txt"

run() { # run <phase> <cmd...>
  local phase="$1"; shift
  local start end ec
  echo "=== [$(ts)] PHASE=$phase CMD: $*"
  start=$(date +%s)
  "$@"
  ec=$?
  end=$(date +%s)
  echo "=== [$(ts)] PHASE=$phase EXIT=$ec SECONDS=$((end-start))"
  printf '%s\t%s\t%s\t%s\n' "$phase" "$ec" "$((end-start))" "$*" >> "$STEPS"
  return $ec
}
runsh() { # runsh <phase> <shell-string>
  local phase="$1"; shift
  local start end ec
  echo "=== [$(ts)] PHASE=$phase CMD: $*"
  start=$(date +%s)
  bash -c "$*"
  ec=$?
  end=$(date +%s)
  echo "=== [$(ts)] PHASE=$phase EXIT=$ec SECONDS=$((end-start))"
  printf '%s\t%s\t%s\t%s\n' "$phase" "$ec" "$((end-start))" "$*" >> "$STEPS"
  return $ec
}

echo "=== [$(ts)] DRILL $N BASELINE env_id=$ENV_ID"
cat /etc/os-release > "$OUT/os-release.txt"
cat /etc/os-release
uname -r > "$OUT/kernel.txt"
uname -r
if command -v docker >/dev/null 2>&1; then
  echo "FATAL: docker 已预装（$(command -v docker)），不满足干净环境基线，演练终止" | tee "$OUT/clean-baseline.txt"
  exit 9
fi
echo "docker preinstalled: no" > "$OUT/clean-baseline.txt"
echo "clean baseline: fresh distro, no docker, $(ts)"

# ---- 阶段 1: install-docker ----
# 最小 rootfs 无 ca-certificates，HTTPS 源会证书校验失败；引导阶段用 HTTP 镜像源
# （apt 以 GPG 签名校验包完整性，HTTP 源是标准做法），先装 ca-certificates 等基础工具。
# 镜像源经实测选型（scripts/mirror_speed_test.sh）：tuna 3.88MB/s > aliyun 0.15MB/s，tencent 不可达；
# Docker Hub 镜像经宿主实测 docker.m.daocloud.io 覆盖全部所需基础镜像（docker.1ms.run 拉取卡死）。
# 发行版无 systemd（docker 基础镜像不含），dockerd 以手动守护进程方式启动。
# 直接覆写 sources.list（幂等，不依赖发行版先前状态）。
runsh install-docker "printf 'deb http://mirrors.tuna.tsinghua.edu.cn/ubuntu jammy main restricted universe multiverse\ndeb http://mirrors.tuna.tsinghua.edu.cn/ubuntu jammy-updates main restricted universe multiverse\ndeb http://mirrors.tuna.tsinghua.edu.cn/ubuntu jammy-backports main restricted universe multiverse\ndeb http://mirrors.tuna.tsinghua.edu.cn/ubuntu jammy-security main restricted universe multiverse\n' > /etc/apt/sources.list"
run install-docker apt-get update
run install-docker apt-get install -y ca-certificates python3 git curl gnupg
runsh install-docker "install -m 0755 -d /etc/apt/keyrings && curl -fsSL http://mirrors.tuna.tsinghua.edu.cn/docker-ce/linux/ubuntu/gpg -o /tmp/docker.gpg.asc && gpg --batch --yes --dearmor -o /etc/apt/keyrings/docker.gpg /tmp/docker.gpg.asc"
runsh install-docker "echo 'deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.gpg] http://mirrors.tuna.tsinghua.edu.cn/docker-ce/linux/ubuntu jammy stable' > /etc/apt/sources.list.d/docker.list"
run install-docker apt-get update
run install-docker apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
runsh install-docker "mkdir -p /etc/docker && printf '{\"registry-mirrors\":[\"https://docker.m.daocloud.io\"]}\n' > /etc/docker/daemon.json"
runsh install-docker "mountpoint -q /sys/fs/cgroup || mount -t cgroup2 none /sys/fs/cgroup"
runsh install-docker "mkdir -p /var/log && (nohup dockerd > /var/log/dockerd.log 2>&1 &) && sleep 5"
runsh install-docker "for i in \$(seq 1 45); do docker info >/dev/null 2>&1 && break; sleep 2; done; docker info >/dev/null 2>&1"
runsh install-docker "tail -20 /var/log/dockerd.log"
run install-docker docker version
run install-docker docker compose version

# ---- 阶段 2: fetch-package（优先 GitHub 公开仓库；失败则本地挂载回退并如实记录偏差）----
# 2026-12-14：URL 参数也可直接传本地仓库路径（local-direct），用于 GitHub 推送未就绪时
# 演练当前本地包；来源如实标注，偏差标记与 local-fallback 同类。
if [ -d "$URL/.git" ]; then
  run fetch-package git clone --branch harness/bootstrap "$URL" "$REPO"
  echo "local-direct $URL (drill of current local package)" > "$OUT/package-source.txt"
elif run fetch-package git clone --branch harness/bootstrap "$URL" "$REPO"; then
  echo "github $URL" > "$OUT/package-source.txt"
else
  echo "=== [$(ts)] GitHub clone 失败，回退本地挂载仓库（偏差如实记录）"
  run fetch-package git clone --branch harness/bootstrap "$FALLBACK" "$REPO"
  echo "local-fallback $FALLBACK (github clone failed)" > "$OUT/package-source.txt"
fi
if [ ! -d "$REPO/.git" ]; then
  echo "FATAL: 部署包获取失败，演练终止"
  exit 8
fi
run fetch-package git -C "$REPO" rev-parse HEAD
git -C "$REPO" rev-parse HEAD > "$OUT/package-commit.txt"

# ---- 演练专用 .env（一次性随机值，不回显；不属于任何真实凭据）----
cp "$REPO/.env.example" "$REPO/.env"
MP=$(tr -dc 'a-f0-9' </dev/urandom | head -c 24)
RP=$(tr -dc 'a-f0-9' </dev/urandom | head -c 24)
AP=$(tr -dc 'a-f0-9' </dev/urandom | head -c 24)
{
  echo "MYSQL_DATABASE=umm"
  echo "MYSQL_USER=umm"
  echo "MYSQL_PASSWORD=$MP"
  echo "MYSQL_ROOT_PASSWORD=$RP"
  echo "UM_ADMIN_USERNAME=admin"
  echo "UM_ADMIN_PASSWORD=$AP"
} >> "$REPO/.env"
unset MP RP AP
echo "=== [$(ts)] .env prepared with drill-only random values (never logged)"
printf '%s\t%s\t%s\t%s\n' "compose-up" "0" "0" "prepare .env (drill-only random values, redacted)" >> "$STEPS"

# ---- 阶段 3: build-or-load ----
cd "$REPO"
# 环境适配（如实记录为部署偏差）：npm ci 强制使用 lockfile resolved URL（--registry 覆盖无效）。
# 2026-12-14 修订：先探测两个 registry 的可达性——npmmirror 可达则保留原 lockfile（零偏差）；
# 仅当 npmmirror 不可达且 npmjs 可达时才重写 resolved 主机（tarball 字节一致，sha512 integrity 不变）。
# drill-1 首次失败（npm ci "Exit handler never called"）的教训：不预设哪个镜像可用，以实测为准。
runsh build-or-load "curl -s -o /dev/null -m 20 -w '%{http_code}' https://registry.npmmirror.com/vue > /tmp/npm-mirror-code.txt; echo npmmirror=\$(cat /tmp/npm-mirror-code.txt)"
runsh build-or-load "curl -s -o /dev/null -m 20 -w '%{http_code}' https://registry.npmjs.org/vue > /tmp/npmjs-code.txt; echo npmjs=\$(cat /tmp/npmjs-code.txt)"
runsh build-or-load "if [ \"\$(cat /tmp/npm-mirror-code.txt)\" != '200' ] && [ \"\$(cat /tmp/npmjs-code.txt)\" = '200' ]; then sed -i 's|https://registry.npmmirror.com|https://registry.npmjs.org|g' '$REPO/web/package-lock.json'; echo 'lockfile registry rewritten to npmjs (npmmirror unreachable)'; else echo 'keep original lockfile registry'; fi"
run build-or-load docker compose build --no-cache

# ---- 阶段 4: compose-up ----
run compose-up docker compose up -d --wait --wait-timeout 300

# ---- 阶段 5: health-check（复用 DP-01 执行器：健康+冒烟+worker+镜像内单测+清理）----
# 环境适配（如实记录为偏差）：DP-01 健康检查器的挂载清单已冻结（tests/web/src/contracts），
# 而 2026-12-09 新增的 QA-03 归档比对测试还需要 .harness/evidence/QA-03 证据文件。
# 健康检查器与 compose 文件均在 QA-04 冻结清单内不可改，故在演练克隆内以
# docker-compose.override.yml 为 api 服务补一条只读证据挂载（compose 自动合并，不回写仓库）。
runsh health-check "printf 'services:\n  api:\n    volumes:\n      - ./.harness/evidence:/app/.harness/evidence:ro\n' > '$REPO/docker-compose.override.yml'"
run health-check python3 scripts/deploy_health_check.py --skip-build
if [ -f "$REPO/.harness/evidence/DP-01/build-health.json" ]; then
  cp "$REPO/.harness/evidence/DP-01/build-health.json" "$OUT/dp01-style-health.json"
fi

FINISHED=$(date -Is)
echo "=== [$(ts)] DRILL $N finished, assembling evidence"
python3 "$SCRIPT_DIR/deploy_drill_assemble.py" \
  --out "$OUT" --drill "$N" --env-id "$ENV_ID" \
  --started "$(cat "$OUT/started_at.txt")" --finished "$FINISHED" \
  --repo-url "$URL"
ASM_EXIT=$?
echo "=== [$(ts)] assemble EXIT=$ASM_EXIT"
exit $ASM_EXIT