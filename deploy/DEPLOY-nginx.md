# 系统 nginx 部署(需 root,可交给有 root 权限的 agent 逐条执行)

ROOT=/share/rw/repo/server/static   # 站点目录;若迁移请替换

1. 权限(一次配置,新发布页面自动可读):
   chmod -R o+rX "$ROOT"
   setfacl -d -m o::rX "$ROOT"

2. 安装 conf(__WEBROOT__ 替换为实际路径):
   sed "s|__WEBROOT__|$ROOT|g" "$ROOT/deploy/nginx.conf" > /etc/nginx/conf.d/static-site.conf
   (标准 nginx 安装的主配置已含 include /etc/nginx/conf.d/*.conf;)

3. 语法检查并启动(本机 nginx 已装未运行):
   nginx -t && systemctl enable --now nginx

4. 验证:
   curl -sI http://127.0.0.1:3001/registry.db | grep -i cache-control    # 期望 public, max-age=86400
   curl -s http://127.0.0.1:3001/ | grep -o registry.db                   # 期望命中(首页 HTML)
   curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3001/.git/config   # 期望 403

> 若验证遇 403 且 ACL/权限已确认正确:先 `getenforce`;若为 Enforcing,`setsebool -P httpd_read_user_content 1` 并用 `ls -Z`、`ausearch -m avc` 进一步定位。(本机当前为 Disabled,此条为状态翻转兜底。)
