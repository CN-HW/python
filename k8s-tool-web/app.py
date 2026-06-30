#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
K8s Tool Web v1.0
日志查看 + 自动部署
"""
import os
import json
import subprocess
import datetime
import threading
import time
import asyncio
import logging
from typing import List
from fastapi import FastAPI, Query, HTTPException, UploadFile, File, Form
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from pydantic import BaseModel
import shlex
import zipfile
import uvicorn

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

app = FastAPI(title="K8s Tool Web", version="1.0.0")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

PORT = int(os.environ.get('PORT', 8081))

NAMESPACES = ["sn-dljy"]

DEPLOY_BASE_DIR = "/Ali"
FILEBROWSER_BASE_DIR = "/data/filebrowser"

# 默认部署服务器配置（会被 infrastructure.json 覆盖）
DEPLOY_SERVERS = {
    "default": {
        "host": "25.75.3.122",
        "port": 22,
        "user": "root",
        "base_dir": "/data/filebrowser",
        "description": "后端Jar包部署服务器"
    }
}

# 默认前端服务器配置（会被 infrastructure.json 覆盖）
FRONTEND_SERVERS = {
    "default": {
        "host": "25.75.2.39",
        "port": 10022,
        "user": "root",
        "nginx_path": "/usr/local/nginx/html",
        "description": "前端Nginx服务器"
    }
}


def _get_default_frontend_server() -> dict:
    """
    返回默认前端服务器配置。优先取 FRONTEND_SERVERS['default']，
    缺失时退回到字典的第一个 entry。
    """
    return FRONTEND_SERVERS.get(
        "default", FRONTEND_SERVERS[next(iter(FRONTEND_SERVERS))]
    )


def _validate_package_name(package_name: str) -> None:
    """
    验证 package_name 安全且非空，拒绝 path traversal 攻击。
    抛出 Exception 让调用方统一处理（写入 frontend_deploy_results 错误状态）。
    """
    if not package_name or not package_name.strip():
        raise Exception('Invalid package_name: cannot be empty')
    if package_name != package_name.strip():
        raise Exception('Invalid package_name: leading/trailing whitespace')
    if '/' in package_name or '\\' in package_name:
        raise Exception(f'Invalid package_name: contains path separator: {package_name!r}')
    if package_name == '..' or package_name.startswith('../') or package_name.startswith('..\\') \
            or '/..' in package_name or '\\..' in package_name \
            or package_name.startswith('.'):
        raise Exception(f'Invalid package_name: path traversal detected: {package_name!r}')


# 服务与 Deployment 的映射关系（会被 infrastructure.json 覆盖）
SERVICE_DEPLOYMENTS = {}

# 从 filebrowser 目录动态获取服务列表
def get_filebrowser_services():
    services = []
    try:
        if os.path.exists(FILEBROWSER_BASE_DIR):
            for item in os.listdir(FILEBROWSER_BASE_DIR):
                item_path = os.path.join(FILEBROWSER_BASE_DIR, item)
                # 只添加目录，排除文件
                if os.path.isdir(item_path) and not item.startswith('.'):
                    services.append(item)
    except Exception as e:
        logger.error(f"Error reading filebrowser services: {e}")
    return sorted(services)

SERVICES = get_filebrowser_services()
if not SERVICES:
    SERVICES = ["sn-et-maket-in", "sn-yx-in", "sn-trade-in"]  # 默认值

# 加载基础设施配置（服务器列表）
INFRASTRUCTURE_FILE = os.path.join(BASE_DIR, 'infrastructure.json')
if os.path.exists(INFRASTRUCTURE_FILE):
    try:
        with open(INFRASTRUCTURE_FILE, 'r', encoding='utf-8') as f:
            infra = json.load(f)
            if 'deploy_servers' in infra:
                DEPLOY_SERVERS = infra['deploy_servers']
            if 'frontend_servers' in infra:
                FRONTEND_SERVERS = infra['frontend_servers']
            if 'service_deployments' in infra:
                SERVICE_DEPLOYMENTS = infra['service_deployments']
    except Exception as e:
        logger.error(f"Error loading infrastructure config: {e}")

CONFIG_FILE = os.path.join(BASE_DIR, 'config.json')
if os.path.exists(CONFIG_FILE):
    try:
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            config = json.load(f)
            if 'namespaces' in config:
                NAMESPACES = config['namespaces']
            if 'services' in config:
                SERVICES = config['services']
            if 'deploy_base_dir' in config:
                DEPLOY_BASE_DIR = config['deploy_base_dir']
    except:
        pass

USERS = {
    'deployer': 'SN#dljy.13579',
}

USERS_FILE = os.path.join(BASE_DIR, 'users.json')
if os.path.exists(USERS_FILE):
    try:
        with open(USERS_FILE, 'r', encoding='utf-8') as f:
            USERS = json.load(f)
    except:
        pass

class LoginRequest(BaseModel):
    username: str
    password: str

class DeployRequest(BaseModel):
    service: str
    schedule_time: str = ""

class FrontendDeployRequest(BaseModel):
    package_name: str

class PodRestartRequest(BaseModel):
    namespace: str
    pods: List[str]

deploy_tasks = {}
deploy_results = {}

def run_command(cmd: List[str], timeout: int = 300, cwd: str = None) -> tuple:
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            cwd=cwd
        )
        stdout, stderr = proc.communicate(timeout=timeout)
        stdout = stdout.decode('utf-8', errors='ignore') if isinstance(stdout, bytes) else stdout
        stderr = stderr.decode('utf-8', errors='ignore') if isinstance(stderr, bytes) else stderr
        return stdout, stderr, proc.returncode
    except subprocess.TimeoutExpired:
        return '', 'Timeout', 1
    except FileNotFoundError:
        return '', f'Command not found: {cmd[0]}', 1
    except Exception as e:
        return '', str(e), 1

def run_kubectl(args: List[str], timeout: int = 30) -> tuple:
    return run_command(['kubectl'] + args, timeout)

def get_deployments(namespace: str) -> tuple:
    stdout, stderr, code = run_kubectl(['get', 'deployments', '-n', namespace, '-o', 'json'])
    if code != 0:
        return [], stderr

    try:
        data = json.loads(stdout)
        deployments = []
        for item in data.get('items', []):
            name = item['metadata']['name']
            # 期望副本数（spec.replicas）
            replicas = item.get('spec', {}).get('replicas', 0) or 0
            # 已就绪副本数
            available = item.get('status', {}).get('availableReplicas', 0) or 0
            # 已就绪+不可用的总副本数（status.replicas）
            status_replicas = item.get('status', {}).get('replicas', 0) or 0
            # 不可用副本数
            unavailable = item.get('status', {}).get('unavailableReplicas', 0) or 0
            deployments.append({
                'name': name,
                'replicas': replicas,
                'available': available,
                'status_replicas': status_replicas,
                'unavailable': unavailable
            })
        return sorted(deployments, key=lambda x: x['name']), None
    except:
        return [], 'Failed to parse deployments'

def get_pods(namespace: str, deployment: str = '') -> tuple:
    if deployment:
        stdout, stderr, code = run_kubectl([
            'get', 'pods', '-n', namespace, '-l', f'app={deployment}', '-o', 'json'
        ])
        if not stdout or code != 0:
            stdout, stderr, code = run_kubectl(['get', 'pods', '-n', namespace, '-o', 'json'])
            if code == 0:
                try:
                    data = json.loads(stdout)
                    pods = [{'name': p['metadata']['name'], 'status': p.get('status', {}).get('phase', 'Unknown')}
                            for p in data.get('items', []) if deployment in p['metadata']['name']]
                    return pods, None
                except:
                    return [], 'Parse error'
            return [], stderr
        
        try:
            data = json.loads(stdout)
            pods = [{'name': item['metadata']['name'], 'status': item.get('status', {}).get('phase', 'Unknown')}
                    for item in data.get('items', [])]
            return pods, None
        except:
            return [], 'Parse error'
    else:
        stdout, stderr, code = run_kubectl(['get', 'pods', '-n', namespace, '-o', 'json'])
        if code != 0:
            return [], stderr
        try:
            data = json.loads(stdout)
            pods = [{'name': item['metadata']['name'], 'status': item.get('status', {}).get('phase', 'Unknown')}
                    for item in data.get('items', [])]
            return pods, None
        except:
            return [], 'Parse error'

def get_pod_logs(pod: str, namespace: str, lines: int = 100, time_filter: str = None) -> tuple:
    stdout, stderr, code = run_kubectl([
        'logs', pod, '-n', namespace,
        '--tail', str(lines),
        '--all-containers=true'
    ], timeout=30)

    logs = []
    log_source = 'current'

    if code == 0 and stdout and stdout.strip():
        logs = [line for line in stdout.strip().split('\n') if line.strip()]
    else:
        stdout2, _, _ = run_kubectl([
            'logs', pod, '-n', namespace,
            '--tail', str(lines),
            '--previous',
            '--all-containers=true'
        ], timeout=30)

        if stdout2 and stdout2.strip():
            logs = [line for line in stdout2.strip().split('\n') if line.strip()]
            log_source = 'previous'

    # 时间过滤
    if time_filter:
        filtered_logs = []
        try:
            import subprocess
            proc = subprocess.Popen(
                ['grep', '-E', time_filter],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE
            )
            stdout_grep, _ = proc.communicate(input='\n'.join(logs).encode('utf-8'))
            filtered_logs = [line for line in stdout_grep.decode('utf-8').strip().split('\n') if line.strip()]
            if filtered_logs:
                logs = filtered_logs
        except:
            pass  # grep失败时返回原始日志

    if not logs:
        return [], log_source, 'No logs found'

    return logs, log_source, None

deploy_output_buffers = {}

# Frontend packages base directory
FRONTEND_BASE_DIR = "/data/filebrowser/Front-end"

frontend_deploy_results = {}

def get_frontend_packages() -> tuple:
    logger.info(f"[FRONTEND] Checking directory: {FRONTEND_BASE_DIR}")
    if not os.path.exists(FRONTEND_BASE_DIR):
        logger.error(f"[FRONTEND] Directory not found: {FRONTEND_BASE_DIR}")
        return [], f"Directory not found: {FRONTEND_BASE_DIR}"
    
    packages = []
    try:
        for item in os.listdir(FRONTEND_BASE_DIR):
            item_path = os.path.join(FRONTEND_BASE_DIR, item)
            logger.info(f"[FRONTEND] Checking item: {item_path}")
            if os.path.isdir(item_path):
                for file in os.listdir(item_path):
                    if file.endswith('.zip'):
                        logger.info(f"[FRONTEND] Found package: {file}")
                        packages.append({
                            'name': file.replace('.zip', ''),
                            'path': os.path.join(item_path, file),
                            'dir': item
                        })
    except Exception as e:
        logger.error(f"[FRONTEND] Error: {str(e)}")
        return [], str(e)
    
    logger.info(f"[FRONTEND] Total packages: {len(packages)}")
    return sorted(packages, key=lambda x: x['name']), None

def run_ssh_command(remote_cmd: str, timeout: int = 60) -> tuple:
    """
    在默认前端服务器上执行一条远程命令。
    复用现有 run_command，保持返回类型一致 (stdout, stderr, returncode)。

    Note: ``remote_cmd`` is passed to the remote shell verbatim. Callers
    MUST shlex.quote() any untrusted values interpolated into the command.

    Resolves the default frontend server via FRONTEND_SERVERS['default'],
    falling back to the first entry if 'default' is absent.
    """
    frontend_server = _get_default_frontend_server()
    target_host = frontend_server["host"]
    target_port = frontend_server["port"]
    target_user = frontend_server.get("user", "root")

    return run_command([
        'ssh', '-p', str(target_port),
        '-o', 'StrictHostKeyChecking=no',
        '-o', 'ConnectTimeout=60',
        f'{target_user}@{target_host}',
        remote_cmd
    ], timeout=timeout)

def execute_frontend_deploy(package_name: str, task_id: str):
    frontend_deploy_results[task_id] = {'status': 'running', 'output': '', 'error': ''}
    
    packages, error = get_frontend_packages()
    if error:
        frontend_deploy_results[task_id] = {'status': 'error', 'output': '', 'error': error}
        return
    
    target_pkg = None
    for p in packages:
        if p['name'] == package_name:
            target_pkg = p
            break
    
    if not target_pkg:
        frontend_deploy_results[task_id] = {'status': 'error', 'output': '', 'error': f'Package not found: {package_name}'}
        return
    
    zip_path = target_pkg['path']
    temp_dir = f"/tmp/frontend_deploy_{task_id}"
    
    logger.info(f"[FRONTEND DEPLOY] Starting deploy for {package_name}")
    logger.info(f"[FRONTEND DEPLOY] Zip path: {zip_path}")

    # 获取默认前端服务器配置
    frontend_server = _get_default_frontend_server()
    target_host = frontend_server["host"]
    target_port = frontend_server["port"]
    target_path = frontend_server["nginx_path"]
    target_user = frontend_server.get("user", "root")

    logger.info(f"[FRONTEND DEPLOY] Target: {target_user}@{target_host}:{target_path}")

    # 部署目标改为 nginx_path 下的同名子目录，便于多前端隔离
    _validate_package_name(package_name)
    target_subdir = package_name
    target_full_path = f'{target_path}/{target_subdir}'

    output_lines = []
    output_lines.append(f'Starting frontend deployment: {package_name}')
    output_lines.append(f'Package: {zip_path}')
    output_lines.append(f'Target: {target_user}@{target_host}:{target_full_path}')
    output_lines.append('')

    try:
        os.makedirs(temp_dir, exist_ok=True)
        output_lines.append('[1/7] Creating temp directory... OK')

        stdout, stderr, code = run_command(['unzip', '-o', zip_path, '-d', temp_dir], timeout=60)
        if code != 0:
            raise Exception(f'Unzip failed: {stderr}')
        output_lines.append('[2/7] Unzipping package... OK')

        extract_dirs = os.listdir(temp_dir)
        if not extract_dirs:
            raise Exception('Empty package')

        content_dir = os.path.join(temp_dir, extract_dirs[0])
        if os.path.isdir(content_dir):
            files = os.listdir(content_dir)
        else:
            files = extract_dirs

        output_lines.append(f'[3/7] Extracted {len(files)} files')

        # 4. 删除旧目录（先清干净再部署，避免旧文件残留）
        stdout, stderr, code = run_ssh_command(
            f'rm -rf {shlex.quote(target_full_path)}',
            timeout=60
        )
        if code != 0:
            raise Exception(f'Remove old target dir failed: {stderr}')
        output_lines.append(f'[4/7] Removing old target dir {target_full_path}... OK')

        # 5. SCP 部署
        stdout, stderr, code = run_command([
            'scp', '-r', '-P', str(target_port), '-o', 'StrictHostKeyChecking=no', '-o', 'ConnectTimeout=60',
            content_dir + '/',
            f'{target_user}@{target_host}:{target_full_path}/'
        ], timeout=300)

        if code != 0:
            raise Exception(f'SCP transfer failed: {stderr}')

        output_lines.append('[5/7] Transferring files via SCP... OK')

        # 6. 设置权限（避免 nginx worker 读取权限不足）；chmod -R 可能耗时较长，给 300s
        stdout, stderr, code = run_ssh_command(
            f'chmod -R 755 {shlex.quote(target_full_path)}',
            timeout=300
        )
        if code != 0:
            raise Exception(
                f'Files uploaded but chmod failed: {stderr}. '
                f'手动执行: ssh -p {target_port} {target_user}@{target_host} '
                f'"chmod -R 755 {target_full_path}"'
            )
        output_lines.append('[6/7] Setting permissions (chmod -R 755)... OK')

        output_lines.append('[7/7] Deployment completed!')
        output_lines.append('')
        output_lines.append(f'✓ Frontend deployed successfully to {target_full_path}')
        
        frontend_deploy_results[task_id] = {
            'status': 'success',
            'output': '\n'.join(output_lines),
            'completed_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
        
        logger.info(f'[FRONTEND DEPLOY SUCCESS] Package: {package_name}, TaskID: {task_id}')
        
    except Exception as e:
        logger.error(f'[FRONTEND DEPLOY ERROR] Package: {package_name}, Error: {str(e)}')
        output_lines.append(f'ERROR: {str(e)}')
        frontend_deploy_results[task_id] = {
            'status': 'error',
            'output': '\n'.join(output_lines),
            'error': str(e),
            'completed_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
    finally:
        try:
            if os.path.exists(temp_dir):
                import shutil
                shutil.rmtree(temp_dir)
        except:
            pass

def execute_frontend_upload(zip_path: str, task_id: str):
    start_time = time.time()
    frontend_deploy_results[task_id] = {
        'status': 'running',
        'output': '',
        'start_time': start_time
    }

    temp_extract_dir = f"/tmp/frontend_extract_{task_id}"

    try:
        # 从 zip 文件名提取 package_name（去掉 .zip 后缀），用于子目录命名
        zip_basename = os.path.basename(zip_path)
        package_name = zip_basename[:-4] if zip_basename.endswith('.zip') else zip_basename
        _validate_package_name(package_name)

        # 解压
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(temp_extract_dir)

        # 检查目录结构
        items = os.listdir(temp_extract_dir)
        dirs = [i for i in items if os.path.isdir(os.path.join(temp_extract_dir, i))]
        files = [i for i in items if os.path.isfile(os.path.join(temp_extract_dir, i))]

        if len(dirs) == 1 and len(files) == 0:
            # 单目录结构，直接使用
            content_dir = os.path.join(temp_extract_dir, dirs[0])
        elif len(dirs) == 0 and len(files) > 0:
            # 无子目录，直接使用根目录
            content_dir = temp_extract_dir
        else:
            # 多内容，报错
            frontend_deploy_results[task_id] = {
                'status': 'error',
                'output': '',
                'error': '压缩包格式不对，请重新打包后上传（应为一个目录包含所有文件）',
                'start_time': start_time,
                'duration': time.time() - start_time
            }
            return

        # 获取前端服务器配置
        frontend_server = _get_default_frontend_server()
        target_host = frontend_server["host"]
        target_port = frontend_server["port"]
        target_path = frontend_server["nginx_path"]
        target_user = frontend_server.get("user", "root")

        # 部署到 nginx_path 下的同名子目录
        target_full_path = f'{target_path}/{package_name}'

        # 1) 删除旧目录
        stdout, stderr, code = run_ssh_command(
            f'rm -rf {shlex.quote(target_full_path)}',
            timeout=60
        )
        if code != 0:
            raise Exception(f'Remove old target dir failed: {stderr}')

        # 2) SCP 部署
        stdout, stderr, code = run_command([
            'scp', '-r', '-P', str(target_port),
            '-o', 'StrictHostKeyChecking=no',
            content_dir + '/',
            f'{target_user}@{target_host}:{target_full_path}/'
        ], timeout=300)

        if code != 0:
            raise Exception(f'SCP failed: {stderr}')

        # 3) 设置权限（避免 nginx worker 读取权限不足）；chmod -R 可能耗时较长，给 300s
        stdout, stderr, code = run_ssh_command(
            f'chmod -R 755 {shlex.quote(target_full_path)}',
            timeout=300
        )
        if code != 0:
            raise Exception(
                f'Files uploaded but chmod failed: {stderr}. '
                f'手动执行: ssh -p {target_port} {target_user}@{target_host} '
                f'"chmod -R 755 {target_full_path}"'
            )

        duration = time.time() - start_time
        frontend_deploy_results[task_id] = {
            'status': 'success',
            'output': f'前端部署成功到 {target_full_path}',
            'completed_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'start_time': start_time,
            'duration': duration,
            'target_path': target_full_path
        }
    except Exception as e:
        frontend_deploy_results[task_id] = {
            'status': 'error',
            'output': '',
            'error': str(e),
            'completed_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'start_time': start_time,
            'duration': time.time() - start_time
        }
    finally:
        import shutil
        if os.path.exists(temp_extract_dir):
            shutil.rmtree(temp_extract_dir)

# 部署耗时历史（最近 N 次），用于估算剩余时间
DEPLOY_DURATION_HISTORY = {}
DEPLOY_HISTORY_MAX = 5

def _record_deploy_duration(service: str, duration: float):
    """记录本次部署耗时，供前端估算剩余时间"""
    if service not in DEPLOY_DURATION_HISTORY:
        DEPLOY_DURATION_HISTORY[service] = []
    history = DEPLOY_DURATION_HISTORY[service]
    history.append(duration)
    if len(history) > DEPLOY_HISTORY_MAX:
        history.pop(0)
    logger.info(f"[DEPLOY DURATION] Service: {service}, Duration: {duration:.1f}s, Avg: {sum(history)/len(history):.1f}s")

def get_estimated_duration(service: str) -> float:
    """获取服务的预估部署时长（秒），无历史时返回默认值"""
    history = DEPLOY_DURATION_HISTORY.get(service, [])
    if history:
        return sum(history) / len(history)
    return 90.0  # 默认预估 90 秒

def execute_deploy_script(service: str, task_id: str):
    service_dir = os.path.join(DEPLOY_BASE_DIR, service)
    script_path = 'auto-deploy.sh'
    script_full_path = os.path.join(service_dir, script_path)

    start_time = time.time()
    deploy_results[task_id] = {
        'status': 'running',
        'output': '',
        'error': '',
        'start_time': start_time,
        'service': service
    }
    deploy_output_buffers[task_id] = []

    # 从配置获取 deployment 信息
    deploy_info = SERVICE_DEPLOYMENTS.get(service, {})
    deployment_name = deploy_info.get('deployment_name', service)
    namespace = deploy_info.get('namespace', 'sn-dljy')

    if not os.path.exists(script_full_path):
        deploy_results[task_id] = {'status': 'error', 'output': '', 'error': f'Script not found: {script_full_path}'}
        deploy_output_buffers[task_id].append(f'error: Script not found: {script_full_path}\n')
        return

    try:
        # 传递参数：SERVICE_NAME DEPLOYMENT_NAME NAMESPACE
        proc = subprocess.Popen(
            ['bash', script_path, service, deployment_name, namespace],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            cwd=service_dir
        )

        logger.info(f"[DEPLOY] Starting deploy for {service}, dir: {service_dir}")
        logger.info(f"[DEPLOY] Args: service={service}, deployment={deployment_name}, namespace={namespace}")

        for line in iter(proc.stdout.readline, b''):
            if line:
                decoded_line = line.decode('utf-8', errors='ignore')
                deploy_output_buffers[task_id].append(decoded_line)
                if decoded_line.strip():
                    logger.info(f"[DEPLOY OUTPUT] {decoded_line.strip()}")

        proc.wait()
        code = proc.returncode

        duration = time.time() - start_time
        deploy_output_buffers[task_id].append('-' * 50 + '\n')
        if code == 0:
            deploy_output_buffers[task_id].append(f'[Deploy] Deploy completed successfully! Duration: {duration:.1f}s\n')
            logger.info(f"[DEPLOY SUCCESS] Service: {service}, TaskID: {task_id}, ExitCode: {code}, Duration: {duration:.1f}s")
            _record_deploy_duration(service, duration)
        else:
            deploy_output_buffers[task_id].append(f'[Deploy] Deploy failed with exit code: {code}, Duration: {duration:.1f}s\n')
            logger.error(f"[DEPLOY FAILED] Service: {service}, TaskID: {task_id}, ExitCode: {code}, Duration: {duration:.1f}s")

        deploy_results[task_id] = {
            'status': 'success' if code == 0 else 'error',
            'output': ''.join(deploy_output_buffers[task_id]),
            'exit_code': code,
            'completed_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'working_dir': service_dir,
            'start_time': start_time,
            'duration': duration,
            'service': service
        }
    except Exception as e:
        duration = time.time() - start_time
        logger.error(f"[DEPLOY ERROR] Service: {service}, TaskID: {task_id}, Error: {str(e)}")
        deploy_results[task_id] = {
            'status': 'error',
            'output': '',
            'error': str(e),
            'completed_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'working_dir': service_dir,
            'start_time': start_time,
            'duration': duration,
            'service': service
        }
        deploy_output_buffers[task_id].append(f'error: {str(e)}\n')

@app.get("/", response_class=HTMLResponse)
async def root():
    with open(os.path.join(BASE_DIR, "templates", "index.html"), "r", encoding="utf-8") as f:
        return f.read()

@app.get("/api/filebrowser/services")
async def api_filebrowser_services():
    """获取所有可部署服务列表（基于 infrastructure.json 的 service_deployments）"""
    services = []
    for service_name, config in SERVICE_DEPLOYMENTS.items():
        services.append({
            'name': service_name,
            'deployment_name': config.get('deployment_name', service_name),
            'namespace': config.get('namespace', 'sn-dljy')
        })
    return {'services': services}

@app.get("/api/services/list")
async def api_services_list():
    """获取所有服务列表（包括从 filebrowser 目录扫描的服务）"""
    all_services = {}

    # 1. 从 service_deployments 获取（优先，有完整映射）
    for service_name, config in SERVICE_DEPLOYMENTS.items():
        all_services[service_name] = {
            'name': service_name,
            'deployment_name': config.get('deployment_name', service_name),
            'namespace': config.get('namespace', 'sn-dljy'),
            'source': 'config'
        }

    # 2. 从 filebrowser 目录补充（如果没有在配置中定义）
    fb_services = get_filebrowser_services()
    for service_name in fb_services:
        if service_name not in all_services:
            all_services[service_name] = {
                'name': service_name,
                'deployment_name': service_name,  # 默认使用服务名作为 deployment 名
                'namespace': NAMESPACES[0] if NAMESPACES else 'sn-dljy',
                'source': 'filebrowser'
            }

    return {'services': list(all_services.values())}

@app.get("/api/pods/kubectl")
async def api_pods_kubectl(namespace: str = Query(...), deployment: str = Query("")):
    """使用 kubectl get pod 命令返回 Pod 列表的原始输出（包含完整状态）"""
    if namespace not in NAMESPACES:
        return JSONResponse({'error': 'Invalid namespace'}, status_code=400)

    # 使用 kubectl get pod 原始输出（带 -o wide 展示更多信息）
    if deployment:
        cmd = ['get', 'pods', '-n', namespace, '-l', f'app={deployment}', '-o', 'wide', '--no-headers']
    else:
        cmd = ['get', 'pods', '-n', namespace, '-o', 'wide', '--no-headers']

    stdout, stderr, code = run_kubectl(cmd, timeout=30)
    if code != 0:
        return JSONResponse({'error': stderr or 'kubectl failed'}, status_code=500)

    # 解析每一行
    pods = []
    for line in stdout.strip().split('\n'):
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) >= 6:
            pod_info = {
                'name': parts[0],
                'ready': parts[1],
                'status': parts[2],
                'restarts': parts[3],
                'age': parts[4],
                'ip': parts[5] if len(parts) > 5 else '',
                'node': parts[6] if len(parts) > 6 else '',
                'raw': line
            }
            pods.append(pod_info)

    return {'pods': pods, 'raw_output': stdout}

@app.post("/api/login")
async def api_login(req: LoginRequest):
    ip = "unknown"
    if req.username in USERS and USERS[req.username] == req.password:
        logger.info(f"[LOGIN SUCCESS] User: {req.username}, IP: {ip}")
        return {"success": True, "message": "登录成功"}
    logger.warning(f"[LOGIN FAILED] User: {req.username}, IP: {ip}")
    return {"success": False, "message": "用户名或密码错误"}

@app.get("/api/config")
async def api_config():
    return {
        'services': SERVICES,
        'namespaces': NAMESPACES
    }

@app.get("/api/status")
async def api_status():
    stdout, stderr, code = run_kubectl(['cluster-info'])
    
    if code != 0:
        return JSONResponse({
            'status': 'disconnected',
            'error': f'Cannot connect to cluster: {stderr}'
        })
    
    result = {'status': 'connected', 'namespaces': NAMESPACES, 'deployments': {}}
    
    for ns in NAMESPACES:
        deployments, _ = get_deployments(ns)
        pods, _ = get_pods(ns)
        result['deployments'][ns] = {
            'count': len(deployments),
            'pods': len(pods)
        }
    
    return result

@app.get("/api/deployments")
async def api_deployments(namespace: str = Query(...)):
    if namespace not in NAMESPACES:
        return JSONResponse({'error': 'Invalid namespace'}, status_code=400)
    
    deployments, error = get_deployments(namespace)
    if error:
        return JSONResponse({'error': error}, status_code=500)
    return {'deployments': deployments}

@app.get("/api/pods")
async def api_pods(namespace: str = Query(...), deployment: str = Query("")):
    if namespace not in NAMESPACES:
        return JSONResponse({'error': 'Invalid namespace'}, status_code=400)
    
    pods, error = get_pods(namespace, deployment)
    if error:
        return JSONResponse({'error': error}, status_code=500)
    return {'pods': pods}

@app.get("/api/logs")
async def api_logs(
    pod: str = Query(...),
    namespace: str = Query(...),
    lines: int = Query(100),
    time_filter: str = Query(None)
):
    if namespace not in NAMESPACES:
        return JSONResponse({'error': 'Invalid namespace'}, status_code=400)

    if not pod:
        return JSONResponse({'error': 'pod is required'}, status_code=400)

    logger.info(f"[VIEW LOGS] Namespace: {namespace}, Pod: {pod}, Lines: {lines}, TimeFilter: {time_filter}")

    logs, log_source, error = get_pod_logs(pod, namespace, lines, time_filter)
    
    if error or not logs:
        logger.warning(f"[VIEW LOGS] No logs found - Pod: {pod}, Namespace: {namespace}")
        return JSONResponse({
            'logs': [],
            'lines': 0,
            'message': '未找到日志，Pod可能未运行或日志已过期',
            'pod': pod,
            'namespace': namespace,
            'source': log_source
        })
    
    logger.info(f"[VIEW LOGS] Success - Pod: {pod}, Lines: {len(logs)}")
    return JSONResponse({
        'logs': logs,
        'lines': len(logs),
        'source': log_source,
        'pod': pod,
        'namespace': namespace,
        'message': f'成功加载 {len(logs)} 条日志'
    })

@app.get("/api/download")
async def api_download(
    pod: str = Query(...),
    namespace: str = Query(...),
    lines: int = Query(1000)
):
    logs, _, error = get_pod_logs(pod, namespace, lines)
    
    if error or not logs:
        logger.warning(f"[DOWNLOAD FAILED] No logs - Pod: {pod}, Namespace: {namespace}")
        raise HTTPException(status_code=404, detail="未找到日志")
    
    content = '\n'.join(logs)
    filename = f"logs_{namespace}_{pod}_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
    
    logger.info(f"[DOWNLOAD] Namespace: {namespace}, Pod: {pod}, Lines: {len(logs)}, File: {filename}")
    
    async def iterfile():
        yield content.encode('utf-8')
    
    return StreamingResponse(
        iterfile(),
        media_type="text/plain",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"}
    )

@app.post("/api/deploy")
async def api_deploy(req: DeployRequest):
    if req.service not in SERVICES:
        logger.warning(f"[DEPLOY FAILED] Service not found: {req.service}")
        return JSONResponse({'error': 'Invalid service'}, status_code=400)
    
    task_id = f"{req.service}_{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}"
    
    if req.schedule_time:
        schedule_dt = datetime.datetime.strptime(req.schedule_time, '%Y-%m-%d %H:%M:%S')
        delay = (schedule_dt - datetime.datetime.now()).total_seconds()
        
        if delay > 0:
            deploy_tasks[task_id] = {
                'service': req.service,
                'schedule_time': req.schedule_time,
                'status': 'scheduled'
            }
            threading.Timer(delay, execute_deploy_script, args=(req.service, task_id)).start()
            logger.info(f"[DEPLOY SCHEDULED] Service: {req.service}, Time: {req.schedule_time}, TaskID: {task_id}")
            return {'success': True, 'task_id': task_id, 'message': f'已安排在 {req.schedule_time} 执行'}
    
    threading.Thread(target=execute_deploy_script, args=(req.service, task_id)).start()
    logger.info(f"[DEPLOY STARTED] Service: {req.service}, TaskID: {task_id}")
    return {'success': True, 'task_id': task_id, 'message': '部署已开始'}

@app.get("/api/deploy/status/{task_id}")
async def api_deploy_status(task_id: str):
    if task_id in deploy_results:
        result = dict(deploy_results[task_id])
        # 附加预估总时长（用于前端进度条计算剩余时间）
        service = result.get('service')
        if service and result.get('status') == 'running':
            result['estimated_total'] = get_estimated_duration(service)
        return {'task_id': task_id, **result}
    elif task_id in deploy_tasks:
        return {'task_id': task_id, **deploy_tasks[task_id]}
    return JSONResponse({'error': 'Task not found'}, status_code=404)

@app.get("/api/deploy/logs/{task_id}")
async def api_deploy_logs(task_id: str):
    if task_id not in deploy_results:
        return JSONResponse({'error': 'Task not found'}, status_code=404)
    
    result = deploy_results[task_id]
    return JSONResponse({
        'output': result.get('output', ''),
        'error': result.get('error', ''),
        'status': result.get('status', '')
    })

@app.get("/api/deploy/stream/{task_id}")
async def api_deploy_stream(task_id: str):
    async def event_generator():
        last_index = 0
        while True:
            if task_id in deploy_output_buffers:
                buffers = deploy_output_buffers[task_id]
                if last_index < len(buffers):
                    new_lines = ''.join(buffers[last_index:])
                    last_index = len(buffers)
                    yield f"data: {new_lines}\n\n"
            
            if task_id in deploy_results:
                result = deploy_results[task_id]
                if result.get('status') in ['success', 'error']:
                    yield f"data: [Deploy] Status: {result['status']}\n\n"
                    yield "event: done\ndata: done\n\n"
                    break
            
            await asyncio.sleep(0.5)
    
    return StreamingResponse(event_generator(), media_type="text/event-stream")

@app.get("/api/frontend/packages")
async def api_frontend_packages():
    try:
        packages, error = get_frontend_packages()
        if error:
            logger.error(f"[FRONTEND API] Error: {error}")
            return JSONResponse({'error': error, 'packages': []}, status_code=200)
        return {'packages': packages}
    except Exception as e:
        logger.error(f"[FRONTEND API] Exception: {str(e)}")
        return JSONResponse({'error': str(e), 'packages': []}, status_code=200)

@app.post("/api/frontend/deploy")
async def api_frontend_deploy(req: FrontendDeployRequest):
    task_id = f"frontend_{req.package_name}_{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}"
    
    threading.Thread(target=execute_frontend_deploy, args=(req.package_name, task_id)).start()
    logger.info(f"[FRONTEND DEPLOY STARTED] Package: {req.package_name}, TaskID: {task_id}")
    return {'success': True, 'task_id': task_id, 'message': '前端部署已开始'}

@app.get("/api/frontend/deploy/status/{task_id}")
async def api_frontend_deploy_status(task_id: str):
    if task_id in frontend_deploy_results:
        return {'task_id': task_id, **frontend_deploy_results[task_id]}
    return JSONResponse({'error': 'Task not found'}, status_code=404)

@app.post("/api/deploy/upload")
async def api_deploy_upload(
    service: str = Form(...),
    file: UploadFile = File(...)
):
    if not file.filename.endswith('.jar'):
        return JSONResponse({'error': 'Only .jar files allowed'}, status_code=400)

    task_id = f"deploy_{service}_{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}"

    # 保存上传文件到临时目录
    upload_dir = f"/tmp/upload_{task_id}"
    os.makedirs(upload_dir, exist_ok=True)
    local_path = os.path.join(upload_dir, file.filename)

    with open(local_path, 'wb') as f:
        content = await file.read()
        f.write(content)

    # 获取默认部署服务器配置
    deploy_server = DEPLOY_SERVERS.get("default", DEPLOY_SERVERS[list(DEPLOY_SERVERS.keys())[0]])
    target_base_dir = deploy_server["base_dir"]

    # 目标目录
    target_dir = f"{target_base_dir}/{service}"

    # 部署记录日志文件
    deploy_log_file = os.path.join(BASE_DIR, "deploy_history.log")

    # 写入部署记录
    deploy_record = {
        'task_id': task_id,
        'timestamp': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'service': service,
        'file': file.filename,
        'status': 'uploading',
        'target_dir': target_dir
    }

    try:
        # 记录开始
        with open(deploy_log_file, 'a', encoding='utf-8') as log:
            log.write(f"{json.dumps(deploy_record, ensure_ascii=False)}\n")

        try:
            # 确保目标目录存在
            if not os.path.exists(target_dir):
                os.makedirs(target_dir, exist_ok=True)
                logger.info(f"[CREATE DIR] Directory created: {target_dir}")

            # 使用 cp 命令复制文件到目标目录
            target_path = os.path.join(target_dir, file.filename)
            stdout, stderr, code = run_command(['cp', local_path, target_path], timeout=60)

            if code != 0:
                raise Exception(f'cp failed: {stderr}')

            logger.info(f"[UPLOAD] File copied to {target_path}")

            # 记录成功
            deploy_record['status'] = 'uploaded'
            with open(deploy_log_file, 'a', encoding='utf-8') as log:
                log.write(f"{json.dumps(deploy_record, ensure_ascii=False)}\n")

            # 触发部署
            threading.Thread(target=execute_deploy_script, args=(service, task_id)).start()

            return {'success': True, 'task_id': task_id, 'message': '上传成功，部署已开始'}
        except Exception as e:
            deploy_record['status'] = 'failed'
            deploy_record['error'] = str(e)
            with open(deploy_log_file, 'a', encoding='utf-8') as log:
                log.write(f"{json.dumps(deploy_record, ensure_ascii=False)}\n")
            return JSONResponse({'error': str(e)}, status_code=500)
    finally:
        # 清理临时文件
        import shutil
        if os.path.exists(upload_dir):
            shutil.rmtree(upload_dir)

@app.post("/api/frontend/upload")
async def api_frontend_upload(file: UploadFile = File(...)):
    if not file.filename.endswith('.zip'):
        return JSONResponse({'error': 'Only .zip files allowed'}, status_code=400)

    task_id = f"frontend_{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}"

    upload_dir = f"/tmp/frontend_{task_id}"
    os.makedirs(upload_dir, exist_ok=True)
    local_path = os.path.join(upload_dir, file.filename)

    with open(local_path, 'wb') as f:
        content = await file.read()
        f.write(content)

    threading.Thread(target=execute_frontend_upload, args=(local_path, task_id)).start()

    return {'success': True, 'task_id': task_id, 'message': '上传成功，处理中...'}

@app.post("/api/pods/restart")
async def api_pods_restart(req: PodRestartRequest):
    if req.namespace not in NAMESPACES:
        return JSONResponse({'error': 'Invalid namespace'}, status_code=400)

    if not req.pods:
        return JSONResponse({'error': 'No pods specified'}, status_code=400)

    results = []
    for pod in req.pods:
        stdout, stderr, code = run_kubectl(['delete', 'pod', pod, '-n', req.namespace])
        if code == 0:
            results.append({'pod': pod, 'status': 'success'})
        else:
            results.append({'pod': pod, 'status': 'error', 'error': stderr})

    success_count = len([r for r in results if r['status'] == 'success'])
    return {'success': True, 'message': f'已重启 {success_count} 个 Pod', 'results': results}

def main():
    print()
    print('=' * 60)
    print('  K8s Tool Web v1.0')
    print('=' * 60)
    print(f'  Namespaces: {", ".join(NAMESPACES)}')
    print(f'  Services: {len(SERVICES)}')
    print(f'  Port: http://0.0.0.0:{PORT}')
    print()
    print(f'  Users: {", ".join(USERS.keys())}')
    print(f'  (Edit users.json to add/change users)')
    print()
    print('  Stop: Ctrl + C')
    print('=' * 60)
    print()
    uvicorn.run(app, host='0.0.0.0', port=PORT, log_level="warning")

if __name__ == '__main__':
    main()
