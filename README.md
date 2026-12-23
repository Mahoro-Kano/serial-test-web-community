# Serial Test Web · Community

用一张可拖动的网络拓扑，查看设备状态、回放请求的往返过程，并分清「失败」和「没有观测到」。独立自托管，Python 标准库 + SQLite + 浏览器原生 SVG，不依赖第三方服务、CDN、云账号或 API 密钥。

A small, self-hosted topology and trace explorer. Use synthetic data to learn the interface, or run a real agent and submit your own anonymous application events. No hosted backend is required.

## 两分钟看演示

在下载或克隆后的**仓库根目录**，用 Linux 或 macOS、Python 3.10 或以上版本运行：

```sh
python3 -m serialweb --demo
```

1. 打开 **http://127.0.0.1:8765/**。只看到登录框是正常的。
2. 在自己的电脑上打开 `~/.serialweb/demo/view-token`，复制其中的查看令牌到页面。不要把它放入 URL、公开截图或聊天。浏览器只在内存中使用令牌，刷新后需要重新输入。
3. 在「网络拓扑」选一笔事务，点播放，再切到时序视图。拖动节点会自动重新布线。画布中的数据包沿当前路径移动，不代表真的抓到了 TCP 包。
4. 打开「服务器预警」「历史性能趋势」和「故障测试中心」。演示数据有明确标记，时间固定；它不是实时监控。按 Ctrl+C 可停止服务。

## 接入第一台真实设备

先停止演示服务，再启动**正常模式**：

```sh
python3 -m serialweb
```

此时访问同一网址，改用 `~/.serialweb/live/view-token`。新实例应当为空。演示与真实模式使用不同目录，且拒绝混用。在另一个终端（同一仓库根目录）：

```sh
python3 -m serialweb.probe --url http://127.0.0.1:8765 \
  --token-file ~/.serialweb/live/ingest-token --node n-first --label "Test host" --once
```

刷新网页，确认出现 **Test host**。把 `--once` 换成 `--interval 30` 可持续采集。远端设备只需要**上报**令牌，通过自己的 HTTPS 入口连接；不要下发查看令牌。Linux 可测 CPU、内存和文件系统；不支持的指标显示未测，不填假数。节点名称用不含个人或服务器信息的别名。

### 让第一笔真实事务动起来

下面的示例在本机临时起一个只返回 HTTP 204 的服务，**实际发出并收到一次请求**，记录三个应用层时间点。不会访问外部网络；没有观测到的数据量记为 null。

```sh
python3 examples/observed_roundtrip.py | python3 -m serialweb.probe \
  --url http://127.0.0.1:8765 --token-file ~/.serialweb/live/ingest-token --report-stdin
```

刷新拓扑，选择 **Local example round trip** 观察去程、处理、回程。示例只证明此次本机 HTTP 往返。接入你自己的应用时，在实际处理点发匿名事件，并保持同一事务 ID。不会从机器心跳猜出调用链。字段、枚举、终态定义和保留范围见 [数据契约](docs/data-contract.md)。

## 从界面能判断什么

| 页面 | 看到的证据 | 不代表 |
|---|---|---|
| 拓扑与时序 | 已登记节点/边，同一事务按方向回放；暂停、单步、切视图和全屏 | 自动发现公网网络；真实数据包抓包 |
| 服务器预警 | 基于被测资源与心跳的告警、恢复或缺测 | 缺样不等于机器健康，也不等于业务宕机 |
| 24 小时 / 7 天趋势 | 已上报样本、时间分桶、已知终态与耗时；没有分母不计算失败率 | 覆盖所有用户、计费流量或完整业务历史 |
| 故障测试 | 仅监控服务自身和 SQLite 的固定只读检查 | 公网连通性、安全扫描或任意 URL 测试 |

## 运行与安全

- 无需 `pip install` 或 Node.js 即可使用。浏览器建议使用带现代 SVG/Pointer Events 支持的版本；手机请横屏体验时序与拓扑。
- 默认只监听本机。选择其他端口：`python3 -m serialweb --port 8875`，再相应修改客户端地址。设置私有目录：`--state-dir /path/to/private-state`；现有目录需为运行者私有（0700）。目录路径只是示例，请替换为自己的。
- 首次启动生成独立查看和上报令牌，保存为 0600 文件。也可由密钥管理器提供 `SERIAL_VIEW_TOKEN` 和 `SERIAL_INGEST_TOKEN`（两个不同的随机值）。[配置样例](.env.example)不包含凭据，程序不会自动读取 dotenv。
- 对外部署前请阅读[自托管说明](docs/self-hosting.md)与[安全模型](SECURITY.md)。此社区版为单租户系统，不包含第三方账号绑定、真实生产适配器、外部推送或收费调用。
- **授权**：[MIT](LICENSE)。社区实现独立编写。项目不包含任何生产系统、原始日志、真实业务事务、私有地址或过去的版本历史。

## 开发与验证

```sh
python3 -B -m unittest discover -s tests -p 'test_*.py'
node --test tests/topology.test.cjs
```

Node.js 仅用于可选几何测试。提交前请审查变更并运行 `python3 -B tests/audit_release.py --help` 了解如何检查发布范围。不要提交本地状态目录、SQLite 文件、令牌或现场截图。
