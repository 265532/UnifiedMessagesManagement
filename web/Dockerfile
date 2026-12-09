# 前端镜像：第一阶段用 Node 构建静态产物，第二阶段只保留产物与 nginx。
# 运行镜像里没有 node_modules、源码和构建工具。
FROM node:22-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build

FROM nginx:alpine

# 前端自身的静态站配置（SPA 回退、缓存头）；对外的 /api、/ws 由边缘 nginx 转发
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
