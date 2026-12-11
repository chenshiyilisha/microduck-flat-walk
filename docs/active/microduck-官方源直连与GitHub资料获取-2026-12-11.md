# 官方源直连 + GitHub 资料获取工具（2026-12-11）

## 背景与触发

用户诉求演进：「弄一个由 AI 控制的代理，方便查资料」→「除了 GitHub，以后还可给镜像官方源、依赖用，不用去清华、阿里找」→「工具怎么做，多查查资料」。

按规矩先查一手 + 实测，不推导。

## 一手诊断（实测，非推测）

环境：Clash Verge Rev（mixed-port 7897，sidecar pipe，**无 TCP 控制端口** 9090 不通），虚拟网卡 `Meta`/`outline-tap0`，系统代理注册表关闭（靠 TUN），环境变量 `HTTP(S)_PROXY=http://127.0.0.1:26900`。

### git clone 为什么失败（病根）

| 通路 | 结果 |
|---|---|
| `git ls-remote github.com` schannel 后端 | `schannel: failed to receive handshake` |
| 切 openssl 后端（7897/26900/直连） | 全挂 `unexpected eof while reading` |
| `socks5h://` 7897 | 同样 schannel 握手失败 |
| `curl -v github.com` 走 7897 | CONNECT 隧道 **200 建立**、ALPN 协商成功，随后 TLS `renegotiating` 卡死 |

结论：**不是"代理不稳定"，是 github.com 主域 TLS 握手被针对性干扰**（隧道本身正常）。换 DNS / 改 hosts 无效（一手资料：Client Hello 发出后无响应属 TLS 层被切，解析层修复救不了）。

### 能通的入口（决定性）

| 入口 | 实测 | 用途 |
|---|---|---|
| `codeload.github.com/<o>/<r>/tar.gz/refs/heads/<b>` | **200**，540MB/1405 文件/110s，`-C -` 断点可用 | **整仓源码** |
| `raw.githubusercontent.com/<o>/<r>/<b>/<path>` | 200，0.37s | 单文件 |
| `ssh.github.com:443` | TCP OPEN | git over SSH 备用 |
| `api.github.com/contents` | 403（未认证 60/h 配额耗尽） | 需 token，非首选 |

### 官方源探活（404=域名通，000=真不通）

- 通：`pypi.org`、`files.pythonhosted.org`(404)、`registry.npmjs.org`、`static.crates.io`(404)、`repo1.maven.org`、`nodejs.org`、`download.pytorch.org`、`deb.debian.org`、`objects.githubusercontent.com`(404)
- 不通：`huggingface.co`、`cdn-lfs.huggingface.co`、`registry-1.docker.io`、`auth.docker.io`、`proxy.golang.org`

### 一手文档确认

- pip Configuration：命令行 > 环境变量(`PIP_<NAME>`) > 配置文件；pip 读标准代理变量，`--index-url` 设官方即绕开镜像
- npm Config v11：`https-proxy` 默认读 `HTTPS_PROXY`/`https_proxy`/`HTTP_PROXY`/`http_proxy`，`noproxy` 默认读 `NO_PROXY`
- Cargo config：`http.proxy` 读 `CARGO_HTTP_PROXY`/`HTTPS_PROXY`/`https_proxy`/`http_proxy`；`http.check-revoke` 仅 Windows 默认 true
- GitHub 六入口分工：`github.com`(网页/git)/`raw`(单文件)/`codeload`(zip/tarball)/`objects`(release)/`api`/`release-assets`；源码 tarball 走 codeload

**结论：主流包管理器官方源在当前代理下已能直连，且原生读代理环境变量，确实无需清华/阿里镜像。git 是唯一特例（主域被切），走 codeload/raw。**

## 落地工具（五层固化）

| 层 | 内容 |
|---|---|
| 脚本 | `md_gh_fetch.py`（probe/repo/file/sshurl，12/12 自检）；`md_official_fetch.py`（probe/how/env，15/15 自检） |
| 台账 | 新增 `official-fetch` 条目（28→29 工具，access=`offline-network` 联网零写板） |
| CLI | `md_toolbox.py` +2 定位断言 → 25/25；新增 `ACCESS_RANK.offline-network` |
| MCP | `mcp_server.py` +2（find/describe official-fetch，id 13/14）→ 20/20 |
| Skill | `microduck-toolbox` 加触发词/官方源段/access 边界；references 加行 |
| 知识库 | `MEMORY.md` 29 工具 + official-fetch 指针 + 判据 2028 |
| 证据 | `.workbuddy/evidence/official-fetch-probe-20261211.json` |

### 以后怎么用

```bash
PY=".../microduck-software/.venv-mjlab/Scripts/python.exe"
T=".../md_toolbox.py"
"$PY" -u "$T" --find 查资料              # 定位
"$PY" -u "$T" --describe official-fetch   # 一次拿全命令

# 拉完整仓库到本地（先拉再挖，符合用户规矩）
"$PY" -u .../md_gh_fetch.py repo hshi74/toddlerbot
# 单文件 / SSH 备用 / 探活
"$PY" -u .../md_gh_fetch.py file <o>/<r> <path>
"$PY" -u .../md_gh_fetch.py sshurl <o>/<r>
"$PY" -u .../md_official_fetch.py how pip|npm|cargo|all
```

## 关键决策与踩坑

- **不造"AI 控制 Clash 切节点"工具**：Clash Verge Rev 用 sidecar pipe，TCP 控制端口空，9090 不通——此路客观上不可行；且病根不是节点选择而是主域被切。
- **不动系统代理/路由/TUN/镜像配置**：用户规矩不擅自改 VPN/路由；工具只输出命令、零写配置。
- 自检踩坑：`repo_url 避开主域` 用子串匹配会把 `codeload.github.com` 误判（含 `github.com`）——改 `urlparse().hostname` 精确匹配；`ssh443` 用 curl HTTPS 探测不对（SSH-over-443 非 HTTP），改 socket TCP 建连；`404 判可达` 断言写成 `__doc__ is not None` 恒假红，改真跑 probe 用 404 源验证。
- 门禁硬编码坑复现：CLI/MCP 自检数变化致 `TOOLBOX_GATE_FAIL`（rc 全 0 却判红），四处同步 23→25/18→20/28→29/+41→+45 后 `ALL_SELFTESTS_PASS rc=0`、判据 2028。
- `ACCESS_RANK` 新增 `offline-network`，否则 `all_tools_have_access` 负对照失败。

## 边界（不假绿）

- 只解决"拿源码/依赖"，不解决 `git push` 写操作（写仍走主域可能被切）。
- 探活是时刻快照、会抖动；失败项标"重试/备选"，不假装稳定。
- 不通源（docker/huggingface/goproxy）不编造镜像命令。
- 下载成功 ≠ 源码可信/可编译，仍需本地核验；`ship_verdict=NOT_SHIPPABLE` 不变。
