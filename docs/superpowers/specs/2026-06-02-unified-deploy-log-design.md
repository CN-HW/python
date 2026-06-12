# 统一部署和日志查看服务 - 设计文档

**日期:** 2026/06/02
**状态:** 已批准

---

## 1. 概述

将现有的日志查看、服务部署、前端部署三个功能整合到**单一页面**，优化用户体验。主要改动：

- Jar 包上传 + 部署到 filebrowser 目录
- 前端包上传优化（格式校验）
- 日志查看增强（实时搜索、可自定义行数、时间范围）
- Pod 重启功能

---

## 2. 页面结构

### 导航栏（3 个菜单）
- `[日志查看]` - 查看 K8s Pod 日志
- `[服务部署]` - Jar 包和前端包上传部署
- `[微服务重启]` - 重启指定的 Pod

### 日志查看菜单
- 命名空间切换：`[TEST]` `[NONE]`
- 服务搜索下拉框（实时模糊匹配）
- Pod 下拉选择
- 日志行数输入框（用户自定义，默认 100）
- **按时间筛选**：
  - 输入格式如 `2026-06-02 09-10` 或 `2026-06-02 (09|10)`
  - 后端使用 `grep -E` 命令过滤日志
- 日志内容搜索框（实时过滤）
- 日志显示区域
- 下载日志按钮

### 服务部署菜单
- 顶部 Tab：`[Jar 部署]` `[前端部署]`
- Jar 部署：选择服务 → 选择本地 .jar 文件 → 上传到 filebrowser → 执行 auto-deploy.sh
- 前端部署：选择本地 .zip 文件 → 上传到 filebrowser → 解压校验 → SCP 到目标服务器
- 显示上传进度和部署结果

### 微服务重启菜单
- 命名空间切换
- 服务下拉选择（显示该服务的所有 Pod）
- Pod 列表（可多选）
- `[重启选中 Pod]` 按钮
- 操作结果展示

---

## 3. 功能详情

### 3.1 Jar 包部署

**流程：**
1. 用户选择服务（如 `sn-yx-in`）
2. 点击"上传 Jar 部署" → 选择本地 `.jar` 文件
3. 文件通过 SCP 传到 `/data/filebrowser/sn-yx-in/` 目录
4. 执行 `/Ali/sn-yx-in/auto-deploy.sh`
5. 显示部署结果

**API 变更：**
- `POST /api/deploy/upload` - 上传 jar 文件
  - 请求：multipart form，字段 `service`, `file`
  - 响应：`{success: true, task_id: "xxx", message: "上传成功"}`

- `GET /api/deploy/status/{task_id}` - 查询部署状态

**前端：**
- 文件选择器 + 上传进度条
- 部署输出实时显示

---

### 3.2 前端部署

**流程：**
1. 用户点击"上传前端包" → 选择本地 `.zip` 文件
2. 文件上传到 `/data/filebrowser/frontend-temp/`
3. 解压并检查内容结构：
   - ✅ 只有**一个目录** → 把目录内容覆盖到 `/usr/local/nginx/html`
   - ❌ 否则 → 删除临时文件，报错"压缩包格式不对，请重新打包后上传"
4. SCP 传输解压内容到 `25.75.2.39:/usr/local/nginx/html`
5. 清理临时文件

**API 变更：**
- `POST /api/frontend/upload` - 上传前端包
  - 请求：multipart form，字段 `file`
  - 响应：`{success: true, task_id: "xxx", message: "上传成功"}`

**前端：**
- 文件选择器 + 上传进度条
- 显示处理结果（成功/格式错误）

---

### 3.3 日志查看优化

**改动：**
1. **搜索框优化**
   - 改为下拉选择框，显示所有服务
   - 实时输入过滤，模糊匹配
   - 选中服务后自动加载 Pod 列表

2. **日志行数**
   - 用户可输入任意数字（默认 100）
   - 不再是固定下拉选项

3. **按时间筛选**
   - 输入框支持格式如 `2026-06-02 09-10` 或 `2026-06-02 (09|10)`
   - 后端执行 `grep -E "^2026-06-02 (09|10)"` 过滤日志
   - 支持多时间段，如 `2026-06-02 (09|10|14)`

4. **日志内容搜索**
   - 实时在已加载的日志中过滤
   - 高亮匹配文本

---

### 3.4 Pod 重启

**流程：**
1. 用户选择服务（通过下拉框）
2. 系统显示该服务的 Pod 列表
3. 用户选择一个或多个 Pod
4. 点击"重启服务"
5. 执行 `kubectl delete pod {pod_name} -n {namespace}`
6. 显示操作结果

**API 变更：**
- `POST /api/pods/restart` - 重启 Pod
  - 请求：`{namespace: string, pods: string[]}`
  - 响应：`{success: true, message: "已重启 N 个 Pod"}`

**前端：**
- Pod 列表改为可多选
- 重启按钮点击后显示确认对话框
- 显示重启进度和结果

---

## 4. 技术实现

### 4.1 后端改动

**新增 API：**
- `POST /api/deploy/upload` - Jar 文件上传
- `POST /api/frontend/upload` - 前端包上传
- `POST /api/pods/restart` - Pod 重启

**改动 API：**
- `GET /api/logs` - 增加行数参数（用户输入，非下拉）和时间筛选参数
  - 参数：`pod`, `namespace`, `lines`（默认100）, `time_filter`（如 `2026-06-02 (09|10)`）
  - 实现：先 `kubectl logs` 获取原始日志，再用 `grep -E` 按时间过滤

**新增函数：**
- `upload_jar_file(service, file_stream)` - 上传 jar 到 filebrowser
- `process_frontend_package(zip_path)` - 解压并检查前端包格式
- `restart_pods(namespace, pods)` - 执行 kubectl delete pod
- `filter_logs_by_time(logs, time_filter)` - 使用 grep -E 过滤日志

### 4.2 前端改动

**新增 UI：**
- 文件上传组件（带进度条）
- Pod 多选列表
- 时间选择器
- 自定义日志行数输入框

**改动 UI：**
- 服务搜索改为下拉框 + 实时过滤
- 日志区域增加搜索和时间筛选功能
- 时间筛选输入框（支持 grep 正则格式）

### 4.3 文件结构

```
k8s-tool-web/
├── app.py                    # 后端主程序
├── templates/
│   └── index.html           # 前端页面（整合后的单页面）
├── uploads/                  # 上传文件临时目录
└── docs/
    └── specs/               # 设计文档目录
```

---

## 5. auto-deploy.sh 优化

由于 jar 包已经通过上传放到 `/data/filebrowser/sn-yx-in/`，需要调整脚本：

**当前逻辑（需要调整）：**
```bash
# 把 jar 从 filebrowser 移动到 target 目录
mv ${JAR_TARGET_DIR}/sn-yx-in*.jar ${JAR_SOURCE_DIR}
```

**优化后逻辑：**
- jar 包已经在正确位置，脚本不需要再移动
- 或者脚本保持不变，因为上传到 filebrowser 目录后，脚本会处理

注：具体是否需要修改，取决于部署流程是否要求 jar 包必须在特定位置。

---

## 6. 错误处理

| 场景 | 处理方式 |
|------|---------|
| 上传失败 | 显示错误信息，提示重试 |
| 文件格式错误（前端包） | 提示"压缩包格式不对，请重新打包后上传" |
| 部署脚本执行失败 | 显示脚本输出错误信息 |
| kubectl 执行失败 | 显示错误信息，提示检查配置 |
| 网络超时 | 提示超时，重试选项 |

---

## 7. 安全考虑

- 上传文件类型限制：`.jar`, `.zip`
- 文件大小限制：单文件不超过 500MB
- 上传路径隔离：每个服务有独立目录
- 操作日志记录

---

## 8. 部署后验证

- [ ] Jar 包上传成功，文件在 `/data/filebrowser/{服务名}/`
- [ ] 前端包上传成功，解压后单目录结构正确覆盖
- [ ] 日志查看：行数、时间范围、搜索过滤正常工作
- [ ] Pod 重启：删除后新 Pod 成功创建
- [ ] 部署脚本执行成功，新版本服务正常运行