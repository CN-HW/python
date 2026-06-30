# 前端部署变更 — 运维注意

**日期**: 2026-06-30
**相关 commit**: 本分支 (`feat/frontend-deploy-chmod`) 上的 6 个 commit（具体 SHA 参见 `git log`）
**影响范围**: `k8s-tool-web/app.py` 中两个前端部署函数的行为

## 行为变化

前端部署现在会部署到 nginx html 下的**同名子目录**，而非直接铺到根目录。

例: `my-frontend-v1.0.0.zip` → `/usr/local/nginx/html/my-frontend-v1.0.0/`

## 部署流程变化

每次部署的执行步骤（从 `[1/7]` 到 `[7/7]`）：

1. 创建本地临时目录
2. 解压 zip 到临时目录
3. 解析解压后的文件
4. **SSH 远端执行 `rm -rf` 删除旧的目标子目录** ← 新增
5. SCP 把解压内容传到目标子目录
6. **SSH 远端执行 `chmod -R 755` 设置权限** ← 新增
7. 完成

## nginx 配置调整（必做）

由于部署路径变了，**nginx 的 `location` 配置需要同步调整**才能让用户访问到新位置。

**示例**：原配置如果是
```nginx
location / {
    root /usr/local/nginx/html;
}
```

需要改成
```nginx
location /my-frontend-v1.0.0/ {
    alias /usr/local/nginx/html/my-frontend-v1.0.0/;
    try_files $uri $uri/ =404;
}
```

或者用 `root` 路径直接指向子目录（适合该包是唯一主前端的情况）：
```nginx
location / {
    root /usr/local/nginx/html/my-frontend-v1.0.0;
}
```

> `alias` 末尾的 `/` 必须保留，且与 `location` 末尾的 `/` 一致 — 否则会 404 但 `nginx -t` 仍然通过。

调整后记得 `nginx -t && nginx -s reload`。

## 部署窗口的短暂 404

每次部署的目标子目录会先被 `rm -rf` 删掉，再 SCP 新的内容，最后 chmod 权限。在这个中间窗口（约几秒），浏览器访问该子目录对应的 URL 会得到 404。这是正常现象，不是 bug。

## 回退 / 历史版本

当前实现里每次部署都用 `package_name` 作为子目录名，所以**同名包**会被新版本覆盖。如果需要保留历史版本（如 `my-frontend-v1.0.0/` 和 `my-frontend-v2.0.0/` 共存），需要：
- 上传时把 zip 命名为带版本号的文件名（已经满足）
- 但目标子目录会随 `package_name` 变化而变化，所以 `my-frontend-v1.0.0.zip` 和 `my-frontend-v1.0.1.zip` 会部署到不同子目录，互不覆盖
- nginx 端需要为每个版本配一个 `location` 块

> 注意: nginx 按最长前缀匹配 `location`，如果已有 `location / { root ...; }` 这种宽匹配会优先于子路径 location，需要先调整或删掉旧 location。

## 错误处理说明

- `rm -rf` 失败：部署中止，不会上传
- `scp` 失败：部署中止，chmod 不执行
- `chmod` 失败：API 返回错误，错误信息里会包含手动恢复命令（"手动执行: ssh -p ... chmod -R 755 ..."），文件已上传但权限可能不全

## 监控建议

- 部署失败时 Web UI 会显示 `error` 状态 + 具体 stderr
- Web UI 可展示每次部署的实际目标路径（`target_path` 字段），便于核对线上版本是否一致
- 部署目录的大小 / 文件数可以加监控，超过阈值时告警

## 相关文档

- 规格: `docs/superpowers/specs/2026-06-30-frontend-deploy-chmod-design.md`
- 实施计划: `docs/superpowers/plans/2026-06-30-frontend-deploy-chmod.md`