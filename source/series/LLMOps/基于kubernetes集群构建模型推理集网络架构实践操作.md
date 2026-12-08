---
title: "基于 Kubernetes 集群构建模型推理集网络架构实践操作"
date: 2026-12-08 16:49:32
categories:
  - LLMOps
tags:
  - Kubernetes
  - 模型推理
  - 网络架构
  - LLMOps
  - GPU
  - Serving
order: 4
---


# 0  文档元信息
## 0.1  文档控制与适用范围
本文面向 AI 平台工程师、网络工程师与 SRE，给出在 Kubernetes 集群上构建模型推理集群网络的架构与步骤级实践。本文所述“推理集网络”指承载在线推理服务的 GPU 集群网络：以南北向链路（DNS → L4 负载均衡 → Gateway → 推理服务）承载请求，以东西向链路承载 PD 分离下的 KV 传输与模型加载。推理流量具有长连接、流式输出、突发并发与首 token 时延敏感的特征，网络设计的重心是“入口稳定、连接不中断、路由可灰度、KV 低时延”。
*表 1  文档控制信息*
| 项目 | 内容 | 责任/状态 |
| --- | --- | --- |
| 文档版本 | V1.0 | 技术基线 |
| 集群基线 | Kubernetes 1.28+，Gateway API 与控制器按组织标准 | 小版本差异投产前核对 |
| 入口方案 | L4 LB + Gateway API（或 Ingress）；TLS 终止在 Gateway | 二选一 |
| 东西向 | PD 分离时 KV 传输走独立 net1（RDMA 或 TCP） | 按推理引擎能力确定 |
| 弹性 | HPA / KEDA 按并发与队列深度伸缩 | 按指标可用性 |
| Owner / 评审人 | 待登记 | 由使用团队补齐 |
| 密级 / 生效范围 | 待登记 | 不得公开分发真实域名、VIP 与证书 |
| 实测状态 | 未在真实集群执行压测、故障与灰度演练 | 上线前完成隔离验证 |

## 0.2  版本基线与兼容性
推理集群的网络由入口层（LB、Gateway、Route）、服务层（Service、Endpoint、会话保持）、东西向层（KV 传输、模型加载）与节点层（内核连接跟踪、DNS、网卡）组成。Gateway API 仍在快速演进，不同版本的资源字段差异较大，必须以目标版本为准；Ingress 控制器的注解与超时参数也随版本变化。
长连接对流式输出至关重要：任何一跳的空闲超时或代理缓冲都可能导致 SSE 中断。网关、Service、推理引擎与客户端四处的超时必须形成递增关系，并禁止中间层缓冲响应体。
*表 2  环境快照记录模板*
| 类别 | 必须记录的内容 | 验收证据 |
| --- | --- | --- |
| 入口 | LB 类型与 VIP、Gateway 控制器版本、GatewayClass | 配置快照 |
| 路由 | HTTPRoute、TLS 证书、限流策略 | 资源清单 |
| Service | 类型、externalTrafficPolicy、会话保持 | Service 清单 |
| 东西向 | net1 NAD、KV 传输方式与端口 | NAD 与引擎配置 |
| 内核 | conntrack、端口范围、somaxconn | sysctl 输出 |
| 推理引擎 | 版本、PD 分离配置、模型加载方式 | values 与日志 |

## 0.3  使用约定与安全声明
- 示例命令使用 bash 与 kubectl；<大写占位符> 必须替换，不得原样执行。
- 示例域名使用 <API_DOMAIN>，网段使用 10.10.10.x 与 10.10.40.x 文档网段，生产环境不得照抄。
- 证书、私钥与 Token 一律以占位符表示，禁止写入文档或 ConfigMap 明文。
- LB、Gateway 与内核参数变更属于高风险变更，须关联变更单并明确回滚。
*表 3  变更记录*
| 版本 | 日期 | 变更说明 | 验证状态 |
| --- | --- | --- | --- |
| V1.0 | 2026-12-07 | 初始版本：需求、架构、入口与东西向设计、组件配置、实施步骤、验证、运维与故障处置 | 文档级评审；现场实测由使用团队完成后登记 |

# 1  摘要与核心结论
推理集群的网络问题集中在三处：入口能否在突发流量下保持连接、长连接与流式输出能否不被中间层打断、PD 分离后的 KV 传输能否满足时延。本方案以“分层入口 + 显式超时链 + 独立 KV 网络 + 内核连接跟踪调优”为主线，并给出 Gateway API、Service、推理引擎与内核参数的配置基线和验收检查点。
*表 4  核心结论*
| 主题 | 结论 | 必须形成的证据 |
| --- | --- | --- |
| 入口链路 | DNS → L4 LB → Gateway（TLS 终止）→ HTTPRoute → Service | 链路图与资源清单 |
| 长连接 | 四级超时递增，禁止代理缓冲 | 超时表与流式测试 |
| Service | externalTrafficPolicy 与会话保持按场景选择 | Service 配置 |
| PD 分离 | Prefill 与 Decode 独立池，KV 走 net1 | 引擎配置与拓扑 |
| 模型加载 | 对象存储 + 本地缓存 + 预热 | 冷启动记录 |
| 弹性 | 按并发与队列伸缩，连接排空 | HPA/KEDA 配置 |
| 内核 | conntrack 与端口范围按并发估算 | sysctl 快照 |

## 1.1  非目标与边界
本方案不涉及推理引擎的模型量化、批处理策略与显存管理，也不替代 CDN 与 WAF 的运营。KV 传输协议的内部实现由引擎决定，本文只描述网络承载方式与验证方法。
## 1.2  上线约束与风险总览
- 上线前必须完成流式长连接压测、Gateway 故障切换、LB 健康检查与 KV 网络时延四类验证。
- 任一跳的超时小于上游都会导致流中断，必须逐跳核对。
- externalTrafficPolicy=Cluster 会隐藏客户端 IP 并增加一跳，需按业务取舍。
- 所有时延与并发指标均为待实测项，本文默认值只是规划起点。
警告：若推理引擎不支持 PD 分离，可跳过 KV 网络部分，但入口与长连接章节仍然适用。
# 2  背景、现状与需求分析
## 2.1  业务背景
在线推理服务以 HTTP 或 gRPC 对外提供，客户端通常保持长连接并以 SSE 接收流式 token。单连接持续数秒到数分钟，突发并发时连接数迅速上升；PD 分离后，Prefill 节点把 KV 缓存传给 Decode 节点，KV 传输时延直接影响首 token 时延。Kubernetes 的 Service 与 Ingress 提供了基础能力，但默认超时、缓冲与连接跟踪参数往往不满足长连接与高并发需求。
## 2.2  现状评估
*表 5  现状评估清单*
| 检查项 | 正常信号 | 风险信号 |
| --- | --- | --- |
| 入口 | LB 与 Gateway 分层，TLS 终止明确 | 多层代理重复 TLS |
| 流式 | SSE 全程无中断 | 60 秒左右断流 |
| 超时 | 客户端 < 网关 < 引擎递增 | 网关超时小于引擎 |
| Service | 会话保持按需，externalTrafficPolicy 已评估 | 客户端 IP 丢失或跨节点转发 |
| KV 网络 | 独立 net1，低时延 | 与请求流量共用网卡 |
| 内核 | conntrack 与端口范围按并发设置 | 连接被丢弃 |
| DNS | 解析稳定 | Pod 启动解析慢 |

## 2.3  需求清单
*表 6  功能与非功能需求*
| 编号 | 需求 | 验收标准 |
| --- | --- | --- |
| R1 | 统一入口与 TLS 终止 | HTTPS 可访问，证书有效 |
| R2 | 按路径/头路由到多模型 | 请求到达正确后端 |
| R3 | 流式输出不中断 | 长 SSE 全程稳定 |
| R4 | 会话保持可选 | 按配置生效 |
| R5 | PD 分离 KV 传输 | KV 走 net1，时延达标 |
| R6 | 灰度与金丝雀 | 按权重分流 |
| N1 | 首 token 时延 | 在目标内（待实测） |
| N2 | 并发连接数 | 支撑目标并发（待实测） |
| N3 | 故障切换 | Gateway 故障不影响新请求 |
| N4 | 弹性伸缩 | 扩缩不影响存量连接 |

## 2.4  约束与假设
- 集群拥有可用的 L4 负载均衡（云 LB、MetalLB 或硬件 LB）。
- Gateway API 控制器或 Ingress 控制器已部署，支持长连接与流式。
- 推理引擎支持 PD 分离与 KV 传输（如需），或单服务模式。
- 客户端允许调整空闲超时与重连策略。
## 2.5  入口技术选型对比
入口候选为 Ingress（NGINX 类）、Gateway API（Envoy/Contour/云厂商实现）与“云 LB 直通 + 原生 Service”。Ingress 成熟但注解扩展不一致；Gateway API 标准化程度高、支持路由与策略分离，但版本演进快；云 LB 直通简单但缺少七层能力。本方案以 Gateway API 为基线，Ingress 作为备选。
*表 7  入口方案对比*
| 维度 | Ingress（NGINX 类） | Gateway API | 云 LB 直通 |
| --- | --- | --- | --- |
| 七层能力 | 注解扩展 | 标准资源（Route、Policy） | 有限 |
| 流式 | 需关闭缓冲与调超时 | 控制器相关 | 依赖 LB |
| 多模型路由 | Path / Host | Path / Header / Weight | 有限 |
| 标准化 | 注解差异大 | 高 | 低 |
| 适用 | 存量集群 | 新集群 | 简单暴露 |

## 2.6  KV 传输技术选型对比
PD 分离下 KV 传输候选为 RDMA（IB/RoCE）、TCP（主机网络）与共享存储。RDMA 时延最低，但要求两端具备 RDMA 网卡与引擎支持；TCP 通用性好，适合中小规模；共享存储简化传输但受存储带宽限制。本方案以 RDMA 为首选，TCP 为回退。
*表 8  KV 传输方案对比*
| 维度 | RDMA | TCP | 共享存储 |
| --- | --- | --- | --- |
| 时延 | 最低 | 中 | 取决于存储 |
| 带宽 | 高 | 中 | 受存储限制 |
| 网络要求 | 独立 net1 + RDMA | net1 或 net0 | 共享卷 |
| 引擎支持 | 需支持 UCX/RDMA | 普遍 | 需支持 |
| 复杂度 | 高 | 低 | 中 |

# 3  总体架构与核心原理
## 3.1  系统架构
客户端层、接入层、推理服务层与节点/物理网络层的关系如图 1 所示。
*图 1  推理集群网络四层架构*
*表 9  核心组件职责*
| 组件 | 职责 | 运维关注点 |
| --- | --- | --- |
| L4 LB | VIP、健康检查、四层分发 | 会话保持与 DR 模式 |
| Gateway | TLS 终止、限流、路由入口 | 版本与 GatewayClass |
| HTTPRoute | 按路径/头/权重路由 | 规则顺序与优先级 |
| Service | 抽象后端与端点 | externalTrafficPolicy |
| EndpointSlice | 端点列表 | 就绪与拓扑 |
| KV 传输组件 | Prefill 到 Decode 的 KV 传递 | net1 与时延 |
| 推理引擎 | 模型服务与 PD 分离 | 超时与流式配置 |

## 3.2  流量模型与连接数估算
推理入口的并发连接数可由“QPS × 平均连接保持时间”估算（Little 定律），再叠加重连与探针流量。例如 200 QPS、平均保持 20 秒，稳态约 4000 条连接；若客户端重连风暴放大 2 倍，需按 8000 条规划。conntrack 表、端口范围与网关文件句柄按此估算并留余量。
*表 10  连接数估算口径*
| 项目 | 口径 | 示例 |
| --- | --- | --- |
| 稳态连接 | QPS × 平均保持时间 | 200 × 20 = 4000 |
| 峰值连接 | 稳态 × 峰值系数 | 4000 × 2 = 8000 |
| conntrack | 峰值 × 余量（3-5 倍） | 8000 × 4 = 32000 |
| 临时端口 | 每节点出站连接数 | 按网关节点估算 |
| 文件句柄 | 每连接 1-2 个 | 按网关进程估算 |
| KV 连接 | Prefill 副本 × Decode 副本 | 按拓扑估算 |

## 3.3  Kubernetes 服务网络
Service 把请求分发到就绪端点。对外暴露时，externalTrafficPolicy 决定是否保留客户端 IP 与是否跨节点转发；sessionAffinity 决定是否按客户端 IP 保持；Internal Traffic Policy 决定内部流量是否限定在本节点。
*表 11  Service 关键配置*
| 配置 | 取值 | 影响 |
| --- | --- | --- |
| type | ClusterIP / LoadBalancer / NodePort | 暴露方式 |
| externalTrafficPolicy | Cluster 或 Local | 客户端 IP 与跨节点转发 |
| sessionAffinity | None 或 ClientIP | 会话保持 |
| internalTrafficPolicy | Cluster 或 Local | 内部流量路径 |
| publishNotReadyAddresses | 按需 | 启动期流量 |
| trafficDistribution | PreferClose（新版本） | 拓扑偏好 |

## 3.4  长连接与流式原理
SSE 依赖一条持续的 HTTP 响应，中间任何一跳关闭连接都会导致断流。需要同时处理三类超时：连接空闲超时（keep-alive）、读超时（等待上游字节）、总时长超时（如网关的 request timeout）。推荐设置为客户端 ≤ 网关 ≤ 引擎，并关闭网关与 LB 的响应缓冲。
*表 12  超时与缓冲配置*
| 位置 | 参数 | 建议 |
| --- | --- | --- |
| 客户端 | 空闲/总超时 | ≤ 网关 |
| L4 LB | 空闲超时 | ≥ 网关读超时 |
| Gateway | 读超时 / 流式空闲 | ≥ 引擎最大生成时间 |
| Service | 无直接超时 | 依赖内核 |
| 推理引擎 | 请求超时 | 按最长生成时间 |
| 代理缓冲 | 响应缓冲 | 关闭 |

## 3.5  PD 分离与 KV 传输
请求链路与 KV 传输路径如图 2 所示。
*图 2  推理集群南北向与东西向拓扑*
PD 分离把预填充与解码拆到不同副本组，Prefill 完成后把 KV 缓存传给 Decode。传输可走 RDMA、TCP 或共享存储，走独立 net1 可避免与南北向请求争抢。网关按引擎的路由协议把请求先发到 Prefill，再由引擎内部完成 KV 交接。
*表 13  PD 分离网络要点*
| 项目 | 要点 | 说明 |
| --- | --- | --- |
| 副本组 | Prefill 与 Decode 独立 Deployment | 独立扩缩 |
| Service | 各自 Service，网关按规则选择 | 路由策略 |
| KV 网络 | net1 独立 VLAN | 低时延 |
| 端口 | 引擎 KV 端口 | 以引擎为准 |
| 亲和 | Prefill 与 Decode 同 zone | 减少跨 Leaf |

## 3.6  模型加载与冷启动
推理副本启动时需加载模型，数十 GB 的模型从对象存储直接拉取会拉长冷启动。通过本地 NVMe 缓存、P2P 分发与启动探针，把加载从分钟级压缩到秒级（待实测），并避免加载流量占用请求网络。
*表 14  模型加载策略*
| 策略 | 作用 | 注意 |
| --- | --- | --- |
| 本地缓存 | 副本重启免拉取 | NVMe 容量 |
| P2P 分发 | 多节点同时启动 | 节点间带宽 |
| 启动探针 | 就绪前不接流量 | 探针阈值 |
| 预热 | 启动后跑空请求 | 首请求时延 |
| 镜像固定 | 摘要固定 | 一致性 |

## 3.7  地址与端口规划
*表 15  地址与端口规划模板*
| 项目 | 示例值 | 说明 |
| --- | --- | --- |
| Pod CIDR（net0） | 10.233.64.0/18 | 由主 CNI 分配 |
| Service CIDR | 10.233.0.0/18 | apiserver 参数 |
| KV 网段（net1） | 10.10.40.0/24（示例） | 每节点一个地址 |
| 管理网段 | 10.10.10.0/24（示例） | 节点与带内 |
| HTTPS | 443/tcp | 客户端到 Gateway |
| HTTP | 80/tcp | 重定向 |
| 推理引擎 | 8000/tcp（示例） | Gateway 到引擎 |
| KV 端口 | <引擎端口>/tcp | Prefill 到 Decode |
| 指标 | 9090/tcp（示例） | 监控抓取 |

# 4  网络架构设计
## 4.1  物理拓扑与节点池
推理集群按职责划分节点池：网关节点池承载 LB 与 Gateway，要求南北向带宽充裕且可被客户端直达；GPU 节点池按 Prefill、Decode 或通用推理拆分；存储与管理网络独立规划。网关池与 GPU 池分开扩缩，互不抢占。
网关节点池、GPU 节点池与存储/管理/KV 网络的边界如图 3 所示。
*图 3  推理集群节点池与网络边界*
*表 16  节点池规划*
| 节点池 | 节点数（示例） | 关键标签/污点 | 网络要求 |
| --- | --- | --- | --- |
| gateway | ≥ 2（跨可用区） | role=gateway；污点 gateway=true | 南北向带宽、VIP 可达 |
| gpu-prefill | 按并发 | role=prefill；污点 gpu=prefill | net1 KV 网络 |
| gpu-decode | 按并发 | role=decode；污点 gpu=decode | net1 KV 网络 |
| gpu-general | 按需 | role=gpu-general | net0 + 存储网 |
| storage | 按需 | role=storage | 存储网段 |
| control | ≥ 3 | role=control | 管理网段 |

*表 17  网络平面划分*
| 平面 | 承载流量 | 网段（示例） | 隔离方式 |
| --- | --- | --- | --- |
| net0 | Pod 间 Service 流量、控制面 | 10.233.64.0/18 | CNI 默认网络 |
| net1 | Prefill 到 Decode 的 KV 传输 | 10.10.40.0/24 | 独立 VLAN / RDMA |
| 存储网 | 模型拉取、缓存分发 | 10.10.10.0/24 | 节点网卡/VLAN |
| 管理网 | apiserver、监控、SSH | 10.10.10.0/24 | 带外/带内 |
| 南北向 | 客户端到 Gateway | LB VIP | 边缘网段 |

## 4.2  入口链路设计
入口链路固定为 DNS → L4 LB → Gateway → HTTPRoute → Service → Pod。DNS 解析到 LB 的 VIP；LB 做四层分发与健康检查；Gateway 终止 TLS 并执行限流与路由；HTTPRoute 按路径、头或权重选择后端。每跳只做自己的事，避免重复 TLS 与重复路由。
*表 18  入口链路各跳职责*
| 跳 | 组件 | 职责 | 不该做的事 |
| --- | --- | --- | --- |
| 1 | DNS | 解析到 LB VIP，TTL 便于切换 | 直接指向 Pod |
| 2 | L4 LB | 四层分发、健康检查、会话保持（可选） | TLS 终止（除非设计如此） |
| 3 | Gateway | TLS 终止、限流、跨域 | 业务路由 |
| 4 | HTTPRoute | 路径/头/权重路由到 Service | 直接指向 Pod |
| 5 | Service | 端点选择与负载均衡 | 超时控制 |
| 6 | 推理 Pod | 生成与流式输出 | 依赖网关缓冲 |

*表 19  LB 到 Gateway 的对接方式*
| 方式 | 说明 | 适用 |
| --- | --- | --- |
| NodePort | LB 后端为节点端口，Gateway 以 NodePort/LoadBalancer 暴露 | 通用 |
| hostNetwork | Gateway Pod 以宿主机网络运行，LB 后端为节点 IP | 高性能边缘 |
| LoadBalancer Service | 由 cloud-controller-mapper 或 MetalLB 分配 VIP | 云上或 L2 |
| DSR/透明 | LB 只改目的地址，Gateway 看到客户端 IP | 需要客户端 IP |

## 4.3  Service 与端点配置
Service 的选择取决于是否需要客户端 IP、是否跨节点转发与是否需要会话保持。推理服务通常无状态（单服务模式）或由引擎自身路由（PD 分离），默认不需要会话保持；只有引擎把上下文缓存在本地时才启用 ClientIP 或基于头的会话保持。
*表 20  场景化 Service 配置*
| 场景 | type | externalTrafficPolicy | sessionAffinity | internalTrafficPolicy |
| --- | --- | --- | --- | --- |
| Gateway 对外（NodePort） | NodePort | Local（保留客户端 IP） | None | Cluster |
| Gateway 对外（云 LB） | LoadBalancer | Local | None | Cluster |
| 单服务推理 | ClusterIP | 不适用 | None | Cluster |
| 引擎本地上下文缓存 | ClusterIP | 不适用 | ClientIP | Cluster |
| Decode 紧邻 Prefill（同节点） | ClusterIP | 不适用 | None | Local（仅同节点端点） |
| headless（引擎自管路由） | ClusterIP（clusterIP: None） | 不适用 | None | Cluster |

就绪探针决定端点是否加入 Service。推理 Pod 必须等模型加载完成后再就绪，否则会把流量打到未就绪的副本导致超时。
*表 21  探针对网络的影响*
| 探针 | 失败后果 | 建议 |
| --- | --- | --- |
| startupProbe | 未通过前不接流量 | 按模型加载时间设置 failureThreshold |
| readinessProbe | 失败则从端点移除 | 检查引擎健康接口，不检查模型 |
| livenessProbe | 失败则重启 | 阈值放宽，避免长请求期间误杀 |
| preStop | 优雅终止 | sleep 后再退出，等待连接排空 |

## 4.4  超时链与 keepalive 设计
流式输出的超时链必须逐跳递增：客户端空闲超时 ≤ Gateway 流式空闲超时 ≤ 引擎请求超时；L4 LB 的空闲超时必须 ≥ Gateway。任何一跳小于上游都会造成“固定时间断流”。推荐基线：客户端 300 秒、网关流式空闲 1800 秒、引擎请求超时 3600 秒、LB 空闲 3600 秒。
*表 22  超时基线（示例，需按业务调整）*
| 位置 | 参数 | 基线 | 说明 |
| --- | --- | --- | --- |
| 客户端 | 空闲超时 / 总超时 | 300s / 3600s | 低于网关 |
| L4 LB | TCP 空闲超时 | 3600s | 不低于网关 |
| Gateway | 流式空闲超时 | 1800s | 按最长生成时间 |
| Gateway | 请求总超时 | 3600s | 与引擎一致 |
| Service/kube-proxy | 无直接超时 | 依赖 conntrack | tcp_timeout_established |
| 推理引擎 | 请求超时 | 3600s | 覆盖最长输出 |

TCP keepalive 用于发现半开连接；推理 Pod 通过 Pod 的 securityContext 的 sysctl 设置 keepalive 参数时需要集群允许安全 sysctl。
# 客户端 keepalive 建议（以 curl 为例，验证链路是否能长时间保持）
curl -N --no-buffer --max-time 3600 \
- H "Authorization: Bearer <TOKEN>" \
- H "Content-Type: application/json" \
https://<API_DOMAIN>/v1/models/a/chat \
- d '{"model":"a","stream":true,"messages":[{"role":"user","content":"<PROMPT>"}]}'
# 逐跳查看空闲超时（Gateway 控制器实现不同，以控制器文档为准）
kubectl -n inference-system get gateway inference-gw -o yaml
kubectl -n inference-system get backendtrafficpolicy -o yaml
## 4.5  东西向 KV 网络
PD 分离下 KV 传输是东西向的主要流量。KV 网络使用独立 net1，通过 Multus 以 macvlan/host-device/SR-IOV 或 RDMA 设件接入 Pod；net1 不设默认路由，避免 Pod 到 apiserver 与镜像仓库的流量误走 KV 网。
*表 23  KV 网络设计要点*
| 项目 | 设计 | 说明 |
| --- | --- | --- |
| 接入 | Multus + NAD（macvlan / host-device / SR-IOV） | 按网卡能力选择 |
| 路由 | net1 不设默认路由，只放行对端网段 | 逐 Pod 校验 |
| DNS | 不通过 net1 解析 | dnsPolicy 保持 ClusterFirst |
| 带宽 | 按 KV 大小 × 并发估算 | 见 4.10 |
| 时延 | 同 Leaf 优先，跨 Leaf 次之 | 拓扑感知调度 |
| MTU | 两端一致，RDMA 网络按交换机配置 | 逐跳校验 |

## 4.6  模型存储与加载网络
模型文件从对象存储或文件存储拉取，加载流量放在存储网而非请求网。每个节点用本地 NVMe 缓存模型文件，副本重启直接从缓存加载；多节点同时冷启动时用 P2P 分发降低对象存储出口压力。
*表 24  模型加载网络设计*
| 环节 | 承载网络 | 关注点 |
| --- | --- | --- |
| 对象存储拉取 | 存储网 | 出口带宽、并发限制 |
| P2P 分发 | 存储网或独立分发网 | 节点间带宽 |
| 本地缓存 | 节点 NVMe | 容量与淘汰策略 |
| 加载到显存 | 节点内部 PCIe | 不影响网络 |
| 预热请求 | net0 | 不经过 Gateway |

## 4.7  DNS 与 CoreDNS 优化
高并发下 Pod 对 Service 域名的解析频繁，ndots:5 会让每个短域名产生多次查询。推理 Pod 与 Gateway 通过 NodeLocal DNSCache 缓存解析，并把 Pod 的 ndots 调低，避免 DNS 成为启动与扩容的瓶颈。
*表 25  DNS 优化措施*
| 措施 | 配置 | 效果 |
| --- | --- | --- |
| NodeLocal DNSCache | link-local 地址缓存 | 减少 CoreDNS 压力 |
| 降低 ndots | dnsConfig.options ndots:1 | 减少查询次数 |
| 使用 FQDN | 引用带命名空间的完整域名 | 一次命中 |
| CoreDNS 副本 | 按集群规模扩容 | 避免单点 |
| Gateway 域名 | 外部域名由客户端 DNS 解析 | 不经 CoreDNS |

## 4.8  多租户与路由隔离
多租户路由以命名空间为单位：每个租户的 HTTPRoute 只能挂到 Gateway 的指定 listener，并通过 allowedRoutes 限定命名空间；后端 Service 只在租户命名空间内可见。模型 A 与模型 B 通过路径或头区分，灰度通过权重分流。
*表 26  多租户隔离手段*
| 层 | 手段 | 说明 |
| --- | --- | --- |
| Gateway | allowedRoutes 命名空间选择器 | 只允许租户 Route |
| HTTPRoute | hostnames / path / header 匹配 | 按模型分流 |
| 命名空间 | RBAC + ResourceQuota | 租户自治 |
| 网络 | NetworkPolicy 限制入口 | 只能从 Gateway 进入 |
| 密钥 | 按命名空间的 TLS Secret 与 Token | 不跨租户 |

## 4.9  网络安全策略
推理命名空间默认拒绝入站，只允许来自 Gateway 命名空间与监控命名空间的流量；出站允许 DNS、apiserver 与存储网，禁止访问其他租户。PD 分离时放行 net1 网段的 KV 端口。
*表 27  NetworkPolicy 规则*
| 方向 | 来源/目的 | 端口 | 说明 |
| --- | --- | --- | --- |
| 入站 | inference-system（Gateway） | 8000/tcp | 推理请求 |
| 入站 | monitoring | 9090/tcp | 指标抓取 |
| 入站 | 同租户 Prefill/Decode | <KV_PORT>/tcp | KV 传输 |
| 出站 | kube-system DNS | 53/udp, tcp | 解析 |
| 出站 | 存储网段 | 443/tcp | 模型拉取 |
| 其他 | 全部拒绝 | - | 默认拒绝 |

## 4.10  带宽与容量估算
南北向带宽按“并发连接 × 平均 token 速率 × 每 token 字节”估算；KV 带宽按“KV 大小 × 每秒交接次数”估算；模型加载带宽按“模型大小 / 目标加载时间”估算。估算结果用于选择网卡、交换机与 LB 规格并留出 2 倍余量。
*表 28  容量估算口径*
| 项目 | 口径 | 示例 |
| --- | --- | --- |
| 南北向出口 | 并发 × token/s × 字节/token | 2000 × 30 × 4 B ≈ 240 MB/s |
| KV 带宽 | KV 大小 × 交接次数/s | 按引擎与序列长度 |
| 模型加载 | 模型大小 / 目标时间 | 20 GB / 60 s ≈ 333 MB/s |
| conntrack | 峰值连接 × 余量 | 见 3.2 |
| 临时端口 | 每网关节点出站连接 | 按副本数 × 连接 |
| LB 规格 | 新建连接/s 与并发连接 | 按估算选型 |

# 5  组件部署与配置
## 5.1  组件清单
推理网络涉及的组件分为入口、服务、东西向、存储与可观测五类。每类组件的版本、配置与负责人在部署前登记。
*表 29  组件清单*
| 类别 | 组件 | 部署方式 | 负责人 |
| --- | --- | --- | --- |
| 入口 | L4 LB（MetalLB 或云 LB） | DaemonSet 或云服务 | 网络团队 |
| 入口 | Gateway 控制器 | Deployment + Service | 平台团队 |
| 入口 | cert-manager / 证书 | Deployment | 平台团队 |
| 服务 | kube-proxy / CNI | DaemonSet | 网络团队 |
| 服务 | NodeLocal DNSCache | DaemonSet | 平台团队 |
| 东西向 | Multus + NAD | DaemonSet + CR | 网络团队 |
| 东西向 | KV 传输组件 | 随引擎部署 | 算法平台 |
| 存储 | 模型缓存与 P2P 分发 | DaemonSet | 存储团队 |
| 可观测 | Prometheus / Grafana / 告警 | 平台组件 | SRE |

## 5.2  Gateway API 与控制器
Gateway API 资源（GatewayClass、Gateway、HTTPRoute）由控制器实现。安装前确认控制器版本支持的 Gateway API 版本，以及是否支持流式、超时策略与权重路由。
*表 30  Gateway 控制器能力核对*
| 能力 | 核对方式 | 本方案依赖 |
| --- | --- | --- |
| Gateway API 版本 | 控制器发布说明 | v1 标准 |
| TLS 终止 | listener tls 配置 | 必须 |
| HTTPRoute 权重 | backendRefs weight | 灰度 |
| 头匹配与修改 | matches headers / filters | 路由与灰度 |
| 流式空闲超时 | 控制器策略资源 | 长连接 |
| 限流 | 控制器策略资源 | 保护后端 |
| 本地策略 | Envoy Gateway 等 | 按需 |

## 5.3  L4 负载均衡
L4 LB 可以是云厂商 LB、硬件 LB 或 MetalLB。LB 后端指向 Gateway 的 NodePort 或 hostNetwork 端口，健康检查使用 Gateway 的健康接口，会话保持默认关闭。
*表 31  L4 LB 选型*
| 方案 | 部署 | 健康检查 | 适用 |
| --- | --- | --- | --- |
| 云 LB | 云服务 | LB 控制台 | 云上集群 |
| MetalLB（L2） | DaemonSet + CR | Speaker 通告 | 裸金属二层 |
| MetalLB（BGP） | DaemonSet + CR | BGP 邻居 | 裸金属三层 |
| 硬件 LB | 外部设备 | 设备配置 | 传统机房 |
| keepalived + VIP | DaemonSet | VRRP | 小规模 |

## 5.4  推理引擎网络参数
推理引擎需要配置监听地址、端口、请求超时、流式与 PD 分离相关参数。网络层面重点核对监听 0.0.0.0、超时不小于网关、流式不缓冲。
*表 32  推理引擎网络参数*
| 参数 | 建议 | 说明 |
| --- | --- | --- |
| 监听地址 | 0.0.0.0 | 容器内监听所有接口 |
| 端口 | 8000（示例） | 与 Service 对齐 |
| 请求超时 | 3600s | 不小于网关 |
| 流式 | 开启 | SSE 输出 |
| PD 分离 | 按引擎配置 | 见 8.4 |
| 代理头 | 信任网关 | 获取客户端 IP |
| CORS | 按业务 | 浏览器直连 |
| 最大并发 | 按显存与压测 | 保护副本 |

## 5.5  KV 传输组件
KV 传输组件随引擎部署：RDMA 模式需要设备插件与 NAD，TCP 模式需要 net1 与端口放行；共享存储模式需要 RWX 卷。
*表 33  KV 传输组件配置*
| 模式 | 依赖 | 关键配置 | 验证 |
| --- | --- | --- | --- |
| RDMA | RDMA 设备插件 + NAD（host-device/SR-IOV） | 设备名称、GID、端口 | ib_write_bw |
| TCP | NAD（macvlan）或 hostNetwork | KV 端口、网段 | iperf3 / 引擎日志 |
| 共享存储 | RWX PVC | 挂载路径、缓存目录 | 读写时延 |

## 5.6  模型分发与预热
模型分发组件负责从对象存储拉取模型并在节点间分发；预热在副本就绪前发送空请求，让引擎完成初始化（如 CUDA Graph 捕获、分词器加载）。
*表 34  模型分发与预热配置*
| 组件 | 配置 | 注意 |
| --- | --- | --- |
| 拉取器 | 仓库地址、并发、校验 | 镜像固定 |
| P2P 分发 | 分发网段、端口 | 存储网 |
| 本地缓存 | 缓存目录、容量 | NVMe |
| 预热脚本 | 模型名、请求模板 | 不产生业务输出 |
| 启动探针 | 加载完成判定 | 与预热配合 |

## 5.7  证书与密钥管理
TLS 证书由 cert-manager 或组织 CA 签发，私钥只存在 Secret 中；Gateway 通过 certificateRefs 引用。Token 与 API Key 通过 Secret 挂载或外部鉴权服务注入，不写入 ConfigMap。
*表 35  证书与密钥管理*
| 对象 | 存储 | 轮换 | 注意 |
| --- | --- | --- | --- |
| 服务端证书 | Secret（tls） | 自动或定期 | 域名匹配 |
| CA | Secret 或镜像 | 长期 | 客户端信任 |
| API Key | Secret 或外部鉴权 | 定期 | 不落日志 |
| 镜像仓库凭据 | Secret（dockerconfigjson） | 定期 | 命名空间隔离 |

## 5.8  限额与配额
Gateway 层限制每客户端的请求数与连接数，命名空间层限制 Service、Pod 与出站流量，避免单个租户耗尽连接跟踪表与网关句柄。
*表 36  限额与配额*
| 层 | 对象 | 基线 | 说明 |
| --- | --- | --- | --- |
| Gateway | 每客户端请求数/s | 按业务 | 限流策略 |
| Gateway | 每客户端连接数 | 按业务 | 防止连接耗尽 |
| 命名空间 | Service / Pod 数 | ResourceQuota | 租户隔离 |
| 命名空间 | 出站流量 | BandwidthLimit（可选） | 按需 |
| 节点 | conntrack | sysctl | 见 6.2 |

# 6  实施步骤一：前置准备
## 6.1  节点与网卡检查
确认网关节点与 GPU 节点的网卡、驱动、路由与 MTU 满足要求。网关节点需要能被 LB 直达，GPU 节点需要 net1 网卡存在且有 IP。
# 节点与内核版本
kubectl get nodes -o wide --show-labels | grep -E "role=(gateway|prefill|decode|gpu-general)"
# 网关节点：网卡、路由与 MTU
ip -br link
ip route show default
ip link show <NIC_NAME> | grep mtu
# GPU 节点：net1 网卡（示例 10.10.40.x 为文档网段）
ip -4 -br addr show <NET1_NIC>
ping -c 3 10.10.40.11
# RDMA 设备（KV 走 RDMA 时）
rdma link show
ibdev2netdev
*表 37  节点与网卡检查项*
| 检查项 | 通过标准 | 证据 |
| --- | --- | --- |
| 节点角色标签 | gateway/gpu 标签正确 | kubectl get nodes |
| 网关节点可达 | LB 健康检查通过 | LB 状态 |
| net1 地址 | 每节点一个地址且互通 | ip addr / ping |
| MTU | 两端一致 | ip link |
| RDMA | 链路 Up，端口 Active | rdma link |
| 驱动 | 与引擎要求匹配 | 驱动版本 |

## 6.2  内核连接跟踪与端口参数
按 3.2 的估算设置 conntrack 表、临时端口范围与监听队列。参数写入节点的 sysctl 配置文件或通过特权 DaemonSet 下发，并逐节点验证。
# /etc/sysctl.d/99-inference.conf（示例基线，按估算调整）
net.netfilter.nf_conntrack_max = 524288
net.netfilter.nf_conntrack_tcp_timeout_established = 7200
net.core.somaxconn = 65535
net.ipv4.ip_local_port_range = 10240 65000
net.ipv4.tcp_keepalive_time = 600
net.ipv4.tcp_keepalive_intvl = 30
net.ipv4.tcp_keepalive_probes = 3
net.ipv4.tcp_max_syn_backlog = 65535
net.core.netdev_max_backlog = 16384
# 应用并验证
sudo sysctl --system | grep -E "conntrack_max|somaxconn|ip_local_port_range"
sysctl net.netfilter.nf_conntrack_count net.netfilter.nf_conntrack_max
*表 38  内核参数基线*
| 参数 | 基线 | 说明 |
| --- | --- | --- |
| nf_conntrack_max | 524288 | ≥ 峰值连接 × 4 |
| nf_conntrack_tcp_timeout_established | 7200 | 与长连接匹配 |
| somaxconn | 65535 | 监听队列 |
| ip_local_port_range | 10240-65000 | 出站连接 |
| tcp_keepalive_time | 600 | 半开连接发现 |
| tcp_max_syn_backlog | 65535 | 突发新建 |
| netdev_max_backlog | 16384 | 网卡队列 |

## 6.3  DNS 与证书准备
为 Gateway 域名申请证书并创建 tls Secret；确认 DNS 记录指向 LB VIP；为 Pod 降低 ndots；部署 NodeLocal DNSCache。
# 创建 tls Secret（私钥用占位符表示，禁止写入文档）
kubectl -n inference-system create secret tls inference-tls \
- cert=<CERT_FILE> --key=<KEY_FILE>
# 检查 DNS 解析（域名与 VIP 为示例）
dig +short <API_DOMAIN>
dig +short <API_DOMAIN> @<DNS_SERVER>
# 验证证书链
openssl s_client -connect <LB_VIP>:443 -servername <API_DOMAIN> </dev/null 2>/dev/null \
| openssl x509 -noout -subject -dates

# Pod 级 ndots（节选）
# dnsConfig:
#   options:
#   - name: ndots
#     value: "1"
*表 39  DNS 与证书准备项*
| 项目 | 通过标准 | 证据 |
| --- | --- | --- |
| DNS 记录 | 解析到 LB VIP | dig 输出 |
| 证书 | 域名匹配、未过期 | openssl 输出 |
| Secret | 在 inference-system 命名空间 | kubectl get secret |
| ndots | 推理 Pod 为 1 | Pod 规格 |
| NodeLocal | DaemonSet 运行 | kubectl get ds |

## 6.4  节点池与标签
为网关节点与 GPU 节点打标签并加污点，使 Gateway 与推理 Pod 只调度到对应节点池。
# 网关节点池
kubectl label node <GW_NODE_1> node.kubernetes.io/role=gateway --overwrite
kubectl label node <GW_NODE_2> node.kubernetes.io/role=gateway --overwrite
kubectl taint node <GW_NODE_1> node.kubernetes.io/gateway=true:NoSchedule --overwrite
kubectl taint node <GW_NODE_2> node.kubernetes.io/gateway=true:NoSchedule --overwrite
# GPU 节点池（Prefill / Decode）
kubectl label node <PREFILL_NODE_1> node.kubernetes.io/role=prefill --overwrite
kubectl label node <DECODE_NODE_1> node.kubernetes.io/role=decode --overwrite
kubectl taint node <PREFILL_NODE_1> node.kubernetes.io/gpu=prefill:NoSchedule --overwrite
kubectl taint node <DECODE_NODE_1> node.kubernetes.io/gpu=decode:NoSchedule --overwrite
kubectl get nodes -L node.kubernetes.io/role
*表 40  标签与污点规划*
| 节点池 | 标签键 | 标签值 | 污点 |
| --- | --- | --- | --- |
| gateway | node.kubernetes.io/role | gateway | gateway=true:NoSchedule |
| gpu-prefill | node.kubernetes.io/role | prefill | gpu=prefill:NoSchedule |
| gpu-decode | node.kubernetes.io/role | decode | gpu=decode:NoSchedule |
| gpu-general | node.kubernetes.io/role | gpu-general | gpu=general:NoSchedule |

## 6.5  命名空间与配额
入口组件放在 inference-system，各模型放在各自租户命名空间。创建 ResourceQuota 与 LimitRange，禁止租户创建 LoadBalancer Service。
kubectl create namespace inference-system
kubectl create namespace inference-a
kubectl label namespace inference-a tenant=a --overwrite
kubectl -n inference-a create quota inference-a-quota --hard=services=20,pods=200 --overwrite
kubectl -n inference-system create quota inference-system-quota --hard=services=10 --overwrite
# 推理 Pod 的 ndots（节选）
# spec:
#   dnsConfig:
#     options:
#     - name: ndots
#       value: "1"
*表 41  命名空间规划*
| 命名空间 | 用途 | 配额（示例） | 说明 |
| --- | --- | --- | --- |
| inference-system | Gateway、LB 相关 | services=10 | 平台维护 |
| inference-a | 模型 A | services=20, pods=200 | 租户 A |
| inference-b | 模型 B | services=20, pods=200 | 租户 B |
| monitoring | 监控抓取 | - | 只读访问指标 |

## 6.6  前置验收
*表 42  前置验收清单*
| 验收项 | 通过标准 | 证据 |
| --- | --- | --- |
| 节点 | 标签与污点正确 | 6.4 输出 |
| 内核 | 参数生效且可查 | 6.2 输出 |
| DNS/证书 | 解析与证书有效 | 6.3 输出 |
| net1 | 互通且无默认路由 | 6.1 输出 |
| 配额 | 已创建 | 6.5 输出 |

# 7  实施步骤二：入口与网络组件部署
## 7.1  部署总览
部署顺序为 Gateway API CRD 与控制器 → L4 LB → Gateway/HTTPRoute → Service → 验收。每步都有可执行的检查命令与回滚方式。
*表 43  部署顺序*
| 步骤 | 内容 | 验收 | 回滚 |
| --- | --- | --- | --- |
| 7.2 | 安装 Gateway API 与控制器 | 控制器 Running | 卸载控制器 |
| 7.3 | 部署 L4 LB | VIP 可达 | 删除Advertisement |
| 7.4 | 创建 GatewayClass/Gateway/HTTPRoute | Gateway 程序化 | kubectl delete |
| 7.5 | 创建 Service | 端点就绪 | kubectl delete |
| 7.6 | 入口验收 | HTTPS 200 | 回退到上一版 |

## 7.2  安装 Gateway API 与控制器
先安装 Gateway API 的 CRD，再安装控制器（以 Envoy Gateway 为例，版本按组织标准固定）。安装后确认 GatewayClass 已出现。
# Gateway API CRD（版本按控制器要求固定）
kubectl apply -f https://github.com/kubernetes-sigs/gateway-api/releases/download/<GWAPI_VERSION>/standard-install.yaml
# 控制器（示例为 Envoy Gateway，版本占位）
helm upgrade --install eg oci://docker.io/envoyproxy/gateway-helm \
- n envoy-gateway-system --create-namespace --version <EG_VERSION>
kubectl -n envoy-gateway-system get pods
kubectl get gatewayclass
*表 44  Gateway 控制器安装检查*
| 检查项 | 通过标准 | 证据 |
| --- | --- | --- |
| CRD | gatewayclass 资源存在 | kubectl get crd |
| 控制器 | Pod Running | kubectl get pods |
| GatewayClass | Accepted=True | kubectl describe gatewayclass |
| Service | 类型与地址符合设计 | kubectl -n envoy-gateway-system get svc |

## 7.3  L4 负载均衡部署
以 MetalLB 为例：安装后创建 IPAddressPool 与 L2Advertisement，把 VIP 通告到网关节点所在的二层；云上集群改用云 LB 并把后端指向 Gateway 的 NodePort。
# MetalLB（示例）
kubectl apply -f https://raw.githubusercontent.com/metallb/metallb/<METALLB_VERSION>/config/manifests/metallb-native.yaml
kubectl -n metallb-system wait --for=condition=ready pod -l app.kubernetes.io/component=controller --timeout=120s
# IPAddressPool 与 L2Advertisement（网段为文档示例）
kubectl apply -f - <<EOF
apiVersion: metallb.io/v1beta1
kind: IPAddressPool
metadata:
name: ingress-pool
namespace: metallb-system
spec:
addresses:
- 10.10.10.200-10.10.10.201
- 
apiVersion: metallb.io/v1beta1
kind: L2Advertisement
metadata:
name: ingress-l2
namespace: metallb-system
spec:
ipAddressPools:
- ingress-pool
EOF
kubectl -n metallb-system get ipaddresspool,l2advertisement
*表 45  L4 LB 部署检查*
| 检查项 | 通过标准 | 证据 |
| --- | --- | --- |
| 控制器 | Running | kubectl get pods |
| Pool | 地址范围正确 | kubectl get ipaddresspool |
| 通告 | 节点收到 ARP 响应 | arping / ping VIP |
| VIP | 可 ping 通 | ping 10.10.10.200 |

## 7.4  GatewayClass、Gateway 与 HTTPRoute
创建 Gateway 指向控制器，监听 443 并终止 TLS；HTTPRoute 按路径路由到模型 A，并通过权重把 10% 流量发给金丝雀。
kubectl apply -f - <<EOF
apiVersion: gateway.networking.k8s.io/v1
kind: GatewayClass
metadata:
name: inference-gateway
spec:
controllerName: gateway.envoyproxy.io/gatewayclass-controller
- 
apiVersion: gateway.networking.k8s.io/v1
kind: Gateway
metadata:
name: inference-gw
namespace: inference-system
spec:
gatewayClassName: inference-gateway
listeners:
- name: https
port: 443
protocol: HTTPS
hostname: <API_DOMAIN>
tls:
mode: Terminate
certificateRefs:
- name: inference-tls
allowedRoutes:
namespaces:
from: All
- 
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
name: model-a
namespace: inference-a
spec:
parentRefs:
- name: inference-gw
namespace: inference-system
sectionName: https
hostnames:
- <API_DOMAIN>
rules:
- matches:
- path:
type: PathPrefix
value: /v1/models/a
backendRefs:
- name: model-a
port: 8000
weight: 90
- name: model-a-canary
port: 8000
weight: 10
EOF
kubectl -n inference-system get gateway inference-gw -o yaml
kubectl -n inference-a get httproute model-a -o yaml
*表 46  Gateway 与路由检查*
| 检查项 | 通过标准 | 证据 |
| --- | --- | --- |
| Gateway | Programmed=True、Accepted=True | kubectl describe gateway |
| Listener | 443/HTTPS 就绪 | status.listeners |
| HTTPRoute | Accepted=True、ResolvedRefs=True | kubectl describe httproute |
| 地址 | Gateway 地址为 VIP | status.addresses |

## 7.5  Service 配置
为 Gateway 创建 LoadBalancer Service（MetalLB 分配 VIP），为模型创建 ClusterIP Service；就绪前不加入端点。
kubectl apply -f - <<EOF
apiVersion: v1
kind: Service
metadata:
name: model-a
namespace: inference-a
labels:
app: model-a
spec:
type: ClusterIP
selector:
app: model-a
ports:
- name: http
port: 8000
targetPort: 8000
protocol: TCP
sessionAffinity: None
internalTrafficPolicy: Cluster
- 
apiVersion: v1
kind: Service
metadata:
name: model-a-canary
namespace: inference-a
labels:
app: model-a-canary
spec:
type: ClusterIP
selector:
app: model-a-canary
ports:
- name: http
port: 8000
targetPort: 8000
protocol: TCP
EOF
kubectl -n inference-a get svc,endpointslices -l app=model-a -o wide
*表 47  Service 配置检查*
| 检查项 | 通过标准 | 证据 |
| --- | --- | --- |
| 类型 | ClusterIP | kubectl get svc |
| 端点 | 就绪 Pod 的地址 | kubectl get endpointslices |
| 会话保持 | None | spec.sessionAffinity |
| 端口 | 8000 对齐引擎 | spec.ports |

## 7.6  Ingress 备选方案
存量集群若使用 NGINX Ingress，通过注解关闭缓冲、调大读超时并使用 cookie 会话保持；路由规则与 Gateway API 一一对应。
kubectl apply -f - <<EOF
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
name: model-a
namespace: inference-a
annotations:
nginx.ingress.kubernetes.io/ssl-redirect: "true"
nginx.ingress.kubernetes.io/proxy-buffering: "off"
nginx.ingress.kubernetes.io/proxy-read-timeout: "3600"
nginx.ingress.kubernetes.io/proxy-send-timeout: "3600"
nginx.ingress.kubernetes.io/proxy-body-size: "16m"
spec:
ingressClassName: nginx
tls:
- hosts:
- <API_DOMAIN>
secretName: inference-tls
rules:
- host: <API_DOMAIN>
http:
paths:
- path: /v1/models/a
pathType: Prefix
backend:
service:
name: model-a
port:
number: 8000
EOF
kubectl -n inference-a describe ingress model-a
*表 48  Ingress 备选配置*
| 注解 | 取值 | 作用 |
| --- | --- | --- |
| proxy-buffering | off | 流式不缓冲 |
| proxy-read-timeout | 3600 | 长连接 |
| proxy-send-timeout | 3600 | 长连接 |
| proxy-body-size | 16m | 长提示词 |
| ssl-redirect | true | 强制 HTTPS |
| upstream-hash-by | $http_x_session_id（可选） | 会话保持 |

## 7.7  入口验收
验收分四步：VIP 可达、TLS 有效、路由到正确后端、流式输出不中断。每步保留命令输出作为证据。
# 1) VIP 与端口
curl -sS -o /dev/null -w "%{http_code}\n" http://10.10.10.200:80 -H "Host: <API_DOMAIN>"
# 2) TLS
curl -sS -o /dev/null -w "%{http_code} %{ssl_verify_result}\n" https://<API_DOMAIN>/v1/models/a/health
# 3) 路由与灰度（多次请求，按引擎返回的实例响应头统计，头名称以引擎为准）
for i in $(seq 1 20); do
curl -sS -D - -o /dev/null https://<API_DOMAIN>/v1/models/a/health | grep -i "x-model"
done | sort | uniq -c
# 4) 流式
curl -N --no-buffer --max-time 600 https://<API_DOMAIN>/v1/models/a/chat \
- H "Authorization: Bearer <TOKEN>" -H "Content-Type: application/json" \
- d '{"model":"a","stream":true,"messages":[{"role":"user","content":"<PROMPT>"}]}'
*表 49  入口验收清单*
| 验收项 | 通过标准 | 证据 |
| --- | --- | --- |
| VIP | 80/443 可达 | curl 状态码 |
| TLS | 证书有效 | curl/openssl |
| 路由 | 到达 model-a | 响应头 |
| 灰度 | 约 10% 到金丝雀 | 统计 |
| 流式 | 持续输出无中断 | curl 输出 |

# 8  实施步骤三：业务接入
## 8.1  接入参数清单
接入前由模型负责人填写参数清单：镜像、模型路径、引擎端口、是否 PD 分离、KV 传输方式、期望并发与最长生成时间。平台根据清单生成 Deployment、Service 与 HTTPRoute。
*表 50  接入参数清单*
| 参数 | 示例值 | 来源 | 影响 |
| --- | --- | --- | --- |
| 镜像 | <REGISTRY>/inference-engine:<IMAGE_TAG> | 模型负责人 | 版本一致性 |
| 模型路径 | /models/<MODEL_NAME> | 模型负责人 | 挂载与预热 |
| HTTP 端口 | 8000 | 平台约定 | Service 与 Route |
| 最长生成时间 | 1800s | 业务 | 超时链 |
| PD 分离 | 是 / 否 | 模型负责人 | KV 网络与路由 |
| KV 传输 | RDMA / TCP | 平台 | NAD 与设备 |
| 期望并发 | 每副本 32 | 压测结论 | HPA 目标 |
| 副本范围 | 4 - 32 | 业务 | HPA 范围 |

## 8.2  net1 接入（NAD 与 Pod 注解）
PD 分离时为推理 Pod 附加 net1。TCP 模式使用 macvlan NAD；RDMA 模式使用 host-device 或 SR-IOV NAD 并配合 RDMA 设备插件。net1 不配置默认路由，Pod 注解引用命名空间内的 NAD。
kubectl apply -f - <<EOF
apiVersion: k8s.cni.cncf.io/v1
kind: NetworkAttachmentDefinition
metadata:
name: kv-net1
namespace: inference-a
spec:
config: |
{
"cniVersion": "0.4.0",
"type": "macvlan",
"master": "<NET1_NIC>",
"mode": "bridge",
"ipam": {
"type": "host-local",
"subnet": "10.10.40.0/24",
"rangeStart": "10.10.40.100",
"rangeEnd": "10.10.40.200"
}
}
EOF
kubectl -n inference-a get networkattachmentdefinition kv-net1 -o yaml
Pod 通过注解 `k8s.v1.cni.cncf.io/networks` 引用 NAD；附加后 Pod 内出现 net1 接口，默认路由仍在 net0。
*表 51  net1 接入检查*
| 检查项 | 通过标准 | 证据 |
| --- | --- | --- |
| 接口 | net1 存在且地址在网段内 | ip -br addr |
| 默认路由 | 仍走 net0 | ip route show default |
| 互通 | Prefill 到 Decode net1 地址可通 | ping / nc |
| DNS | 解析仍正常 | nslookup |
| apiserver | Pod 内可访问 | kubectl 日志无异常 |

## 8.3  推理 Deployment
Deployment 固定镜像摘要、设置启动/就绪/存活探针与 preStop，并通过节点选择器与容忍度落到对应节点池。引擎的监听地址为 0.0.0.0，keep-alive 超时不小于网关。
kubectl apply -f - <<EOF
apiVersion: apps/v1
kind: Deployment
metadata:
name: model-a
namespace: inference-a
labels:
app: model-a
spec:
replicas: 4
selector:
matchLabels:
app: model-a
template:
metadata:
labels:
app: model-a
spec:
nodeSelector:
node.kubernetes.io/role: gpu-general
tolerations:
- key: node.kubernetes.io/gpu
operator: Equal
value: general
effect: NoSchedule
terminationGracePeriodSeconds: 120
containers:
- name: engine
image: <REGISTRY>/inference-engine:<IMAGE_TAG>
args:
- host=0.0.0.0
- port=8000
- timeout-keep-alive=3600
- model=/models/<MODEL_NAME>
ports:
- name: http
containerPort: 8000
startupProbe:
httpGet:
path: /health
port: http
periodSeconds: 10
failureThreshold: 60
readinessProbe:
httpGet:
path: /health
port: http
periodSeconds: 10
timeoutSeconds: 5
failureThreshold: 3
livenessProbe:
httpGet:
path: /health
port: http
periodSeconds: 30
timeoutSeconds: 10
failureThreshold: 5
lifecycle:
preStop:
exec:
command: ["sh", "-c", "sleep 30"]
resources:
limits:
nvidia.com/gpu: 1
EOF
kubectl -n inference-a rollout status deployment/model-a --timeout=10m
kubectl -n inference-a get pods -o wide
*表 52  Deployment 网络相关检查*
| 检查项 | 通过标准 | 证据 |
| --- | --- | --- |
| 监听 | 0.0.0.0:8000 | kubectl logs / ss |
| 启动探针 | 模型加载后才通过 | events |
| 就绪 | 就绪后端点加入 | endpointslices |
| preStop | 30 秒排空 | Pod 规格 |
| 节点 | 落在目标节点池 | kubectl get pods -o wide |
| ndots | Pod 内为 1 | cat /etc/resolv.conf |

## 8.4  网关侧流式与超时策略
网关侧为模型路由设置流式空闲超时与请求总超时，并限制单连接缓冲区以免长响应被缓冲。不同控制器的策略资源名称不同，字段以控制器版本为准。
kubectl apply -f - <<EOF
apiVersion: gateway.envoyproxy.io/v1alpha1
kind: BackendTrafficPolicy
metadata:
name: model-a-stream
namespace: inference-a
spec:
targetRefs:
- group: gateway.networking.k8s.io
kind: HTTPRoute
name: model-a
connection:
bufferLimit: 4Mi
timeout:
http:
streamIdleTimeout: 1800s
requestTimeout: 3600s
EOF
kubectl -n inference-a get backendtrafficpolicy model-a-stream -o yaml
kubectl -n inference-system logs -l gateway.envoyproxy.io/owning-gateway-name=inference-gw --tail=200 \
| grep -i -E "error|warn"

*表 53  流式策略检查*
| 检查项 | 通过标准 | 证据 |
| --- | --- | --- |
| 策略生效 | Accepted=True | status.ancestors |
| 流式空闲 | 1800s | 策略资源 |
| 请求总超时 | 3600s | 策略资源 |
| 缓冲 | 受限且不缓冲响应体 | 控制器日志 |
| 长时间流 | 超过网关旧超时仍不断 | curl 计时 |

## 8.5  PD 分离路由与 KV 传输配置
Prefill 与 Decode 各自独立 Deployment 与 Service；网关层通过 InferencePool（Gateway API 推理扩展，实验性）或引擎自带路由器把请求先送 Prefill 再送 Decode；KV 传输由引擎的连接器通过 net1 完成。
kubectl apply -f - <<EOF
apiVersion: apps/v1
kind: Deployment
metadata:
name: model-a-prefill
namespace: inference-a
spec:
replicas: 2
selector:
matchLabels:
app: model-a-prefill
template:
metadata:
labels:
app: model-a-prefill
annotations:
k8s.v1.cni.cncf.io/networks: inference-a/kv-net1
spec:
nodeSelector:
node.kubernetes.io/role: prefill
tolerations:
- key: node.kubernetes.io/gpu
operator: Equal
value: prefill
effect: NoSchedule
containers:
- name: engine
image: <REGISTRY>/inference-engine:<IMAGE_TAG>
args:
- host=0.0.0.0
- port=8000
- kv-transfer-config=<KV_CONFIG_JSON>
env:
- name: KV_LISTEN_PORT
value: "<KV_PORT>"
- 
apiVersion: v1
kind: Service
metadata:
name: model-a-prefill
namespace: inference-a
spec:
type: ClusterIP
selector:
app: model-a-prefill
ports:
- name: http
port: 8000
targetPort: 8000
EOF
kubectl -n inference-a get pods -l app=model-a-prefill -o wide
kubectl -n inference-a exec <PREFILL_POD> -- ip route show
*表 54  PD 分离配置检查*
| 检查项 | 通过标准 | 证据 |
| --- | --- | --- |
| 副本组 | Prefill 与 Decode 独立 | kubectl get deploy |
| net1 | 两端均接入且互通 | ip addr / ping |
| KV 端口 | 两端一致且放行 | 引擎配置 |
| 路由 | 请求先 Prefill 后 Decode | 引擎日志 |
| 亲和 | 同 zone 优先 | 拓扑分布约束 |

## 8.6  模型加载与预热
模型文件挂载到统一路径，启动时由引擎加载；预热脚本在就绪前发送一次短请求，启动探针通过后才加入 Service。镜像以摘要固定，避免同一标签对应不同版本。
kubectl apply -f - <<EOF
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
name: model-cache
namespace: inference-a
spec:
accessModes: ["ReadWriteMany"]
resources:
requests:
storage: 200Gi
EOF
# 预热（在 Pod 内执行一次空请求，确认首 token 返回）
kubectl -n inference-a exec <POD> -- sh -c \
'curl -sS http://127.0.0.1:8000/v1/models/a/health && curl -sS -o /dev/null -w "%{http_code}\n" \
http://127.0.0.1:8000/v1/models/a/chat -H "Content-Type: application/json" \
- d "{\"model\":\"a\",\"max_tokens\":1,\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}]}"'
*表 55  模型加载检查*
| 检查项 | 通过标准 | 证据 |
| --- | --- | --- |
| 挂载 | 模型目录可读 | kubectl exec ls |
| 加载时间 | 在启动探针阈值内 | 日志时间 |
| 预热 | 首请求成功 | curl 状态码 |
| 就绪 | 预热后加入端点 | endpointslices |

## 8.7  弹性伸缩
HPA 按引擎上报的运行请求数伸缩，扩容快、缩容慢（稳定窗口 300 秒）并配合 preStop 排空；KEDA 按队列深度伸缩。缩容期间存量连接依靠 terminationGracePeriodSeconds 保持到结束。
kubectl apply -f - <<EOF
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
name: model-a
namespace: inference-a
spec:
scaleTargetRef:
apiVersion: apps/v1
kind: Deployment
name: model-a
minReplicas: 4
maxReplicas: 32
metrics:
- type: Pods
pods:
metric:
name: engine_running_requests
target:
type: AverageValue
averageValue: "32"
behavior:
scaleUp:
stabilizationWindowSeconds: 0
policies:
- type: Pods
value: 4
periodSeconds: 60
scaleDown:
stabilizationWindowSeconds: 300
policies:
- type: Pods
value: 2
periodSeconds: 60
EOF
kubectl -n inference-a get hpa model-a --watch
*表 56  弹性配置检查*
| 检查项 | 通过标准 | 证据 |
| --- | --- | --- |
| 指标 | 引擎指标可采集 | Prometheus |
| 扩容 | 压力下 1 分钟内扩容 | hpa 事件 |
| 缩容 | 5 分钟后缓慢缩容 | hpa 事件 |
| 排空 | 缩容期间无 5xx | 网关指标 |

## 8.8  接入验收
*表 57  接入验收清单*
| 验收项 | 通过标准 | 证据 |
| --- | --- | --- |
| Pod | Running 且就绪 | kubectl get pods |
| 端点 | 端点与就绪一致 | endpointslices |
| 流式 | SSE 持续 10 分钟不断 | curl |
| PD | KV 走 net1 | 接口计数 |
| 弹性 | HPA 可触发 | hpa 状态 |

# 9  实施步骤四：灰度、扩容与回滚
## 9.1  灰度发布
灰度通过 HTTPRoute 的规则顺序与权重分流：同一 HTTPRoute 内先写请求头规则（命中 x-canary 的测试流量进入金丝雀），再写权重规则按 5% → 25% → 50% → 100% 逐步放量。规则必须放在同一 HTTPRoute 内，因为多条 HTTPRoute 挂到同一监听器时先匹配更早创建的资源。每一步观察首 token 时延、错误率与连接数。
# 灰度路由：规则 0 按请求头进入金丝雀，规则 1 按权重分流
kubectl apply -f - <<EOF
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
name: model-a
namespace: inference-a
spec:
parentRefs:
- name: inference-gw
namespace: inference-system
sectionName: https
hostnames:
- <API_DOMAIN>
rules:
- matches:
- path:
type: PathPrefix
value: /v1/models/a
headers:
- type: Exact
name: x-canary
value: "true"
backendRefs:
- name: model-a-canary
port: 8000
- matches:
- path:
type: PathPrefix
value: /v1/models/a
backendRefs:
- name: model-a
port: 8000
weight: 95
- name: model-a-canary
port: 8000
weight: 5
EOF
# 放量：调整规则 1 的权重（95/5 → 75/25 → 50/50 → 0/100）
kubectl -n inference-a patch httproute model-a --type=json \
- p='[{"op":"replace","path":"/spec/rules/1/backendRefs/0/weight","value":75},
{"op":"replace","path":"/spec/rules/1/backendRefs/1/weight","value":25}]'
kubectl -n inference-a get httproute model-a -o jsonpath="{.spec.rules[*].backendRefs[*].weight}"
*表 58  灰度观察指标*
| 指标 | 观察口径 | 回退阈值（示例） |
| --- | --- | --- |
| 错误率 | 金丝雀 5xx 比例 | 高于稳定版 1 个百分点 |
| 首 token 时延 | p95 / p99 | 高于稳定版 10% |
| 吞吐 | token/s | 低于稳定版 10% |
| 连接 | 新建与并发 | 无异常增长 |
| 引擎 | 运行请求与队列 | 队列持续增长 |

## 9.2  扩容
扩容分三层：副本（HPA）、节点池（Cluster Autoscaler 或 Karpenter）、网关（Gateway 副本与 LB 带宽）。扩容前确认 conntrack、端口范围与 LB 规格仍有余量。
*表 59  扩容层次与检查*
| 层次 | 手段 | 检查项 |
| --- | --- | --- |
| 副本 | HPA / KEDA | 指标、最大副本、镜像拉取速度 |
| 节点 | Cluster Autoscaler / Karpenter | 节点池上限、net1 地址池余量 |
| 网关 | Gateway 副本数、LB 规格 | 连接数、带宽 |
| KV | Prefill/Decode 比例 | KV 带宽与时延 |

# 查看网关代理副本与节点池
kubectl -n envoy-gateway-system get deploy
kubectl get nodes -l node.kubernetes.io/role=gpu-general
# 查看连接跟踪使用率
sysctl net.netfilter.nf_conntrack_count net.netfilter.nf_conntrack_max
## 9.3  变更窗口与顺序
入口变更（Gateway、Route、证书）与节点变更（内核参数、网卡）分开窗口执行；变更前备份资源清单，变更后立即做入口验收。
*表 60  变更类型与窗口*
| 变更 | 影响 | 窗口 | 顺序 |
| --- | --- | --- | --- |
| HTTPRoute | 路由 | 低峰 | 先加后删 |
| Gateway | 入口 | 低峰 | 先新后旧 |
| 证书 | TLS | 任意 | 先更新 Secret |
| 内核参数 | 节点 | 低峰 | 逐节点 |
| net1 NAD | KV | 低峰 | 滚动 |
| 镜像 | 引擎 | 低峰 | 灰度 |

## 9.4  回滚
回滚以资源为单位：Deployment 回滚到上一 Revision；HTTPRoute 恢复备份清单；Gateway 回退到上一版本控制器；节点参数回滚到备份文件。回滚后执行入口验收。
# Deployment 回滚
kubectl -n inference-a rollout history deployment/model-a
kubectl -n inference-a rollout undo deployment/model-a --to-revision=<REVISION>
kubectl -n inference-a rollout status deployment/model-a
# HTTPRoute 回滚（恢复备份清单）
kubectl -n inference-a apply -f <ROUTE_BACKUP_FILE>
# 变更前备份示例
kubectl -n inference-a get httproute model-a -o yaml > <ROUTE_BACKUP_FILE>
*表 61  回滚检查*
| 对象 | 回滚方式 | 验证 |
| --- | --- | --- |
| Deployment | rollout undo | 镜像摘要与就绪 |
| HTTPRoute | apply 备份 | 路由命中稳定版 |
| Gateway | 回退控制器/清单 | Gateway Programmed |
| 内核 | 恢复 sysctl 备份 | sysctl 输出 |

## 9.5  变更验收
*表 62  变更验收清单*
| 验收项 | 通过标准 | 证据 |
| --- | --- | --- |
| 入口 | HTTPS 200 | curl |
| 路由 | 稳定版 100% | 权重检查 |
| 流式 | 无中断 | curl |
| 弹性 | HPA 正常 | hpa |

# 10  验证、压测与演练
## 10.1  验证矩阵
验证分为功能、性能、弹性和故障四类，每类都保留命令与输出。本文所有数值均为待实测项，表中阈值仅为示例。
*表 63  验证矩阵*
| 类别 | 项目 | 方法 | 通过标准（示例） |
| --- | --- | --- | --- |
| 功能 | 入口连通 | curl | 200 |
| 功能 | 路由与灰度 | 多次请求统计 | 比例符合 |
| 功能 | 流式 | 长 SSE | 无中断 |
| 性能 | 首 token 时延 | 压测 | p95 达标 |
| 性能 | 并发连接 | 压测 | 无丢弃 |
| 弹性 | 扩容 | 施压 | 按期扩容 |
| 故障 | Gateway 重启 | 删除 Pod | 新请求正常 |
| 故障 | net1 异常 | netem | 告警触发 |

## 10.2  入口连通与 TLS
# 逐跳连通
curl -sS -o /dev/null -w "lb: %{http_code}\n" http://10.10.10.200 -H "Host: <API_DOMAIN>"
curl -sS -o /dev/null -w "tls: %{http_code} verify=%{ssl_verify_result}\n" https://<API_DOMAIN>/v1/models/a/health
# 证书链与到期日
openssl s_client -connect 10.10.10.200:443 -servername <API_DOMAIN> </dev/null 2>/dev/null \
| openssl x509 -noout -subject -issuer -dates

# HTTP 版本与流式头
curl -sS -D - -o /dev/null https://<API_DOMAIN>/v1/models/a/health
*表 64  入口验证记录*
| 项目 | 命令 | 预期 |
| --- | --- | --- |
| VIP | curl 80 | 301/200 |
| TLS | curl 443 | 200，verify=0 |
| 证书 | openssl | 未过期 |
| 响应头 | curl -D - | 含网关头 |

## 10.3  流式与长连接压测
压测工具需支持流式与长超时：wrk 自定义 Lua、vegeta 或引擎自带 benchmark 工具。压测期间同时观察网关连接数、conntrack、引擎队列与首 token 时延。
# wrk Lua（stream.lua）：长连接流式请求
cat > stream.lua <<'LUA'
wrk.headers["Content-Type"] = "application/json"
wrk.headers["Authorization"] = "Bearer <TOKEN>"
local body = '{"model":"a","stream":true,"max_tokens":128,"messages":[{"role":"user","content":"<PROMPT>"}]}'
function request()
return wrk.format("POST", "/v1/models/a/chat", nil, body)
end
function done(summary, latency, requests)
io.write("requests ", summary.requests, " timeouts ", summary.timeout,
" status ", summary.status, " non2xx ", (summary.errors and summary.errors.non2xx) or 0, "\n")
end
LUA
wrk -t8 -c400 -d300s --timeout 3600s -s stream.lua https://<API_DOMAIN>
# vegeta（非流式对照）
echo "GET https://<API_DOMAIN>/v1/models/a/health" | vegeta attack -duration=5m -rate=200 -timeout=3600s | vegeta report
# 压测期间的连接观察
ss -s
ss -tn state established '( sport = :443 )' | wc -l
sysctl net.netfilter.nf_conntrack_count
*表 65  压测记录模板*
| 场景 | 并发 | 时长 | 观察指标 | 结果 |
| --- | --- | --- | --- | --- |
| 流式长连接 | 400 | 300s | 断流数、p95 首token | 待实测 |
| 突发新建 | 1000 | 60s | SYN 丢弃、错误率 | 待实测 |
| 长输出 | 100 | 600s | 超时数 | 待实测 |
| 混合读写 | 200 | 300s | 吞吐 | 待实测 |

## 10.4  KV 传输验证
KV 传输验证分两步：先用 iperf3 或 ib_write_bw 验证 net1 的带宽与时延，再通过引擎日志与接口计数确认 KV 实际走 net1。
# TCP 模式：Decode 端监听 net1 地址，Prefill 端打流
kubectl -n inference-a exec <DECODE_POD> -- iperf3 -s -p <KV_PORT> -B 10.10.40.101
kubectl -n inference-a exec <PREFILL_POD> -- iperf3 -c 10.10.40.101 -p <KV_PORT> -t 30 -P 4
# RDMA 模式：两端指定设备（GID 索引以环境为准）
kubectl -n inference-a exec <DECODE_POD> -- ib_write_bw -d <RDMA_DEV> -x <GID_INDEX> -R
kubectl -n inference-a exec <PREFILL_POD> -- ib_write_bw -d <RDMA_DEV> -x <GID_INDEX> -R 10.10.40.101
# 接口计数（压测前后对比）
kubectl -n inference-a exec <PREFILL_POD> -- cat /sys/class/net/net1/statistics/tx_bytes
*表 66  KV 验证记录*
| 模式 | 工具 | 指标 | 结果 |
| --- | --- | --- | --- |
| TCP | iperf3 -P 4 | 带宽、重传 | 待实测 |
| RDMA | ib_write_bw | 带宽、时延 | 待实测 |
| 接口 | tx_bytes 差值 | KV 走 net1 | 待实测 |
| 引擎 | 日志 | 无 KV 超时 | 待实测 |

## 10.5  故障演练
故障演练在隔离环境或低峰进行，每次只注入一个故障，观察告警、恢复时间与存量连接。
*表 67  故障演练场景*
| 场景 | 注入方式 | 观察点 | 预期 |
| --- | --- | --- | --- |
| Gateway 重启 | kubectl delete pod | 新请求错误率 | 秒级恢复 |
| 网关节点宕机 | 封节点网络 | LB 健康检查切换 | VIP 漂移 |
| net1 时延 | tc netem delay | KV 时延告警 | 首 token 升高 |
| net1 丢包 | tc netem loss | KV 重传 | 告警 |
| conntrack 压满 | 临时调低上限 | 丢弃与告警 | 告警 |
| DNS 故障 | 缩容 CoreDNS | 解析失败 | NodeLocal 缓存兜底 |
| 证书过期 | 替换为临期证书 | TLS 失败 | 告警 |

# 在 Pod 网络命名空间注入时延与丢包（示例）
kubectl -n inference-a exec <PREFILL_POD> -- tc qdisc add dev net1 root netem delay 50ms loss 1%
kubectl -n inference-a exec <PREFILL_POD> -- tc qdisc show dev net1
kubectl -n inference-a exec <PREFILL_POD> -- tc qdisc del dev net1 root
# 触发 Gateway 代理重启并观察（代理 Pod 部署在 Gateway 所在命名空间）
kubectl -n inference-system delete pod -l gateway.envoyproxy.io/owning-gateway-name=inference-gw
for i in $(seq 1 30); do curl -sS -o /dev/null -w "%{http_code}\n" https://<API_DOMAIN>/v1/models/a/health; sleep 1; done
## 10.6  结果记录
*表 68  验证结果记录模板*
| 项目 | 环境 | 日期 | 结果 | 证据链接 |
| --- | --- | --- | --- | --- |
| 入口连通 | 待填 | 待填 | 待实测 | 待填 |
| 流式压测 | 待填 | 待填 | 待实测 | 待填 |
| KV 验证 | 待填 | 待填 | 待实测 | 待填 |
| 故障演练 | 待填 | 待填 | 待实测 | 待填 |

# 11  监控告警与日常运维
## 11.1  监控指标
监控覆盖四层：客户端体验（首 token、错误率）、入口（Gateway 连接与状态码）、内核（conntrack、端口）、引擎（运行请求与队列）。指标名以实际控制器与引擎版本为准。
*表 69  监控指标清单*
| 层 | 指标 | 来源 | 关注点 |
| --- | --- | --- | --- |
| 体验 | 首 token 时延 p95/p99 | 引擎 | 时延 |
| 体验 | 端到端时延 | 引擎 | 长尾 |
| 入口 | 请求率与状态码 | Gateway | 5xx 比例 |
| 入口 | 活动连接数 | Gateway / ss | 连接上限 |
| 内核 | conntrack 使用率 | node_exporter | 接近上限 |
| 内核 | 临时端口 | ss -s | 耗尽 |
| 引擎 | 运行请求 / 队列 | 引擎 | 饱和 |
| 弹性 | 副本数 | kube-state-metrics | 扩容上限 |

## 11.2  PromQL 示例
# 5xx 比例（NGINX Ingress 示例）
sum(rate(nginx_ingress_controller_requests{status=~"5.."}[5m]))
/ sum(rate(nginx_ingress_controller_requests[5m]))
# 首 token 时延 p95（引擎示例，指标名以引擎版本为准）
histogram_quantile(0.95,
sum by (le) (rate(engine_time_to_first_token_seconds_bucket[5m])))
# conntrack 使用率
node_nf_conntrack_entries / node_nf_conntrack_entries_limit
# HPA 是否顶到上限
kube_horizontalpodautoscaler_status_current_replicas
/ kube_horizontalpodautoscaler_spec_max_replicas
# 证书剩余天数
(cert_manager_certificate_expiration_timestamp_seconds - time()) / 86400
*表 70  PromQL 用途*
| 表达式 | 用途 | 告警建议 |
| --- | --- | --- |
| 5xx 比例 | 入口错误 | > 1% |
| 首 token p95 | 体验 | > 目标 |
| conntrack 使用率 | 内核 | > 80% |
| HPA 上限 | 容量 | 持续 = 1 |
| 证书剩余天数 | TLS | < 14 天 |

## 11.3  告警规则
告警分级：P1 为入口不可用，P2 为时延或错误率升高，P3 为容量接近上限。每条告警附带 Runbook 链接。
groups:
- name: inference-network
rules:
- alert: InferenceHighErrorRate
expr: |
sum(rate(nginx_ingress_controller_requests{status=~"5.."}[5m]))
/ sum(rate(nginx_ingress_controller_requests[5m])) > 0.01
for: 3m
labels: {severity: P2}
annotations: {summary: "推理入口 5xx 比例超过 1%"}
- alert: ConntrackNearLimit
expr: node_nf_conntrack_entries / node_nf_conntrack_entries_limit > 0.8
for: 5m
labels: {severity: P3}
annotations: {summary: "conntrack 使用率超过 80%"}
- alert: InferenceCertExpiring
expr: (cert_manager_certificate_expiration_timestamp_seconds - time()) / 86400 < 14
for: 1h
labels: {severity: P2}
annotations: {summary: "推理入口证书 14 天内到期"}
*表 71  告警清单*
| 告警 | 级别 | 处置 |
| --- | --- | --- |
| InferenceHighErrorRate | P2 | 检查引擎与网关日志 |
| ConntrackNearLimit | P3 | 提高上限或扩容网关 |
| InferenceCertExpiring | P2 | 续期并更新 Secret |
| Gateway 不可用 | P1 | 切换节点或回滚 |
| 首 token p95 升高 | P2 | 检查 KV 与队列 |

## 11.4  日常巡检
*表 72  巡检项*
| 周期 | 项目 | 命令/入口 |
| --- | --- | --- |
| 每日 | Gateway 与 Route 状态 | kubectl get gateway,httproute -A |
| 每日 | Pod 与端点 | kubectl get pods,endpointslices -A |
| 每周 | conntrack 与端口 | sysctl / ss -s |
| 每周 | 证书有效期 | openssl |
| 每月 | 压测回归 | wrk |
| 每月 | 回滚演练 | 9.4 |

## 11.5  排障
排障按链路顺序：客户端 → DNS → LB → Gateway → Route → Service → 引擎，先用 curl 定位失败跳，再看该跳日志与内核计数。
# Gateway 与 Route 状态
kubectl -n inference-system describe gateway inference-gw
kubectl -n inference-a describe httproute model-a
# 内核连接
sysctl net.netfilter.nf_conntrack_count net.netfilter.nf_conntrack_max
conntrack -S | head
dmesg | grep -i conntrack | tail -5
# 节点上 443 的连接数
ss -tn state established '( sport = :443 )' | wc -l
# 流式断流定位：观察哪一跳先关闭
curl -v -N --no-buffer --max-time 900 https://<API_DOMAIN>/v1/models/a/chat \
- H "Authorization: Bearer <TOKEN>" -H "Content-Type: application/json" \
- d '{"model":"a","stream":true,"messages":[{"role":"user","content":"<PROMPT>"}]}' 2>&1 | grep -E "Empty reply|closed|timed out|HTTP/"
*表 73  排障速查表*
| 现象 | 首选检查 | 下一步 |
| --- | --- | --- |
| 固定时间断流 | 各跳超时 | 调整为递增 |
| 502/503 | 端点与就绪 | 检查启动探针 |
| 客户端 IP 丢失 | externalTrafficPolicy | 改为 Local |
| 连接被丢弃 | conntrack 计数 | 提高上限 |
| 新建连接慢 | somaxconn / backlog | 调大并复测 |
| DNS 慢 | ndots 与 CoreDNS | NodeLocal / ndots=1 |
| KV 超时 | net1 与 RDMA 状态 | ib_write_bw / iperf3 |

## 11.6  容量与成本
按月复盘连接数、带宽与网关节点规格：连接接近上限时优先扩网关节点与调 conntrack，带宽接近上限时评估网卡与 LB 规格，空闲时缩容通用 GPU 池。
*表 74  容量复盘项*
| 项目 | 口径 | 动作 |
| --- | --- | --- |
| 连接 | 峰值 / conntrack 上限 | 扩容或调参 |
| 带宽 | 峰值 / 网卡能力 | 升级链路 |
| 网关节点 | CPU 与句柄 | 扩副本 |
| GPU 池 | 利用率 | 扩缩节点池 |

# 12  安全、多租户与合规
## 12.1  隔离模型
推理集群的隔离以命名空间为租户边界：Gateway 只接受指定命名空间的 HTTPRoute，NetworkPolicy 限制只有网关与监控可以访问推理 Pod，KV 网络按命名空间划分 NAD 与地址段。
*表 75  隔离模型*
| 层 | 手段 | 覆盖范围 |
| --- | --- | --- |
| Kubernetes | 命名空间、RBAC、ResourceQuota | 租户资源 |
| 入口 | Gateway allowedRoutes、HTTPRoute 匹配 | 南北向 |
| 网络 | NetworkPolicy | net0 |
| KV | NAD 与地址段按租户划分 | net1 |
| 身份 | ServiceAccount、Secret、API Key | 凭据 |

## 12.2  准入策略
通过准入策略强制推理 Pod 使用平台 NAD、禁止 hostNetwork 与特权容器、限制 LoadBalancer Service 只能由平台创建，防止绕过入口与网络规划。
*表 76  准入策略清单*
| 策略 | 规则 | 目的 |
| --- | --- | --- |
| 禁止 hostNetwork | 推理 Pod 不得 hostNetwork | 避免绕过 CNI |
| 禁止特权 | 不允许 privileged | 最小权限 |
| Service 类型白名单 | 租户只能创建 ClusterIP | 统一入口 |
| NAD 白名单 | 只能引用平台 NAD | KV 网络可控 |
| 网关命名空间 | Gateway 只在 inference-system | 避免私开入口 |

## 12.3  密钥与凭据
TLS 私钥与 API Key 只存在 Secret 中，Gateway 通过 certificateRefs 引用；推理 Pod 不挂载入口私钥；日志与压测脚本中不得出现 Token 明文。
*表 77  凭据管理*
| 凭据 | 存放 | 访问者 | 轮换 |
| --- | --- | --- | --- |
| 入口 TLS 私钥 | Secret（tls） | Gateway 控制器 | 自动或定期 |
| API Key | Secret 或外部鉴权 | 推理 Pod / 网关 | 定期 |
| 镜像仓库凭据 | Secret（dockerconfigjson） | kubelet | 定期 |
| KV 认证 | 引擎配置（按实现） | 引擎 | 按实现 |

## 12.4  审计与留痕
Gateway、HTTPRoute、Service、NAD 与内核参数的变更保留审计记录；压测与演练的命令输出作为证据归档。保留期按组织合规要求执行。
*表 78  审计记录要求*
| 对象 | 记录内容 | 保留 |
| --- | --- | --- |
| Gateway / HTTPRoute | 变更前后清单 | 按合规 |
| Service | 类型与会话保持变更 | 按合规 |
| NAD / 内核参数 | 变更前后 | 按合规 |
| 演练 | 命令与输出 | 按合规 |

## 12.5  出站与合规
推理 Pod 的出站默认拒绝，只放行 DNS、apiserver、镜像仓库与模型存储；需要外部调用的模型单独申请出站策略并固定出口 IP，满足数据合规要求。
*表 79  出站策略*
| 目的 | 是否放行 | 说明 |
| --- | --- | --- |
| 集群 DNS | 放行 | 解析 |
| apiserver | 按需 | 控制器类 Pod |
| 镜像仓库 / 模型存储 | 放行 | 拉取 |
| 互联网 | 默认拒绝 | 单独审批 |
| 其他租户 | 拒绝 | 隔离 |

## 12.6  安全验收
*表 80  安全验收清单*
| 验收项 | 通过标准 |
| --- | --- |
| NetworkPolicy | 默认拒绝生效 |
| 准入 | 违规 Pod / Service 被拒绝 |
| 凭据 | 无明文，Secret 引用正确 |
| Gateway | allowedRoutes 限定租户 |
| 出站 | 互联网不可达 |

# 13  风险、预案与演进
## 13.1  风险登记
*表 81  风险登记表*
| 风险 | 影响 | 概率 | 应对 |
| --- | --- | --- | --- |
| 超时链不递增 | 流式固定时间断流 | 高 | 逐跳核对并关闭缓冲 |
| conntrack 表满 | 新连接被丢弃 | 中 | 按估算调参并告警 |
| Gateway 版本升级 | 策略资源不兼容 | 中 | 先在测试集群验证 |
| externalTrafficPolicy 取舍 | 客户端 IP 丢失或跨节点 | 中 | 按场景选择 Local |
| net1 默认路由漂移 | Pod 无法访问 apiserver | 低 | NAD 不设默认路由 |
| 证书过期 | 入口不可用 | 低 | 自动续期与告警 |
| KV 带宽不足 | 首 token 时延升高 | 中 | 独立 net1 与压测 |

## 13.2  故障预案
*表 82  故障预案*
| 场景 | 处置 | 恢复目标 |
| --- | --- | --- |
| 入口不可用 | 检查 Gateway 状态、切换网关节点 | 15 分钟 |
| 流式断流 | 核对超时链与缓冲 | 30 分钟 |
| 连接丢弃 | 提高 conntrack 上限、扩容网关 | 30 分钟 |
| net1 异常 | 切换链路或回退 TCP 模式 | 按预案 |
| 证书异常 | 续期并更新 Secret | 30 分钟 |
| DNS 故障 | 恢复 CoreDNS，依赖 NodeLocal 缓存 | 30 分钟 |

## 13.3  排障速查
*表 83  排障速查表*
| 现象 | 首选命令 | 下一步 |
| --- | --- | --- |
| 入口 502 | kubectl describe gateway | 检查端点与就绪 |
| 固定时间断流 | curl -v 计时 | 核对各跳超时 |
| 连接重置 | conntrack -S | 提高上限 |
| 客户端 IP 错误 | kubectl get svc | 调整 externalTrafficPolicy |
| KV 超时 | ib_write_bw / iperf3 | 检查 net1 |
| 解析慢 | nslookup | ndots 与 NodeLocal |

## 13.4  演进路线
*表 84  演进路线*
| 阶段 | 内容 | 前提 |
| --- | --- | --- |
| 近期 | 基线稳定、监控与告警完善 | 首轮验证通过 |
| 中期 | 推理扩展（InferencePool）承接 PD 路由 | 控制器支持 |
| 远期 | 多集群入口与全局负载均衡 | 需求明确 |

# 14  附录
## 14.1  术语表
*表 85  术语表*
| 术语 | 说明 |
| --- | --- |
| Gateway API | Kubernetes 入口路由标准（GatewayClass/Gateway/HTTPRoute） |
| Ingress | 传统入口资源（注解扩展） |
| L4 LB | 四层负载均衡 |
| SSE | 服务器发送事件（流式输出） |
| PD 分离 | Prefill 与 Decode 拆分部署 |
| KV 传输 | Prefill 到 Decode 的 KV 缓存传递 |
| Multus / NAD | 多网络插件与网络附加定义 |
| conntrack | 内核连接跟踪 |

## 14.2  端口清单
*表 86  端口清单（示例）*
| 用途 | 端口 | 方向 |
| --- | --- | --- |
| HTTPS | 443/tcp | 客户端到 Gateway |
| HTTP | 80/tcp | 客户端到 Gateway（重定向） |
| 推理引擎 | 8000/tcp | Gateway 到引擎 |
| KV 传输 | <KV_PORT>/tcp 或 RDMA | Prefill 到 Decode |
| 指标 | 9090/tcp（示例） | 监控到网关/引擎 |
| DNS | 53/udp, tcp | Pod 到 CoreDNS |
| MetalLB | 7946/tcp | 节点间成员发现 |

## 14.3  检查清单
*表 87  上线检查清单*
| 阶段 | 检查项 | 证据 |
| --- | --- | --- |
| 准备 | 节点、内核、DNS/证书、配额 | 6.x 记录 |
| 部署 | Gateway、LB、Route、Service | 7.x 记录 |
| 接入 | Deployment、net1、PD、弹性 | 8.x 记录 |
| 变更 | 灰度、扩容、回滚 | 9.x 记录 |
| 验证 | 连通、压测、KV、演练 | 10.x 记录 |
| 运维 | 监控、告警、巡检、排障 | 11.x 记录 |

## 14.4  撰写与评审指引
本系列文档的章节结构固定为：元信息、摘要、背景与需求、总体架构、详细设计、组件配置、实施步骤、灰度回滚、验证演练、监控运维、安全合规、风险演进、附录。评审时按“结论是否可验证、步骤是否可执行、风险是否闭合”三项逐章核对；实测数据由使用团队补充后签收。
*表 88  本系列三份文档的分工*
| 文档 | 网络重点 | 主要流量 |
| --- | --- | --- |
| 预训练集群网络 | RDMA 参数同步、无损网络、拓扑调度 | 东西向集合通信 |
| 训练集群网络 | 存储接入、数据与检查点、隔离 | 南北向存储 |
| 推理集群网络 | 入口网关、负载均衡、长连接与 KV 传输 | 南北向请求 |
