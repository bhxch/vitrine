# podman 部署(无需 root)

ROOT=/share/rw/repo/server/static

1. 生成容器内 conf(__WEBROOT__ 替换为容器内固定路径):
   mkdir -p "$HOME/.config/static-site-podman"
   sed -e "s|__WEBROOT__|/usr/share/nginx/html|g" -e "s/listen 3001/listen 80/" "$ROOT/deploy/nginx.conf" \
     > "$HOME/.config/static-site-podman/default.conf"

2. 启动(rootless 绑 3001 无需特权):
   podman run -d --name static-site --replace \
     --security-opt label=disable \
     -p 3001:80 \
     -v "$ROOT:/usr/share/nginx/html:ro" \
     -v "$HOME/.config/static-site-podman/default.conf:/etc/nginx/conf.d/default.conf:ro" \
     docker.io/library/nginx:alpine

3. 验证(与系统 nginx 版相同的三条 curl,http://127.0.0.1:3001/...)。

4. 开机自启(可选,quadlet 用户级 systemd):写入 ~/.config/containers/systemd/static-site.container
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
