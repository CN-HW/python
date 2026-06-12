# 统一部署和日志查看服务 - 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将日志查看、服务部署、前端部署整合到单一页面，3个菜单导航，优化日志搜索、Pod重启功能

**Architecture:** 
- 后端：FastAPI，提供文件上传、部署执行、日志查看、Pod重启API
- 前端：单页面HTML，3个菜单tab（日志查看、服务部署、微服务重启）
- 文件传输：本地文件通过Python读取后SCP到filebrowser节点

**Tech Stack:** Python FastAPI + HTML/JavaScript + kubectl + scp

---

## 文件结构

```
k8s-tool-web/
├── app.py                    # 后端主程序（修改）
├── templates/
│   └── index.html           # 前端页面（重写）
├── requirements.txt
├── config.json
└── users.json
```

---

## 任务分解

### Task 1: 后端 - 日志查看增强

**Files:**
- Modify: `k8s-tool-web/app.py:160-187` (get_pod_logs 函数)
- Modify: `k8s-tool-web/app.py:440-475` (api_logs endpoint)

- [ ] **Step 1: 修改 get_pod_logs 函数，添加时间过滤功能**

在 `get_pod_logs` 函数中添加 `time_filter` 参数，使用 grep -E 过滤日志：

```python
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
```

- [ ] **Step 2: 修改 api_logs endpoint，添加 time_filter 参数**

```python
@app.get("/api/logs")
async def api_logs(
    pod: str = Query(...),
    namespace: str = Query(...),
    lines: int = Query(100),
    time_filter: str = Query(None)
):
    # ... 验证代码不变 ...
    
    logs, log_source, error = get_pod_logs(pod, namespace, lines, time_filter)
    
    # ... 其余代码不变 ...
```

- [ ] **Step 3: 测试时间过滤功能**

运行：`python -c "from app import get_pod_logs; print(get_pod_logs('test-pod', 'sn-dljy', 100, '2026-06-02 (09|10)'))"`

---

### Task 2: 后端 - 新增API（文件上传、Pod重启）

**Files:**
- Modify: `k8s-tool-web/app.py` (新增endpoints和函数)

- [ ] **Step 1: 添加 jar 包上传 API**

```python
@app.post("/api/deploy/upload")
async def api_deploy_upload(
    service: str = Form(...),
    file: UploadFile = File(...)
):
    if service not in SERVICES:
        return JSONResponse({'error': 'Invalid service'}, status_code=400)
    
    if not file.filename.endswith('.jar'):
        return JSONResponse({'error': 'Only .jar files allowed'}, status_code=400)
    
    task_id = f"deploy_{service}_{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}"
    
    # 保存上传文件
    upload_dir = f"/tmp/upload_{task_id}"
    os.makedirs(upload_dir, exist_ok=True)
    local_path = os.path.join(upload_dir, file.filename)
    
    with open(local_path, 'wb') as f:
        content = await file.read()
        f.write(content)
    
    # SCP 到 filebrowser 节点
    target_dir = f"/data/filebrowser/{service}"
    target_host = "filebrowser-node"  # 需要从配置获取
    
    try:
        stdout, stderr, code = run_command([
            'scp', '-r', '-P', '22',
            '-o', 'StrictHostKeyChecking=no',
            local_path,
            f'{target_host}:{target_dir}/'
        ], timeout=300)
        
        if code != 0:
            raise Exception(f'SCP failed: {stderr}')
        
        # 触发部署
        threading.Thread(target=execute_deploy_script, args=(service, task_id)).start()
        
        return {'success': True, 'task_id': task_id, 'message': '上传成功，部署已开始'}
    except Exception as e:
        return JSONResponse({'error': str(e)}, status_code=500)
    finally:
        # 清理临时文件
        import shutil
        if os.path.exists(upload_dir):
            shutil.rmtree(upload_dir)
```

- [ ] **Step 2: 添加前端包上传 API**

```python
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
```

- [ ] **Step 3: 添加 Pod 重启 API**

```python
@app.post("/api/pods/restart")
async def api_pods_restart(req: dict):
    namespace = req.get('namespace')
    pods = req.get('pods', [])
    
    if namespace not in NAMESPACES:
        return JSONResponse({'error': 'Invalid namespace'}, status_code=400)
    
    if not pods:
        return JSONResponse({'error': 'No pods specified'}, status_code=400)
    
    results = []
    for pod in pods:
        stdout, stderr, code = run_kubectl(['delete', 'pod', pod, '-n', namespace])
        if code == 0:
            results.append({'pod': pod, 'status': 'success'})
        else:
            results.append({'pod': pod, 'status': 'error', 'error': stderr})
    
    success_count = len([r for r in results if r['status'] == 'success'])
    return {'success': True, 'message': f'已重启 {success_count} 个 Pod', 'results': results}
```

- [ ] **Step 4: 添加 execute_frontend_upload 函数**

```python
def execute_frontend_upload(zip_path: str, task_id: str):
    frontend_deploy_results[task_id] = {'status': 'running', 'output': ''}
    
    import zipfile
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
                'error': '压缩包格式不对，请重新打包后上传（应为一个目录包含所有文件）'
            }
            return
        
        # SCP 到目标服务器
        stdout, stderr, code = run_command([
            'scp', '-r', '-P', '10022',
            '-o', 'StrictHostKeyChecking=no',
            content_dir + '/',
            f'{FRONTEND_TARGET_HOST}:{FRONTEND_TARGET_PATH}/'
        ], timeout=300)
        
        if code != 0:
            raise Exception(f'SCP failed: {stderr}')
        
        frontend_deploy_results[task_id] = {
            'status': 'success',
            'output': '前端部署成功',
            'completed_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
    except Exception as e:
        frontend_deploy_results[task_id] = {
            'status': 'error',
            'output': '',
            'error': str(e),
            'completed_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
    finally:
        import shutil
        if os.path.exists(temp_extract_dir):
            shutil.rmtree(temp_extract_dir)
```

- [ ] **Step 5: 测试新增 API**

测试 Pod 重启：`curl -X POST http://localhost:8081/api/pods/restart -H "Content-Type: application/json" -d '{"namespace":"sn-dljy","pods":["test-pod"]}'`

---

### Task 3: 前端 - 重写 index.html（3菜单结构）

**Files:**
- Modify: `k8s-tool-web/templates/index.html` (完全重写)

- [ ] **Step 1: HTML 结构 - 导航栏和3个菜单section**

```html
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>统一部署和日志服务</title>
    <style>
        /* 样式保持现有深色主题，添加菜单结构样式 */
        .nav-tabs { display: flex; gap: 10px; margin-bottom: 20px; }
        .nav-tab { padding: 12px 28px; border: 1px solid rgba(255,255,255,0.15);
                   border-radius: 12px; background: var(--bg-secondary);
                   color: var(--text-secondary); cursor: pointer; }
        .nav-tab.active { border-color: var(--accent-blue); color: var(--text-primary);
                          background: rgba(10,132,255,0.15); }
        
        .section { display: none; }
        .section.active { display: block; }
        
        /* 日志查看菜单 */
        .log-controls { display: flex; gap: 12px; flex-wrap: wrap; align-items: center; }
        .log-controls input, .log-controls select { padding: 10px; border: 1px solid rgba(255,255,255,0.1);
                                                    border-radius: 8px; background: var(--bg-tertiary);
                                                    color: var(--text-primary); }
        
        /* 服务部署菜单 */
        .deploy-tabs { display: flex; gap: 10px; margin-bottom: 20px; }
        .deploy-tab { padding: 8px 20px; border: 1px solid rgba(255,255,255,0.1);
                      border-radius: 8px; background: var(--bg-tertiary); cursor: pointer; }
        .deploy-tab.active { border-color: var(--accent-blue); background: rgba(10,132,255,0.15); }
        
        .upload-area { border: 2px dashed rgba(255,255,255,0.2); border-radius: 12px;
                       padding: 40px; text-align: center; cursor: pointer; margin: 20px 0; }
        .upload-area:hover { border-color: var(--accent-blue); }
        
        /* 微服务重启菜单 */
        .pod-list { display: flex; flex-direction: column; gap: 8px; max-height: 300px; overflow-y: auto; }
        .pod-item { display: flex; align-items: center; gap: 10px; padding: 10px;
                    background: var(--bg-tertiary); border-radius: 8px; }
    </style>
</head>
<body>
    <!-- 登录页面（保持现有） -->
    <div class="login-page" id="loginPage">...</div>
    
    <!-- 主页面 -->
    <div class="main-page hidden" id="mainPage">
        <div class="header">
            <h1>统一部署和日志服务</h1>
        </div>
        
        <!-- 导航栏 -->
        <div class="nav-tabs">
            <button class="nav-tab active" onclick="switchMenu('logs')">日志查看</button>
            <button class="nav-tab" onclick="switchMenu('deploy')">服务部署</button>
            <button class="nav-tab" onclick="switchMenu('restart')">微服务重启</button>
        </div>
        
        <!-- 日志查看菜单 -->
        <div class="section active" id="logsSection">
            <!-- 命名空间切换 -->
            <div class="namespace-tabs">...</div>
            
            <!-- 服务搜索 + Pod选择 -->
            <div class="log-controls">
                <select id="serviceSelect" onchange="onServiceChange()">
                    <option value="">选择服务...</option>
                </select>
                <select id="podSelect">
                    <option value="">选择Pod...</option>
                </select>
                <input type="number" id="logLines" value="100" placeholder="日志行数">
                <input type="text" id="timeFilter" placeholder="时间筛选 如: 2026-06-02 (09|10)">
                <button class="btn btn-primary" onclick="fetchLogs()">查看日志</button>
            </div>
            
            <!-- 搜索框 -->
            <div class="search-box" style="margin: 16px 0;">
                <input type="text" id="logSearch" placeholder="在日志中搜索..." oninput="filterLogs()">
            </div>
            
            <!-- 日志显示区 -->
            <div class="log-panel">...</div>
            
            <!-- 下载按钮 -->
            <button class="btn btn-secondary" onclick="downloadLogs()">下载日志</button>
        </div>
        
        <!-- 服务部署菜单 -->
        <div class="section" id="deploySection">
            <div class="deploy-tabs">
                <button class="deploy-tab active" onclick="switchDeployTab('jar')">Jar 部署</button>
                <button class="deploy-tab" onclick="switchDeployTab('frontend')">前端部署</button>
            </div>
            
            <!-- Jar 部署 -->
            <div id="jarDeployPanel">
                <select id="deployService">
                    <option value="">选择服务...</option>
                </select>
                <div class="upload-area" onclick="document.getElementById('jarFileInput').click()">
                    <p>点击选择 .jar 文件或拖拽到此处</p>
                    <input type="file" id="jarFileInput" accept=".jar" style="display:none" onchange="handleJarUpload(this)">
                </div>
                <div id="jarUploadProgress"></div>
                <div id="jarDeployResult"></div>
            </div>
            
            <!-- 前端部署 -->
            <div id="frontendDeployPanel" style="display:none;">
                <div class="upload-area" onclick="document.getElementById('frontendFileInput').click()">
                    <p>点击选择 .zip 文件或拖拽到此处</p>
                    <input type="file" id="frontendFileInput" accept=".zip" style="display:none" onchange="handleFrontendUpload(this)">
                </div>
                <div id="frontendUploadProgress"></div>
                <div id="frontendDeployResult"></div>
            </div>
        </div>
        
        <!-- 微服务重启菜单 -->
        <div class="section" id="restartSection">
            <div class="namespace-tabs">...</div>
            <select id="restartService" onchange="loadPodsForRestart()">
                <option value="">选择服务...</option>
            </select>
            <div class="pod-list" id="podListForRestart"></div>
            <button class="btn btn-warning" onclick="restartSelectedPods()">重启选中 Pod</button>
            <div id="restartResult"></div>
        </div>
    </div>
    
    <script>
        // 完整的 JavaScript 实现
    </script>
</body>
</html>
```

- [ ] **Step 2: 实现 JavaScript 函数 - switchMenu**

```javascript
function switchMenu(menu) {
    document.querySelectorAll('.nav-tab').forEach(t => t.classList.remove('active'));
    document.querySelector(`[onclick="switchMenu('${menu}')"]`).classList.add('active');
    
    document.querySelectorAll('.section').forEach(s => s.classList.remove('active'));
    document.getElementById(menu + 'Section').classList.add('active');
    
    // 加载数据
    if (menu === 'logs') loadServicesForLogs();
    if (menu === 'deploy') loadServicesForDeploy();
    if (menu === 'restart') loadServicesForRestart();
}
```

- [ ] **Step 3: 实现服务搜索模糊匹配**

```javascript
async function loadServicesForLogs() {
    const data = await api('/api/deployments?namespace=' + currentNs);
    const services = data.deployments || [];
    
    const select = document.getElementById('serviceSelect');
    select.innerHTML = '<option value="">选择服务...</option>' +
        services.map(s => `<option value="${s.name}">${s.name}</option>`).join('');
    
    // 添加模糊搜索支持
    select.addEventListener('input', function() {
        const search = this.value.toLowerCase();
        // 过滤选项
    });
}
```

- [ ] **Step 4: 实现日志查看（带时间过滤）**

```javascript
async function fetchLogs() {
    const pod = document.getElementById('podSelect').value;
    const lines = document.getElementById('logLines').value || 100;
    const timeFilter = document.getElementById('timeFilter').value;
    
    let url = `/api/logs?pod=${encodeURIComponent(pod)}&namespace=${currentNs}&lines=${lines}`;
    if (timeFilter) url += `&time_filter=${encodeURIComponent(timeFilter)}`;
    
    const data = await api(url);
    // 渲染日志...
}
```

- [ ] **Step 5: 实现 Jar 上传**

```javascript
async function handleJarUpload(input) {
    const file = input.files[0];
    if (!file) return;
    
    const service = document.getElementById('deployService').value;
    if (!service) { showToast('请先选择服务'); return; }
    
    const formData = new FormData();
    formData.append('service', service);
    formData.append('file', file);
    
    const progress = document.getElementById('jarUploadProgress');
    progress.innerHTML = '上传中... 0%';
    
    const xhr = new XMLHttpRequest();
    xhr.upload.addEventListener('progress', (e) => {
        if (e.lengthComputable) {
            const pct = Math.round((e.loaded / e.total) * 100);
            progress.innerHTML = `上传中... ${pct}%`;
        }
    });
    xhr.onload = () => {
        const data = JSON.parse(xhr.responseText);
        if (data.success) {
            progress.innerHTML = '上传完成，部署中...';
            pollDeployStatus(data.task_id, 'jarDeployResult');
        } else {
            progress.innerHTML = '上传失败: ' + data.error;
        }
    };
    xhr.open('POST', '/api/deploy/upload');
    xhr.send(formData);
}
```

- [ ] **Step 6: 实现前端包上传**

```javascript
async function handleFrontendUpload(input) {
    const file = input.files[0];
    if (!file) return;
    
    const formData = new FormData();
    formData.append('file', file);
    
    const progress = document.getElementById('frontendUploadProgress');
    progress.innerHTML = '上传中... 0%';
    
    const xhr = new XMLHttpRequest();
    xhr.upload.addEventListener('progress', (e) => {
        if (e.lengthComputable) {
            const pct = Math.round((e.loaded / e.total) * 100);
            progress.innerHTML = `上传中... ${pct}%`;
        }
    });
    xhr.onload = () => {
        const data = JSON.parse(xhr.responseText);
        if (data.success) {
            progress.innerHTML = '上传完成，处理中...';
            pollFrontendStatus(data.task_id);
        } else {
            progress.innerHTML = '上传失败: ' + data.error;
        }
    };
    xhr.open('POST', '/api/frontend/upload');
    xhr.send(formData);
}
```

- [ ] **Step 7: 实现 Pod 重启**

```javascript
async function loadPodsForRestart() {
    const service = document.getElementById('restartService').value;
    if (!service) return;
    
    const data = await api(`/api/pods?namespace=${currentNs}&deployment=${encodeURIComponent(service)}`);
    const pods = data.pods || [];
    
    const container = document.getElementById('podListForRestart');
    container.innerHTML = pods.map(p => `
        <div class="pod-item">
            <input type="checkbox" id="pod-${p.name}" value="${p.name}">
            <label for="pod-${p.name}">${p.name}</label>
        </div>
    `).join('');
}

async function restartSelectedPods() {
    const checkboxes = document.querySelectorAll('#podListForRestart input:checked');
    const pods = Array.from(checkboxes).map(cb => cb.value);
    
    if (!pods.length) { showToast('请选择要重启的Pod'); return; }
    
    const data = await fetch('/api/pods/restart', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({namespace: currentNs, pods})
    }).then(r => r.json());
    
    showToast(data.message);
    document.getElementById('restartResult').innerHTML = JSON.stringify(data.results, null, 2);
}
```

- [ ] **Step 8: 测试前端功能**

手动测试各菜单切换、上传、部署、重启流程

---

### Task 4: 配置和清理

**Files:**
- Modify: `k8s-tool-web/app.py` (添加 filebrowser 节点配置)
- Create: `docs/superpowers/plans/2026-06-02-unified-deploy-log-plan.md` (本计划)

- [ ] **Step 1: 添加 filebrowser 节点配置**

在 `app.py` 中添加配置：

```python
# filebrowser 节点配置
FILEBROWSER_HOST = "25.75.2.39"  # 或从 config.json 读取
FILEBROWSER_PORT = 22
FILEBROWSER_USER = "root"
```

- [ ] **Step 2: 更新 requirements.txt**

确保包含所需依赖：
```
fastapi
uvicorn
pydantic
python-multipart
```

- [ ] **Step 3: 测试完整流程**

1. 启动服务：`python k8s-tool-web/app.py`
2. 登录页面
3. 测试日志查看（普通 + 时间过滤）
4. 测试 Jar 上传部署
5. 测试前端包上传
6. 测试 Pod 重启

---

## 自检清单

- [ ] 所有 API endpoints 已实现
- [ ] 日志时间过滤使用 grep -E 实现
- [ ] 服务搜索支持模糊匹配
- [ ] Jar/前端文件上传有进度显示
- [ ] Pod 重启支持多选
- [ ] 3个菜单导航正常切换
- [ ] 无 placeholder/TODO 代码
- [ ] 代码符合现有项目风格

---

## 执行选项

**1. Subagent-Driven (recommended)** - 每个 Task 由独立 subagent 执行，任务间有检查点

**2. Inline Execution** - 在当前 session 顺序执行所有任务

请选择执行方式？