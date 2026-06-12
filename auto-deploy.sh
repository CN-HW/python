#!/usr/bin/env bash
set -euo pipefail  # 严格模式，出错即退出

##############################################################################
# 部署脚本 - 参数化版本
# 用法: bash auto-deploy.sh <SERVICE_NAME> <DEPLOYMENT_NAME> <NAMESPACE>
# 示例: bash auto-deploy.sh sn-yx-in sn-yx-in-sn-dljytest-innet-a4pud7 sn-dljy
##############################################################################

# 参数校验
if [ $# -ne 3 ]; then
    echo "ERROR: 参数不足！用法: $0 <SERVICE_NAME> <DEPLOYMENT_NAME> <NAMESPACE>"
    exit 1
fi

SERVICE_NAME="$1"
DEPLOYMENT_NAME="$2"
NAMESPACE="$3"

##############################################################################
# 动态配置（基于传入的服务名）
##############################################################################
DEPLOY_BASE_DIR="/Ali"
JAR_SOURCE_DIR="${DEPLOY_BASE_DIR}/${SERVICE_NAME}/server/target"
JAR_TARGET_DIR="/data/filebrowser/${SERVICE_NAME}"
BACKUP_DIR="/data/filebrowser/deploy-backup"

# 固定参数
REGISTRY_ADDR="swr.sn-region-1.sgic.sgcc.com.cn/sn-dljy-innet"
HEALTH_CHECK_PORT="8080"

# AK/SK（保留不变）
AK='NG90HUCERQAMRX1IVGHW'
SK='jePC6ed9LXHUlGjl2UQUANv4EAzLxLqNwYBPtptB'

# Docker镜像仓库用户名
DOCKER_USER="sn-region-1_SN-XYDDLJYPT@$AK"

# 颜色输出配置
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

# 日志输出函数
log_info() {
    echo -e "${BLUE}[INFO] $(date +'%Y-%m-%d %H:%M:%S') ${1}${NC}"
}

log_success() {
    echo -e "${GREEN}[SUCCESS] $(date +'%Y-%m-%d %H:%M:%S') ${1}${NC}"
}

log_warn() {
    echo -e "${YELLOW}[WARN] $(date +'%Y-%m-%d %H:%M:%S') ${1}${NC}"
}

log_error() {
    echo -e "${RED}[ERROR] $(date +'%Y-%m-%d %H:%M:%S') ${1}${NC}"
}

##############################################################################
# 工具函数：初始化备份环境
##############################################################################
function init_backup_env() {
    if [ ! -d "${BACKUP_DIR}" ]; then
        mkdir -p "${BACKUP_DIR}"
        chmod 755 "${BACKUP_DIR}"
        log_info "备份目录已创建：${BACKUP_DIR}"
    fi
    TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
    log_info "当前时间戳：${TIMESTAMP}"
}

##############################################################################
# 工具函数：备份 Jar 包
##############################################################################
function backup_jar_file() {
    local jar_name="$1"
    local new_version="$2"

    if [ ! -d "${JAR_SOURCE_DIR}" ]; then
        log_warn "Jar包源目录不存在：${JAR_SOURCE_DIR}"
        return 1
    fi

    jar_files=("${JAR_SOURCE_DIR}"/*.jar)

    if [ ! -f "${jar_files[0]}" ]; then
        log_warn "${JAR_SOURCE_DIR} 目录下未找到任何Jar包"
        return 1
    fi

    local backup_success=true
    for jar_file in "${jar_files[@]}"; do
        [ ! -f "${jar_file}" ] && continue

        jar_basename=$(basename "${jar_file}")
        jar_prefix=${jar_basename%.jar}
        backup_jar_name="${jar_name}_${jar_prefix}_${new_version}_${TIMESTAMP}.jar"
        backup_jar_path="${BACKUP_DIR}/${backup_jar_name}"

        mv -f "${jar_file}" "${BACKUP_DIR}"
        if [ $? -eq 0 ]; then
            log_success "Jar包备份成功：${backup_jar_path}"
            echo "$(date +"%Y-%m-%d %H:%M:%S") | ${DEPLOYMENT_NAME} | ${new_version} | ${jar_file} → ${backup_jar_path}" >> "${BACKUP_DIR}/backup_history.log"
        else
            log_error "Jar包备份失败：${jar_file}"
            backup_success=false
        fi
    done

    [ "${backup_success}" = false ] && return 1
    return 0
}

##############################################################################
# 主流程
##############################################################################

# 0. 初始化备份环境
init_backup_env

# 1. Docker 登录
log_info "开始登录Docker镜像仓库..."
PASSWORD=$(printf "$AK" | openssl dgst -binary -sha256 -hmac "$SK" | od -An -vtx1 | sed 's/[ \n]//g' | sed 'N;s/\n//')
if docker login -u "${DOCKER_USER}" -p "$PASSWORD" swr.sn-region-1.sgic.sgcc.com.cn >/dev/null 2>&1; then
    log_success "Docker登录成功"
else
    log_error "Docker登录失败，请检查AK/SK是否正确"
    exit 1
fi

# 2. 移动 Jar 包到构建目录
log_info "正在移动包到指定位置..."
if [ -d "${JAR_TARGET_DIR}" ]; then
    # 确保源目录存在
    mkdir -p "${JAR_SOURCE_DIR}"
    # 移动所有匹配的 jar 文件
    shopt -s nullglob 2>/dev/null || true
    for jar in "${JAR_TARGET_DIR}"/${SERVICE_NAME}*.jar; do
        if [ -f "$jar" ]; then
            if mv -f "$jar" "${JAR_SOURCE_DIR}/" 2>/dev/null; then
                log_info "已移动: $(basename "$jar")"
            else
                log_warn "移动失败: $(basename "$jar")"
            fi
        fi
    done
    shopt -u nullglob 2>/dev/null || true
else
    log_warn "目标目录不存在: ${JAR_TARGET_DIR}"
fi

# 3. 获取 Deployment 信息
log_info "正在读取Deployment ${DEPLOYMENT_NAME} 配置..."

current_image=$(kubectl get deployment "${DEPLOYMENT_NAME}" -n "${NAMESPACE}" \
  -o jsonpath='{.spec.template.spec.containers[0].image}' 2>/dev/null)
if [ -z "${current_image}" ]; then
    log_error "未获取到Deployment的镜像信息，请检查Deployment名称和命名空间"
    exit 1
fi

IMAGE_NAME=$(echo "${current_image}" | awk -F':' '{print $1}' | awk -F'/' '{print $NF}')
[ -z "${IMAGE_NAME}" ] && log_error "提取镜像名失败" && exit 1
log_info "镜像名称：${IMAGE_NAME}"

current_version=$(echo "${current_image}" | awk -F':' '{print $NF}')
[ -z "${current_version}" ] && log_error "提取版本号失败" && exit 1
current_version=${current_version%-SNAPSHOT}
log_info "当前版本：${current_version}"

REPLICA_COUNT=$(kubectl get deployment "${DEPLOYMENT_NAME}" -n "${NAMESPACE}" \
  -o jsonpath='{.spec.replicas}' 2>/dev/null)
[ -z "${REPLICA_COUNT}" ] && REPLICA_COUNT=1
log_info "副本数：${REPLICA_COUNT}"

if ! echo "${current_version}" | grep -qE '^[0-9]+\.[0-9]+\.[0-9]+$'; then
    log_error "版本号格式不合法：${current_version}"
    exit 1
fi

# 4. 生成新版本号
major=$(echo "${current_version}" | cut -d. -f1)
minor=$(echo "${current_version}" | cut -d. -f2)
patch=$(echo "${current_version}" | cut -d. -f3)
new_patch=$((10#${patch} + 1))
new_patch=$(printf "%03d" "${new_patch}")
new_version="${major}.${minor}.${new_patch}-SNAPSHOT"
image_tag="${REGISTRY_ADDR}/${IMAGE_NAME}:${new_version}"

echo -e "\n========================================"
log_info "版本信息确认"
echo -e "├── 服务名：${SERVICE_NAME}"
echo -e "├── 当前版本：${current_version}"
echo -e "├── 新版本号：${new_version}"
echo -e "└── 镜像标签：${image_tag}"
echo -e "========================================\n"

# 5. 构建镜像
log_info "开始构建Docker镜像..."
DOCKERFILE="${DEPLOY_BASE_DIR}/${SERVICE_NAME}/product.Dockerfile"
if docker build -t "${image_tag}" -f "${DOCKERFILE}" "${DEPLOY_BASE_DIR}/${SERVICE_NAME}/"; then
    log_success "Docker镜像构建成功"
else
    log_error "镜像构建失败！"
    exit 1
fi

log_info "推送镜像到仓库..."
if docker push "${image_tag}"; then
    log_success "镜像推送成功"
else
    log_error "镜像推送失败！"
    exit 1
fi

# 6. 备份 Jar 包
log_info "开始备份Jar包..."
backup_jar_file "${IMAGE_NAME}" "${new_version}" || log_warn "Jar包备份存在异常，继续部署"

# 7. 更新 Deployment
log_info "更新Deployment镜像版本..."
if kubectl patch deployment "${DEPLOYMENT_NAME}" -n "${NAMESPACE}" \
  --type='json' \
  -p='[{"op": "replace", "path": "/spec/template/spec/containers/0/image", "value":"'${image_tag}'"}]'; then
    log_success "Deployment镜像版本更新成功"
else
    log_error "更新Deployment失败！"
    exit 1
fi

# 8. 完成
echo -e "\n========================================"
log_success "部署成功！"
echo -e "├── 服务名：${SERVICE_NAME}"
echo -e "├── Deployment：${DEPLOYMENT_NAME}"
echo -e "├── Namespace：${NAMESPACE}"
echo -e "├── 新版本：${new_version}"
echo -e "├── 镜像标签：${image_tag}"
echo -e "├── 副本数：${REPLICA_COUNT}"
echo -e "├── Jar包备份目录：${BACKUP_DIR}"
echo -e "└── 查看Pod: kubectl get pods -n ${NAMESPACE} | grep ${SERVICE_NAME}"
echo -e "========================================\n"

exit 0