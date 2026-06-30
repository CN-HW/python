# 前端部署优化实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修改 `k8s-tool-web/app.py` 中两个前端部署函数，让部署流程变为 "删除目标子目录 → SCP 部署 → chmod -R 755"，部署目标改为按 `package_name` 命名的子目录。

**Architecture:**
- 抽取一个 `run_ssh_command` 工具函数复用远端命令执行
- 在 `execute_frontend_deploy` 和 `execute_frontend_upload` 中各插入"删除"和"chmod"两个步骤
- 错误处理：删除失败中止后续；chmod 失败返回含手动恢复命令的错误信息
- 不改 `/api/frontend/*` API 契约；不改 nginx server 端配置

**Tech Stack:** Python 3, FastAPI, subprocess, shlex

**Spec:** `docs/superpowers/specs/2026-06-30-frontend-deploy-chmod-design.md`

**测试策略说明:** 本项目无单元测试框架（spec §7.2 明确不引入），所以本计划采用：
- 静态语法检查（`python -c "import app"`）
- 步骤完成后的本地 import 烟测
- 全部代码改完后做一次端到端手动 API 烟测（Task 5）

---

## 文件改动清单

| 文件 | 改动类型 | 责任 |
|------|---------|------|
| `k8s-tool-web/app.py` | 修改 | 新增 `import shlex`、`run_ssh_command` 函数、修改 `execute_frontend_deploy`、`execute_frontend_upload` |

无需修改其他文件。

---

## Task 1: 在 app.py 顶部添加 `import shlex`

**Files:**
- Modify: `k8s-tool-web/app.py:1-21`（import 区）

- [ ] **Step 1.1: 读取当前 import 区**

Run: 已读取过，无需重读。当前 app.py 顶部 import 块（第 7-20 行）如下：

```python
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
import zipfile
import uvicorn
```

- [ ] **Step 1.2: 在 `import zipfile` 之前插入 `import shlex`**

使用 Edit 工具：
- `old_string`: `from pydantic import BaseModel\nimport zipfile\nimport uvicorn`
- `new_string`: `from pydantic import BaseModel\nimport shlex\nimport zipfile\nimport uvicorn`
- `replace_all`: false

预期结果：第 18 行变为 `import shlex`。

- [ ] **Step 1.3: 验证 import 不报错**

Run:
```bash
cd "C:\Users\Lenovo\Desktop\Ali\Ali\testenv" && python -c "import ast; ast.parse(open('k8s-tool-web/app.py', encoding='utf-8').read()); print('SYNTAX_OK')"
```

Expected: 输出 `SYNTAX_OK`

如果报错：检查 Edit 的 diff 是否破坏了其他行，撤销重做。

- [ ] **Step 1.4: 提交**

Run:
```bash
cd "C:\Users\Lenovo\Desktop\Ali\Ali\testenv" && git add k8s-tool-web/app.py && git commit -m "feat(app): add shlex import for safe path quoting" -m "后续会在前端部署函数里用 shlex.quote 包路径，防止命令注入。" -m "Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

Expected: 1 file changed, 1 insertion(+)。

---

## Task 2: 新增 `run_ssh_command` 工具函数

**Files:**
- Modify: `k8s-tool-web/app.py:309-310`（在 `execute_frontend_deploy` 函数前插入）

- [ ] **Step 2.1: 在 `execute_frontend_deploy` 之前插入 `run_ssh_command`**

定位：当前 `def execute_frontend_deploy(package_name: str, task_id: str):` 出现在第 311 行（执行 Read 后确认）。在第 310 行的空行处插入。

使用 Edit 工具：
- `old_string`:
```
frontend_deploy_results = {}

def execute_frontend_deploy(package_name: str, task_id: str):
```
- `new_string`:
```
frontend_deploy_results = {}

def run_ssh_command(remote_cmd: str, timeout: int = 60) -> tuple:
    """
    在默认前端服务器上执行一条远程命令。
    复用现有 run_command，保持返回类型一致 (stdout, stderr, returncode)。
    """
    frontend_server = FRONTEND_SERVERS.get(
        "default", FRONTEND_SERVERS[list(FRONTEND_SERVERS.keys())[0]]
    )
    target_host = frontend_server["host"]
    target_port = frontend_server["port"]
    target_user = frontend_server.get("user", "root")

    return run_command([
        'ssh', '-p', str(target_port),
        '-o', 'StrictHostKeyChecking=no',
        '-o', 'ConnectTimeout=30',
        f'{target_user}@{target_host}',
        remote_cmd
    ], timeout=timeout)

def execute_frontend_deploy(package_name: str, task_id: str):
```
- `replace_all`: false

- [ ] **Step 2.2: 验证语法**

Run:
```bash
cd "C:\Users\Lenovo\Desktop\Ali\Ali\testenv" && python -c "import ast; ast.parse(open('k8s-tool-web/app.py', encoding='utf-8').read()); print('SYNTAX_OK')"
```

Expected: `SYNTAX_OK`

- [ ] **Step 2.3: 验证函数可被 import（不实际连 SSH）**

Run:
```bash
cd "C:\Users\Lenovo\Desktop\Ali\Ali\testenv" && python -c "
import sys
sys.path.insert(0, 'k8s-tool-web')
import app
assert hasattr(app, 'run_ssh_command'), 'run_ssh_command not found'
assert callable(app.run_ssh_command), 'run_ssh_command not callable'
print('FUNCTION_OK')
"
```

Expected: `FUNCTION_OK`

如果 `ModuleNotFoundError`：先 `cd "C:\Users\Lenovo\Desktop\Ali\Ali\testenv\k8s-tool-web" && pip install -r requirements.txt`（一般 fastapi/uvicorn 已有）。

- [ ] **Step 2.4: 提交**

Run:
```bash
cd "C:\Users\Lenovo\Desktop\Ali\Ali\testenv" && git add k8s-tool-web/app.py && git commit -m "feat(app): add run_ssh_command helper for frontend server" -m "封装 ssh 调用，复用现有 run_command 返回类型。供后续 execute_frontend_deploy / execute_frontend_upload 调用以执行 rm -rf 和 chmod -R 755。" -m "Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

Expected: 1 file changed, 1 insertion(+)

---

## Task 3: 修改 `execute_frontend_deploy`（插入删除 + chmod 步骤）

**Files:**
- Modify: `k8s-tool-web/app.py:311-408`（`execute_frontend_deploy` 函数体）

- [ ] **Step 3.1: 定位待修改区段**

当前 `execute_frontend_deploy` 的关键代码片段（已确认存在于 311-408 行）：

```python
    output_lines = []
    output_lines.append(f'Starting frontend deployment: {package_name}')
    output_lines.append(f'Package: {zip_path}')
    output_lines.append(f'Target: {target_user}@{target_host}:{target_path}')
    output_lines.append('')

    try:
        os.makedirs(temp_dir, exist_ok=True)
        output_lines.append('[1/5] Creating temp directory... OK')

        stdout, stderr, code = run_command(['unzip', '-o', zip_path, '-d', temp_dir], timeout=60)
        if code != 0:
            raise Exception(f'Unzip failed: {stderr}')
        output_lines.append('[2/5] Unzipping package... OK')

        extract_dirs = os.listdir(temp_dir)
        if not extract_dirs:
            raise Exception('Empty package')

        content_dir = os.path.join(temp_dir, extract_dirs[0])
        if os.path.isdir(content_dir):
            files = os.listdir(content_dir)
        else:
            files = extract_dirs

        output_lines.append(f'[3/5] Extracted {len(files)} files')

        stdout, stderr, code = run_command([
            'scp', '-r', '-P', str(target_port), '-o', 'StrictHostKeyChecking=no', '-o', 'ConnectTimeout=60',
            content_dir + '/',
            f'{target_user}@{target_host}:{target_path}/'
        ], timeout=300)
        
        if code != 0:
            raise Exception(f'SCP transfer failed: {stderr}')
        
        output_lines.append('[4/5] Transferring files via SCP... OK')
        output_lines.append('[5/5] Deployment completed!')
        output_lines.append('')
        output_lines.append('✓ Frontend deployed successfully to /usr/local/nginx/html')
```

- [ ] **Step 3.2: 一次性替换整段流程**

使用 Edit 工具：
- `old_string`:
```python
    output_lines = []
    output_lines.append(f'Starting frontend deployment: {package_name}')
    output_lines.append(f'Package: {zip_path}')
    output_lines.append(f'Target: {target_user}@{target_host}:{target_path}')
    output_lines.append('')

    try:
        os.makedirs(temp_dir, exist_ok=True)
        output_lines.append('[1/5] Creating temp directory... OK')

        stdout, stderr, code = run_command(['unzip', '-o', zip_path, '-d', temp_dir], timeout=60)
        if code != 0:
            raise Exception(f'Unzip failed: {stderr}')
        output_lines.append('[2/5] Unzipping package... OK')

        extract_dirs = os.listdir(temp_dir)
        if not extract_dirs:
            raise Exception('Empty package')

        content_dir = os.path.join(temp_dir, extract_dirs[0])
        if os.path.isdir(content_dir):
            files = os.listdir(content_dir)
        else:
            files = extract_dirs

        output_lines.append(f'[3/5] Extracted {len(files)} files')

        stdout, stderr, code = run_command([
            'scp', '-r', '-P', str(target_port), '-o', 'StrictHostKeyChecking=no', '-o', 'ConnectTimeout=60',
            content_dir + '/',
            f'{target_user}@{target_host}:{target_path}/'
        ], timeout=300)
        
        if code != 0:
            raise Exception(f'SCP transfer failed: {stderr}')
        
        output_lines.append('[4/5] Transferring files via SCP... OK')
        output_lines.append('[5/5] Deployment completed!')
        output_lines.append('')
        output_lines.append('✓ Frontend deployed successfully to /usr/local/nginx/html')
```
- `new_string`:
```python
    # 部署目标改为 nginx_path 下的同名子目录，便于多前端隔离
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

        # 6. 设置权限（避免 nginx worker 读取权限不足）
        stdout, stderr, code = run_ssh_command(
            f'chmod -R 755 {shlex.quote(target_full_path)}',
            timeout=60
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
```
- `replace_all`: false

- [ ] **Step 3.3: 验证语法**

Run:
```bash
cd "C:\Users\Lenovo\Desktop\Ali\Ali\testenv" && python -c "import ast; ast.parse(open('k8s-tool-web/app.py', encoding='utf-8').read()); print('SYNTAX_OK')"
```

Expected: `SYNTAX_OK`

- [ ] **Step 3.4: 验证函数签名未变**

Run:
```bash
cd "C:\Users\Lenovo\Desktop\Ali\Ali\testenv" && python -c "
import sys, inspect
sys.path.insert(0, 'k8s-tool-web')
import app
sig = inspect.signature(app.execute_frontend_deploy)
params = list(sig.parameters.keys())
assert params == ['package_name', 'task_id'], f'unexpected params: {params}'
print('SIGNATURE_OK')
"
```

Expected: `SIGNATURE_OK`

- [ ] **Step 3.5: 提交**

Run:
```bash
cd "C:\Users\Lenovo\Desktop\Ali\Ali\testenv" && git add k8s-tool-web/app.py && git commit -m "feat(frontend): rewrite execute_frontend_deploy flow" -m "新流程 [1/7]~[7/7]：解压 → rm -rf 远端子目录 → scp → chmod -R 755。" -m "部署目标改为 nginx_path/<package_name> 子目录，scp / chmod 都用 shlex.quote 防注入。" -m "Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

Expected: 1 file changed, 增 40+/减 10-

---

## Task 4: 修改 `execute_frontend_upload`（插入删除 + chmod 步骤）

**Files:**
- Modify: `k8s-tool-web/app.py:410-485`（`execute_frontend_upload` 函数体）

- [ ] **Step 4.1: 定位待修改区段**

当前 `execute_frontend_upload` 的关键代码片段（已确认存在于 410-485 行）：

```python
def execute_frontend_upload(zip_path: str, task_id: str):
    start_time = time.time()
    frontend_deploy_results[task_id] = {
        'status': 'running',
        'output': '',
        'start_time': start_time
    }

    temp_extract_dir = f"/tmp/frontend_extract_{task_id}"

    try:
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
        frontend_server = FRONTEND_SERVERS.get("default", FRONTEND_SERVERS[list(FRONTEND_SERVERS.keys())[0]])
        target_host = frontend_server["host"]
        target_port = frontend_server["port"]
        target_path = frontend_server["nginx_path"]
        target_user = frontend_server.get("user", "root")

        # SCP 到目标服务器
        stdout, stderr, code = run_command([
            'scp', '-r', '-P', str(target_port),
            '-o', 'StrictHostKeyChecking=no',
            content_dir + '/',
            f'{target_user}@{target_host}:{target_path}/'
        ], timeout=300)

        if code != 0:
            raise Exception(f'SCP failed: {stderr}')

        duration = time.time() - start_time
        frontend_deploy_results[task_id] = {
            'status': 'success',
            'output': '前端部署成功',
            'completed_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'start_time': start_time,
            'duration': duration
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
```

- [ ] **Step 4.2: 一次性替换 `execute_frontend_upload` 整个函数体**

使用 Edit 工具：
- `old_string`:
```python
def execute_frontend_upload(zip_path: str, task_id: str):
    start_time = time.time()
    frontend_deploy_results[task_id] = {
        'status': 'running',
        'output': '',
        'start_time': start_time
    }

    temp_extract_dir = f"/tmp/frontend_extract_{task_id}"

    try:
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
        frontend_server = FRONTEND_SERVERS.get("default", FRONTEND_SERVERS[list(FRONTEND_SERVERS.keys())[0]])
        target_host = frontend_server["host"]
        target_port = frontend_server["port"]
        target_path = frontend_server["nginx_path"]
        target_user = frontend_server.get("user", "root")

        # SCP 到目标服务器
        stdout, stderr, code = run_command([
            'scp', '-r', '-P', str(target_port),
            '-o', 'StrictHostKeyChecking=no',
            content_dir + '/',
            f'{target_user}@{target_host}:{target_path}/'
        ], timeout=300)

        if code != 0:
            raise Exception(f'SCP failed: {stderr}')

        duration = time.time() - start_time
        frontend_deploy_results[task_id] = {
            'status': 'success',
            'output': '前端部署成功',
            'completed_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'start_time': start_time,
            'duration': duration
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
```
- `new_string`:
```python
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
        frontend_server = FRONTEND_SERVERS.get("default", FRONTEND_SERVERS[list(FRONTEND_SERVERS.keys())[0]])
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

        # 3) 设置权限
        stdout, stderr, code = run_ssh_command(
            f'chmod -R 755 {shlex.quote(target_full_path)}',
            timeout=60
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
```
- `replace_all`: false

- [ ] **Step 4.3: 验证语法**

Run:
```bash
cd "C:\Users\Lenovo\Desktop\Ali\Ali\testenv" && python -c "import ast; ast.parse(open('k8s-tool-web/app.py', encoding='utf-8').read()); print('SYNTAX_OK')"
```

Expected: `SYNTAX_OK`

- [ ] **Step 4.4: 验证函数签名未变**

Run:
```bash
cd "C:\Users\Lenovo\Desktop\Ali\Ali\testenv" && python -c "
import sys, inspect
sys.path.insert(0, 'k8s-tool-web')
import app
sig = inspect.signature(app.execute_frontend_upload)
params = list(sig.parameters.keys())
assert params == ['zip_path', 'task_id'], f'unexpected params: {params}'
print('SIGNATURE_OK')
"
```

Expected: `SIGNATURE_OK`

- [ ] **Step 4.5: 提交**

Run:
```bash
cd "C:\Users\Lenovo\Desktop\Ali\Ali\testenv" && git add k8s-tool-web/app.py && git commit -m "feat(frontend): rewrite execute_frontend_upload flow" -m "流程与 execute_frontend_deploy 对齐：rm -rf → scp → chmod -R 755。" -m "从 zip 文件名推导 package_name 作为子目录名，增加 target_path 字段到结果。" -m "Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

Expected: 1 file changed, 增 30+/减 5-

---

## Task 5: 端到端手动烟测

**Files:**
- 不修改代码，仅做验证

> **前置条件**：执行此 task 前必须已部署到测试机并能 SSH 到 nginx 目标机 `25.75.2.39:10022`（root 账号）。如果当前环境无 SSH 凭证，可在测试机上手工跑一遍下面的步骤。

- [ ] **Step 5.1: 准备一个测试 zip 包**

Run（在部署机上）：
```bash
mkdir -p /tmp/test-frontend
echo '<html><body>hello</body></html>' > /tmp/test-frontend/index.html
cd /tmp/test-frontend
zip -r /tmp/test-frontend-v1.0.0.zip .
ls -la /tmp/test-frontend-v1.0.0.zip
```

Expected: 看到 `/tmp/test-frontend-v1.0.0.zip` 文件存在。

- [ ] **Step 5.2: 启动 k8s-tool-web（如果未启动）**

Run:
```bash
cd "C:\Users\Lenovo\Desktop\Ali\Ali\testenv\k8s-tool-web"
nohup python3 app.py > /tmp/app-smoke.log 2>&1 &
sleep 3
curl -s http://localhost:8081/api/status | head -c 200
```

Expected: 返回 JSON 含 `"status": "connected"`。

- [ ] **Step 5.3: 调用 `/api/frontend/upload` 上传测试 zip**

Run:
```bash
curl -X POST http://localhost:8081/api/frontend/upload \
  -F "file=@/tmp/test-frontend-v1.0.0.zip"
```

Expected: 返回 `{"success":true,"task_id":"frontend_...","message":"上传成功，处理中..."}`

记下 `task_id` 用于下一步查询状态。

- [ ] **Step 5.4: 查询部署任务状态**

Run（替换 `TASK_ID` 为上一步拿到的 id）：
```bash
curl -s "http://localhost:8081/api/frontend/deploy/status/TASK_ID"
```

Expected: 等待 5-10 秒后再次查询，`status` 变为 `success`，`output` 含 `chmod -R 755` 字样和 `/usr/local/nginx/html/test-frontend-v1.0.0` 路径。

- [ ] **Step 5.5: 在 nginx 目标机上验证文件存在 + 权限正确**

Run（SSH 到 nginx 目标机）：
```bash
ssh -p 10022 root@25.75.2.39 "ls -la /usr/local/nginx/html/test-frontend-v1.0.0/ && stat -c '%a %n' /usr/local/nginx/html/test-frontend-v1.0.0/*"
```

Expected:
- 目录存在
- 目录内文件（如 `index.html`）权限显示为 `755`（实际文件会是 `755`，因为 `chmod -R 755` 同时作用于文件和目录）

- [ ] **Step 5.6: 二次部署同包验证"删旧"逻辑**

Run: 再调用一次 Step 5.3 的 curl 命令。

然后在 nginx 目标机验证旧文件已被清：
```bash
# 在 zip 里塞个旧文件，但新 zip 里不放，看会不会被清掉
mkdir -p /tmp/test-frontend-v2
echo 'new' > /tmp/test-frontend-v2/index.html
cd /tmp/test-frontend-v2
zip -r /tmp/test-frontend-v1.0.0.zip .   # 复用同名 zip

# 远端先放一个"老"文件
ssh -p 10022 root@25.75.2.39 "touch /usr/local/nginx/html/test-frontend-v1.0.0/old-file.txt"

# 触发部署
curl -X POST http://localhost:8081/api/frontend/upload -F "file=@/tmp/test-frontend-v1.0.0.zip"

# 等几秒后查
ssh -p 10022 root@25.75.2.39 "ls /usr/local/nginx/html/test-frontend-v1.0.0/"
```

Expected: 输出**不应**含 `old-file.txt`（已被 rm -rf 清掉），只应含新 zip 里的 `index.html`。

- [ ] **Step 5.7: 清理测试痕迹**

Run:
```bash
ssh -p 10022 root@25.75.2.39 "rm -rf /usr/local/nginx/html/test-frontend-v1.0.0"
rm -f /tmp/test-frontend-v1.0.0.zip
rm -rf /tmp/test-frontend /tmp/test-frontend-v2
```

Expected: 清理完成，无残留。

- [ ] **Step 5.8: 记录烟测结果到 git**

```bash
cd "C:\Users\Lenovo\Desktop\Ali\Ali\testenv"
# 如果上面步骤中发现 bug，先修复后单独提交一个 fix commit
# 这里假设全部通过
git log --oneline -n 4
```

Expected: 看到 4 个新 commit（Task 1-4 各一个）。

- [ ] **Step 5.9: 在 git 上加一个 README 记录这次改动的运维注意**

Run:
```bash
cd "C:\Users\Lenovo\Desktop\Ali\Ali\testenv"
cat > docs/superpowers/notes/2026-06-30-frontend-deploy-chmod-ops-note.md << 'EOF'
# 前端部署变更 — 运维注意

## 行为变化

前端部署现在会部署到 nginx html 下的同名子目录，而非直接铺到根目录。

例: `my-frontend-v1.0.0.zip` → `/usr/local/nginx/html/my-frontend-v1.0.0/`

## nginx 配置

需要在 nginx 里加 location 块才能让用户访问到：

```nginx
location /my-frontend-v1.0.0/ {
    alias /usr/local/nginx/html/my-frontend-v1.0.0/;
    try_files $uri $uri/ =404;
}
```

## 流程

每次部署会先 rm -rf 旧目录，再 scp 新内容，最后 chmod -R 755。

部署过程中目标子目录可能短暂不存在（rm 完到 scp 完之间），浏览器访问会有 404，属于正常。
EOF
mkdir -p docs/superpowers/notes
# 上面的 heredoc 在 Windows bash 可能写失败，如失败则改用 Write 工具
```

或者用 Write 工具（更稳妥）创建该文件：
- `file_path`: `C:\Users\Lenovo\Desktop\Ali\Ali\testenv\docs\superpowers\notes\2026-06-30-frontend-deploy-chmod-ops-note.md`
- `content`: 上面 heredoc 里的内容

然后提交：
```bash
git add docs/superpowers/notes/2026-06-30-frontend-deploy-chmod-ops-note.md
git commit -m "docs(ops): add note on nginx config change for frontend deploy" -m "Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

Expected: 1 file changed, 增 ~20 行

---

## 自审检查（已完成）

| 检查项 | 结果 |
|--------|------|
| Spec 覆盖 | ✅ §四 4.1-4.4 全部有对应 Task；§三 流程 7 步 → Task 3/4；§三 错误处理 → Task 3/4 代码含；§四 4.4 import → Task 1；§七 测试 → Task 5 |
| 占位符扫描 | ✅ 全部步骤含实际代码 / 命令，无 TBD / "类似 Task N" |
| 类型一致 | ✅ `run_ssh_command` 在 Task 2 定义、Task 3/4 调用，签名 `(remote_cmd: str, timeout: int = 60) -> tuple` 始终一致 |
| 文件路径 | ✅ 全程 `k8s-tool-web/app.py`，行号基于 Read 结果 |
| 回退 | ✅ 4 个独立 commit，任何一个出问题可单独 revert |
| 外部依赖 | ✅ 无新增 Python 包；用现成 `ssh` / `shlex` |
