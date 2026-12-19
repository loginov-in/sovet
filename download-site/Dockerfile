FROM nginxinc/nginx-unprivileged:stable-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY dist/ /usr/share/nginx/html/
RUN ! grep -Eq '"channel"[[:space:]]*:[[:space:]]*"preview"' /usr/share/nginx/html/release.json
EXPOSE 8080
