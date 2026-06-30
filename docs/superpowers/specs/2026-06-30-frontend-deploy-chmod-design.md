# 前端部署脚本优化设计 Spec

**日期**: 2026-06-30
**作者**: Claude
**状态**: 待用户审阅

---

## 一、目标

优化 `k8s-tool-web/app.py` 中两个前端部署函数（`execute_frontend_deploy`、`execute_frontend_upload`）的执行流程，在不改变 Web API 行为的前提下，让前端部署到 Nginx 时：

1. 部署到**按 `package_name` 命名的子目录**（之前是直接铺到 nginx html 根目录）
2. 部署前**先删除**目标子目录（避免旧文件残留）
3. 部署后**执行 `chmod -R 755`**（避免文件继承 root 默认权限导致 nginx 无法读取）

本次不修改 nginx server 端的访问配置——访问路径适配由运维后续手动调整。

---

## 二、背景与现状

### 2.1 当前代码位置

| 函数 | 行号 | 入口 API |
|------|------|---------|
| `execute_frontend_deploy` | app.py:311-408 | `POST /api/frontend/deploy` |
| `execute_frontend_upload` | app.py:410-485 | `POST /api/frontend/upload` |

### 2.2 当前部署流程

两个函数的执行步骤都是：

1. 把 zip 解压到本地临时目录 `/tmp/frontend_*`
2. 选 `FRONTEND_SERVERS["default"]` 配置（host/port/user/nginx_path）
3. `scp -r <content_dir>/ root@25.75.2.39:/usr/local/nginx/html/`
4. 删除本地临时目录

### 2.3 现有问题

- 多个前端会**互相覆盖**到同一个 `/usr/local/nginx/html/` 根目录
- 没有清理旧文件步骤，**旧版本文件会残留**
- scp 过来的文件保持 root 644 权限，**nginx worker（nobody 用户）可能读不到**某些路径

---

## 三、目标行为

### 3.1 子目录命名

每个前端部署到 `nginx_path` 下的同名子目录。例如：

| package_name | 目标子目录 |
|--------------|-----------|
| `my-frontend-v1.0.0` | `/usr/local/nginx/html/my-frontend-v1.0.0/` |
| `admin-portal-v2.1.0` | `/usr/local/nginx/html/admin-portal-v2.1.0/` |

子目录名直接使用 `package_name`（zip 文件去掉 `.zip` 后的部分）。

### 3.2 部署流程（修订后）

```
[1/7] Creating temp directory... OK
[2/7] Unzipping package... OK
[3/7] Extracted N files
[4/7] Removing old target dir <nginx_path>/<package_name>... OK       ← 新增
[5/7] Transferring files via SCP... OK
[6/7] Setting permissions (chmod -R 755)... OK                         ← 新增
[7/7] Deployment completed!
```

步骤顺序固定：**先删 → 再 scp → 最后 chmod**。

### 3.3 错误处理

| 步骤失败 | 行为 | 错误信息 |
|---------|------|---------|
| ssh 删除失败 | 抛异常，部署中止，不执行 scp | `Remove old target dir failed: <stderr>` |
| scp 失败 | 抛异常，不执行 chmod | `SCP transfer failed: <stderr>` |
| chmod 失败 | 抛异常，但文件已上传 | `Files uploaded but chmod failed: <stderr>. 手动执行: ssh ... chmod -R 755 <target>` |

任何一步失败都设置 `frontend_deploy_results[task_id]['status'] = 'error'`，并把 `error` 字段填上具体信息。

---

## 四、详细设计

### 4.1 新增工具函数 `run_ssh_command`

放置位置：`execute_frontend_deploy` 之前（app.py:311 之前）。

```python
def run_ssh_command(remote_cmd: str, timeout: int = 60) -> tuple:
    """
    在默认前端服务器上执行一条远程命令。

    Args:
        remote_cmd: 要在远端 shell 执行的命令字符串
        timeout: 超时秒数

    Returns:
        (stdout, stderr, returncode) — 与 run_command 保持一致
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
```

**注意**：
- 复用现有 `run_command`（app.py:142）以保持返回类型一致
- 超时 60 秒足够 `rm -rf` 和 `chmod -R 755`（子目录一般几千文件以内）
- 沿用现有 SSH 凭证机制（依赖已配好的 ssh key / sshpass，不在本设计内处理）

### 4.2 修改 `execute_frontend_deploy`（app.py:311-408）

**改动点**：
1. 新增变量 `target_subdir = package_name`，`target_full_path = f'{target_path}/{target_subdir}'`
2. 在 `[3/5] Extracted N files` 之后、`scp` 之前插入"删除"步骤
3. 把 scp 目标从 `f'{target_user}@{target_host}:{target_path}/'` 改为 `f'{target_user}@{target_host}:{target_full_path}/'`
4. 在 scp 成功之后插入"chmod"步骤
5. 步骤编号从 `[1/5]` ~ `[5/5]` 调整为 `[1/7]` ~ `[7/7]`
6. 末尾成功消息从 `'/usr/local/nginx/html'` 改为 `target_full_path`

**关键代码片段**（展示修改后的核心流程，错误处理同原代码）：

```python
# 4. 删除旧目录
stdout, stderr, code = run_ssh_command(
    f'rm -rf {shlex.quote(target_full_path)}',
    timeout=60
)
if code != 0:
    raise Exception(f'Remove old target dir failed: {stderr}')
output_lines.append(f'[4/7] Removing old target dir {target_full_path}... OK')

# 5. scp
stdout, stderr, code = run_command([
    'scp', '-r', '-P', str(target_port), '-o', 'StrictHostKeyChecking=no',
    '-o', 'ConnectTimeout=60',
    content_dir + '/',
    f'{target_user}@{target_host}:{target_full_path}/'
], timeout=300)
if code != 0:
    raise Exception(f'SCP transfer failed: {stderr}')
output_lines.append('[5/7] Transferring files via SCP... OK')

# 6. chmod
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

### 4.3 修改 `execute_frontend_upload`（app.py:410-485）

**改动点**：
1. 增加 `package_name` 提取：从前端 zip 文件名去掉 `.zip` 后缀得到
2. 复用 `target_full_path = f'{target_path}/{package_name}'`
3. 在 scp 之前插入删除步骤
4. 把 scp 目标改为 `target_full_path`
5. 在 scp 之后插入 chmod 步骤
6. `frontend_deploy_results` 的 `output` 字段填上多步日志

**关键代码片段**：

```python
# 从 file.filename 提取 package_name（去掉 .zip）
package_name = file.filename[:-4] if file.filename.endswith('.zip') else file.filename
target_subdir = package_name
target_full_path = f'{target_path}/{target_subdir}'

# ... 现有解压 + 结构校验逻辑保持不变 ...

# 删除旧目录
stdout, stderr, code = run_ssh_command(
    f'rm -rf {shlex.quote(target_full_path)}',
    timeout=60
)
if code != 0:
    raise Exception(f'Remove old target dir failed: {stderr}')

# scp
stdout, stderr, code = run_command([
    'scp', '-r', '-P', str(target_port),
    '-o', 'StrictHostKeyChecking=no',
    content_dir + '/',
    f'{target_user}@{target_host}:{target_full_path}/'
], timeout=300)
if code != 0:
    raise Exception(f'SCP failed: {stderr}')

# chmod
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

# 成功结果
duration = time.time() - start_time
frontend_deploy_results[task_id] = {
    'status': 'success',
    'output': f'前端部署成功到 {target_full_path}',
    'completed_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
    'start_time': start_time,
    'duration': duration,
    'target_path': target_full_path
}
```

### 4.4 需要 import 的模块

文件顶部增加 `import shlex`（用于安全 quote 路径，防止路径含特殊字符导致命令注入）。

---

## 五、文件改动清单

| 文件 | 改动类型 | 概要 |
|------|---------|------|
| `k8s-tool-web/app.py` | 新增 import | `import shlex` |
| `k8s-tool-web/app.py` | 新增函数 | `run_ssh_command` (~17 行) |
| `k8s-tool-web/app.py` | 修改函数 | `execute_frontend_deploy`：插入删除/chmod 步骤，改 scp 目标，步骤编号 1/5→1/7 |
| `k8s-tool-web/app.py` | 修改函数 | `execute_frontend_upload`：插入删除/chmod 步骤，改 scp 目标 |

无需修改：
- `auto-deploy.sh`（后端 jar 部署，不涉及 nginx）
- `infrastructure.json` / `config.json`（nginx_path 配置不变）
- `templates/index.html`（前端 UI 不变）

---

## 六、风险与回退

### 6.1 风险

| 风险 | 影响 | 缓解 |
|------|------|------|
| ssh 凭证缺失 | ssh 命令失败，部署 100% 中断 | 文档提示运维确认 ssh key 已配 |
| 远端磁盘满 | chmod / scp 失败 | 现有错误处理已捕获，会返回 error |
| 中途被 kill | 可能留下空目录 | 下次部署时 rm -rf 会清理，属于可恢复 |
| 路径含特殊字符 | 命令注入 | 用 `shlex.quote()` 包路径 |
| nginx 找不到新文件 | 访问仍然打旧版本 | 不在本设计内；运维需调整 nginx 配 location / 指向子目录 |

### 6.2 回退方式

git revert 即可——本次改动都在 `app.py` 一个文件内，无 schema 变更，无新依赖。

---

## 七、测试策略

### 7.1 手动测试（推荐部署到测试机后做）

1. **新部署**：上传一个 zip → 检查远端 `/usr/local/nginx/html/<package_name>/` 存在、文件齐全、`stat` 显示 755 权限
2. **覆盖部署**：同一 package 上传新版 → 检查旧文件已被 rm -rf 清掉
3. **删除失败**：手动 chmod 000 远端子目录模拟不可删 → 检查 API 返回 error，不继续 scp
4. **chmod 失败**：手动把远端子目录设成 immutable（`chattr +i`）→ 检查 API 返回 error 包含手动恢复命令
5. **多前端隔离**：先部署 A，再部署 B → 检查 A 的子目录没被破坏

### 7.2 自动化测试

本次不引入单元测试框架改动。后续如果补 unit test，测试目标：
- `run_ssh_command` 用 mock subprocess 验证参数正确
- `execute_frontend_deploy` 失败路径不执行后续步骤（用 mock run_ssh_command / run_command 触发异常）

---

## 八、未决问题 / 后续事项

1. **nginx 配置同步**：本次不做，但部署后必须由运维把 `location /` 改成 `location /<package_name>/ { alias ...; }`，否则用户访问根路径会拿到 nginx 默认页或 404
2. **多版本共存**：当前每个 package_name 是一个目录，重复部署同名包会先删后传，不会保留历史版本。如果要保留历史版本（如 `my-frontend-v1.0.0/` 和 `my-frontend-v2.0.0/` 共存），需要让调用方在上传时传完整路径前缀
3. **回滚**：如果新版本有问题，目前只能从备份恢复（前端项目当前无备份机制）。建议后续接入 `/data/filebrowser/Front-end/` 下的历史 zip 做回滚
