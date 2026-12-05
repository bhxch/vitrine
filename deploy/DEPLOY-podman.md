# podman 部署(无需 root)

ROOT=/share/rw/repo/server/static

1. 权限(webroot 对 other 需可读+可遍历,否则容器 nginx 403;default ACL 让之后新发布的页面自动继承):
   chmod -R o+rX "$ROOT"
   setfacl -d -m o::rX "$ROOT"

2. 生成容器内 conf(__WEBROOT__ 替换为容器内固定路径):
   mkdir -p "$HOME/.config/static-site-podman"
   sed -e "s|__WEBROOT__|/usr/share/nginx/html|g" -e "s/listen 3001/listen 80/" "$ROOT/deploy/nginx.conf" \
     > "$HOME/.config/static-site-podman/default.conf"

3. 启动(rootless 绑 3001 无需特权):
   podman run -d --name static-site --replace \
     --security-opt label=disable \
     -p 3001:80 \
     -v "$ROOT:/usr/share/nginx/html:ro" \
     -v "$HOME/.config/static-site-podman/default.conf:/etc/nginx/conf.d/default.conf:ro" \
     docker.io/library/nginx:alpine

4. 验证(与系统 nginx 版相同的三条 curl):
   curl -sI http://127.0.0.1:3001/registry.db | grep -i cache-control    # 期望 public, max-age=86400
   curl -s http://127.0.0.1:3001/ | grep -o registry.db                   # 期望命中(首页 HTML)
   curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3001/.git/config   # 期望 403

5. 开机自启(可选,quadlet 用户级 systemd):写入 ~/.config/containers/systemd/static-site.container
   [Container]
   Image=docker.io/library/nginx:alpine
   PublishPort=3001:80
   PodmanArgs=--security-opt label=disable
   Volume=/share/rw/repo/server/static:/usr/share/nginx/html:ro
   Volume=%h/.config/static-site-podman/default.conf:/etc/nginx/conf.d/default.conf:ro

   [Service]
   Restart=on-failure

   [Install]
   WantedBy=default.target

   systemctl --user daemon-reload && systemctl --user start static-site
   开机即起(免登录)需:loginctl enable-linger $USER

注意:系统 nginx 与本容器二选一占用 3001;用 quadlet 后不要再 podman run 手动起同名容器。
