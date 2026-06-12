#!/bin/bash
##############################################################################
# K8s Tool Web 离线安装脚本
# 运行平台: Linux x86_64 (Python 3.9+)
# 使用方法:
#   1. 有网络的Linux服务器: ./install.sh online
#   2. 离线安装: ./install.sh offline
##############################################################################

set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPS_DIR="${APP_DIR}/deps"

# 颜色输出
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

log_info() { echo -e "${GREEN}[INFO]${NC} $1"; }
log_warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error() { echo -e "${RED}[ERROR]${NC} $1"; }

# 检查 Python 版本
check_python() {
    local py_version=$(python3 --version 2>&1 | awk '{print $2}')
    log_info "检测到 Python 版本: ${py_version}"

    # 提取主版本号
    local major=$(echo $py_version | cut -d. -f1)
    local minor=$(echo $py_version | cut -d. -f2)

    if [[ "$major" != "3" ]] || [[ "$minor" -lt 9 ]]; then
        log_error "需要 Python 3.9+，当前版本不支持"
        exit 1
    fi
}

# 在线安装
online_install() {
    log_info "开始在线安装..."

    # 检查pip
    if ! command -v pip3 &> /dev/null; then
        log_error "未找到 pip3，请先安装 pip"
        exit 1
    fi

    # 创建依赖目录
    mkdir -p "${DEPS_DIR}"

    # 下载依赖包
    log_info "下载依赖包 (Python 3.11, Linux x86_64)..."
    pip3 download -r "${APP_DIR}/requirements.txt" \
        --platform manylinux2014_x86_64 \
        --python-version 311 \
        --implementation cp311 \
        --abi cp311 \
        --dest "${DEPS_DIR}/"

    log_info "安装依赖..."
    pip3 install --no-index --find-links="${DEPS_DIR}/" -r "${APP_DIR}/requirements.txt"

    log_info "安装完成!"
}

# 离线打包
offline_package() {
    log_info "创建离线安装包..."

    if [ ! -d "${DEPS_DIR}" ] || [ -z "$(ls -A ${DEPS_DIR} 2>/dev/null)" ]; then
        log_error "deps 目录为空或不存在，请先运行 online 安装"
        exit 1
    fi

    local package_name="k8s-tool-web-$(date +%Y%m%d).tar.gz"
    log_info "打包为: ${package_name}"

    cd "${APP_DIR}"
    tar -czvf "${package_name}" deps/ requirements.txt app.py templates/ auto-deploy.sh 2>/dev/null || true

    log_info "打包完成: ${package_name}"
    log_info "将此文件传到离线服务器后解压运行 install.sh offline"
}

# 离线安装
offline_install() {
    log_info "开始离线安装..."

    if [ ! -d "${DEPS_DIR}" ] || [ -z "$(ls -A ${DEPS_DIR} 2>/dev/null)" ]; then
        log_error "deps 目录为空或不存在，请确认已传输完整文件"
        exit 1
    fi

    log_info "安装依赖..."
    pip3 install --no-index --find-links="${DEPS_DIR}/" -r "${APP_DIR}/requirements.txt"

    log_info "离线安装完成!"
}

# 显示帮助
show_help() {
    echo "K8s Tool Web 离线安装脚本"
    echo ""
    echo "用法: $0 [模式]"
    echo ""
    echo "模式:"
    echo "  online    在线下载依赖并安装 (需要网络)"
    echo "  offline   离线安装 (deps目录已存在)"
    echo "  package   创建离线安装包"
    echo "  help      显示此帮助"
    echo ""
    echo "示例:"
    echo "  $0 online    # 在有网络的服务器上下载依赖"
    echo "  $0 package   # 打包为离线安装包"
    echo "  $0 offline   # 在离线服务器上安装"
}

# 主程序
main() {
    check_python

    case "${1:-help}" in
        online)
            online_install
            ;;
        offline)
            offline_install
            ;;
        package)
            offline_package
            ;;
        help|--help|-h)
            show_help
            ;;
        *)
            log_error "未知参数: $1"
            show_help
            exit 1
            ;;
    esac
}

main "$@"