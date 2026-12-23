# 微信公众号文章下载与 RSS 订阅

支持 Windows、macOS、Web 和 Docker 部署。macOS 用户请按处理器选择 Apple Silicon（ARM64）或 Intel（x86_64）版本。

## 🌟 核心功能特性

### 📱 微信公众号

> [!TIP]
> **降低风控建议**：强烈建议在「账号池」中扫码添加 2~3 个账号（小号/备用号）。系统会自动多账号轮换、负载均衡并智能退避，大幅提升大批量抓取稳定性并规避频控限制。

- **批量与一键增量采集**：支持按时间范围/数量全量抓取，支持单号或全部关注公众号一键采集最新 50 篇，自动跳过本地已下载文章；内置关注列表与文章元数据内存缓存，减少重复请求触发风控。
- **多格式导出与精准展示**：支持离线 HTML、语义 Markdown 与矢量 PDF 导出；推文发布时间精确到分钟，精准识别原创标记；内置广告与引导关注内容清洗。
- **标准 RSS 2.0 订阅与分时段智能调度**：为各公众号提供独立与全聚合专属 Feed，完整抓取同日多篇推文推送不遗漏；支持后台定时增量抓取、5 分钟至多小时多档间隔、单号/全局分时间段抓取规则（如白天高频、夜间低频，支持跨午夜 `22:00-08:00` 动态切换）、全文/摘要输出及访问令牌鉴权。
- **会话保活与单飞续期**：内置客户端终端在线态激活保活与 40 分钟后台主动续期机制，支持动态 Guest Token 签名校验、并发 401 单飞去重刷新及凭证失效优雅提示。
- **多级风控自愈、列表缓存保护与流畅交互**：实现全局请求节流、`-2014` 频控触发时自动轮换备用可用账号、本地冷却与防水墙解耦、`-2041` 会话自愈与网页滑块验证，禁止 `mp/cover` 1 篇降级污染列表缓存并支持手动刷新穿透内存缓存；默认内置零配置 SQLite，支持无缝切换 MySQL 且具备平滑容灾回退；弹窗开关与折叠面板采用柔和 CSS 过渡动效；支持下载失败逐篇原因展示与 Docker 容器跨平台路径自动回落。

## 文章采集与去重

手动下载和 RSS 定时采集共用下载历史。已下载且本地文件仍在的文章默认跳过，同名但链接不同的文章会分别保存。

在「公众号管理 → RSS」开启自动订阅后，聚合源和单号源会收录该号已有的缓存链接。关闭订阅后，聚合源移除该号，单号源返回空列表。本地文件和缓存保留，重新订阅后恢复显示。

「系统设置 → RSS Feed 订阅服务与公网安全 → 收录已缓存但未下载的文章」默认开启。订阅后的新增文章由后台自动缓存正文、封面、正文图片、背景图及视频封面。RSS 和 JSON Feed 默认输出最近 50 条，已有缓存的文章直接显示全文，末尾仅附微信原文链接。可按公众号选择本地阅读页作为主链接，或调整缓存范围及摘要模式。

音视频只代理转发。手动和自动下载优先复用已有正文与图片。可在「系统设置 → 文章内容缓存」查看占用、清理图片或清理全部图文，不影响正式下载文件。详见 [RSS 部署说明](deploy/rss/README.md)。

并发去重只在同一进程内生效。请只启动一个入口写入同一数据目录。

## 🐳 Docker 部署（服务端 / NAS / VPS）

### 1. Docker Compose 构建与启动
```bash
# 1. 克隆代码进入部署目录并一键启动
git clone https://github.com/x554960766/wechat-mp-tools.git
cd wechat-mp-tools/deploy/docker
cp -n .env.example .env && mkdir -p data
docker compose up -d --build
```
启动完成后，在浏览器中访问：`http://<服务器IP>:5200` 即可开始使用。

---

### 2. 🗄️ 数据库配置（SQLite 与 MySQL）

本系统在 Docker 容器化环境下完美支持 **SQLite** 与 **MySQL** 双引擎：

- **方式 1：默认本地 SQLite（推荐，零配置）**
  无需任何额外设置，容器默认使用内置 SQLite 存储，数据库文件直接落在宿主机持久化卷 `./data/wechat_tools.db`，容器重启或重建数据丝毫不丢。

- **方式 2：连接外部/局域网 MySQL（NAS、RDS、自建数据库）**
  在 `deploy/docker/.env` 或运行参数中传入以下环境变量即可自动切换：
  ```ini
  DB_TYPE=mysql
  DB_HOST=192.168.1.100    # MySQL 宿主机或服务 IP
  DB_PORT=3306
  DB_USER=root
  DB_PASSWORD=your_password
  DB_NAME=wechat_tools
  ```

- **方式 3：Docker Compose 一键附带启动 MySQL 8 服务**
  `docker-compose.yaml` 内置了独立的 MySQL 8 服务，执行以下命令即可一键同时拉起应用容器与 MySQL 容器：
  ```bash
  # 启用 with-mysql profile 一键启动应用与 MySQL
  docker compose --profile with-mysql up -d
  ```
  在 `.env` 中指定 `DB_TYPE=mysql`、`DB_HOST=db` 即可直接容器间内网互联。

*安全保障：系统内置多级平滑容灾机制。若 MySQL 服务在启动初期尚未就绪或网络闪断，程序会自动平滑降级至本地 SQLite 守护业务，待 MySQL 恢复后自动重新握手。*

---

### 3. 数据持久化与常用参数

容器运行仅需持久化挂载 `./data` 目录（存放登录凭据、系统配置、下载历史、RSS 缓存及下载文章）：
- `PORT`：服务端监听端口（默认 `5200`）
- `BIND_ADDR`：绑定地址（如需局域网或公网直接访问可设为 `0.0.0.0`，默认 `127.0.0.1` 配合 Nginx 反向代理）
- `RSS_BASE_URL`：可选，反向代理时指定对外公开的 RSS 基准网址（前端复制订阅链接及 XML 导出的图片、链接将统一使用该域名）
- `RSS_TOKEN`：可选，为 RSS 订阅源设置访问密钥（设置后需在订阅链接后附加 `?token=your_secret`）
- `ADMIN_PASSWORD`：可选（仅 Docker / 服务端部署生效，桌面客户端免登录）。首次启动配置后即开启管理后台登录（多用户 + 管理员/只读角色）并初始化 `admin` 账号密码；留空则保持免密直连，也可用 `WMP_AUTH_ENABLED=1` 强制开启（未设密码时自动生成随机初始密码写入 `data/initial-admin-password.txt` 并打印到日志，首次登录后强制改密）。注：RSS 订阅不受此限制，继续由 `RSS_TOKEN` 独立保护
- `WMP_AUTH_ENABLED`：可选，显式开关 Docker 管理后台登录（`1` 强制开启 / `0` 强制关闭；留空时仅在配置了 `ADMIN_PASSWORD` 或已生成 `data/users.json` 时启用）
- `DB_TYPE`：数据库引擎类型（`sqlite` 或 `mysql`，默认 `sqlite`）

### 4. 反向代理与公网安全最佳实践 (Lucky / Nginx / Caddy)

当你在家里的 NAS 或服务器部署并通过 Lucky / Nginx 暴露至公网供外部 RSS 阅读器使用时，建议采用以下安全实践：

- **方案 A：最小暴露面隔离（强烈推荐）**
  - **Lucky / Nginx 规则中仅反代以下 3 个路径**：
    1. `/api/articles/rss`（RSS 订阅源）
    2. `/api/articles/avatars/`（公众号头像静态资源）
    3. `/api/articles/serve-file/`（文章离线图片与 HTML 静态资源）
  - **管理后台完全留在内网**：根路径 `/`、账号管理、扫码登录等接口不配置公网转发，公网无法接触到后台管理，实现物理级网络隔离。
- **方案 B：全量反代 + 管理登录防御纵深**
  - 若反代了整个站点根路径，务必在 `.env` 中配置强密码 `ADMIN_PASSWORD`（或开启 `WMP_AUTH_ENABLED=1`）启用管理后台登录与多用户权限体系（`admin` / `viewer`）。登录后使用 HttpOnly 会话 Cookie（支持滑动过期、修改密码与吊销全部会话）；外部 RSS 阅读器抓取继续走白名单放行。
  - 若位于 Nginx / Lucky / Caddy 后，可同时设置 `WMP_TRUST_PROXY=1` 以记录真实客户端 IP。
  - 注意：`data/users.json` 生成后再次修改 `.env` 中的 `ADMIN_PASSWORD` 不会覆盖已有密码；忘记密码时可在容器内执行 `python -m backend.admin_auth reset-password admin` 重置并吊销全部会话。

---

## 💻 桌面端客户端安装

在 [Releases 发布页面](https://github.com/x554960766/wechat-mp-tools/releases) 提供以下安装包：

| 版本类型 | 体积大小 | 内置浏览器内核 | 运行要求 | 推荐场景 |
| :--- | :--- | :--- | :--- | :--- |
| **Full (完整版)** | 约 200 MB ~ 240 MB | ✅ 内置独立 Chromium | 零外部依赖，解压即用 | **强烈推荐大部分用户选择**，运行最稳定 |
| **Lite (轻量版)** | 约 40 MB ~ 60 MB | ❌ 不内置 | 电脑已装有 Chrome 或 Edge | 适合网络带宽有限或追求小体积的用户 |

---

## 🛠️ 本地源码运行与开发

如果你希望直接运行源码：

```bash
# 1. 克隆代码
git clone https://github.com/x554960766/wechat-mp-tools.git
cd wechat-mp-tools

# 2. 安装 Python 依赖
pip install -r requirements.txt
playwright install chromium

# 3. 运行服务
python main.py    # 桌面客户端
# 或
python app.py     # 公众号 Web 界面（访问 http://localhost:5200）
# 或
python app_mp.py  # 仅公众号与 RSS 服务端（访问 http://localhost:5200）
```

---

## 📂 数据存储目录

- **桌面客户端**：
  - macOS: `~/Library/Application Support/WeChat MP Tools/data/`
  - Windows: 程序同级目录下的 `data/`
- **Docker 容器**：映射到宿主机挂载的 `./data` 目录

---

## ⚠️ 免责声明

1. 本项目所有功能仅供个人学习、技术研究与离线备份使用，严禁用于任何商业用途或非法牟利行为。
2. 使用本工具下载内容时，请严格遵守相关平台的用户服务协议及法律法规。因不当使用所引发的账号限制或法律纠纷，由使用者本人承担全部责任。
3. 本项目为开源软件，按“现状”提供，不包含任何形式的明示或暗示担保。
