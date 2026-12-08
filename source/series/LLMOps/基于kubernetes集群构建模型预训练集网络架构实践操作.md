---
title: "基于 Kubernetes 集群构建模型预训练集网络架构实践操作"
date: 2026-12-08 16:49:32
categories:
  - LLMOps
tags:
  - Kubernetes
  - 预训练
  - 网络架构
  - LLMOps
  - GPU
order: 2
---


# 0  文档元信息
## 0.1  文档控制与适用范围
本文面向 AI 平台工程师、网络工程师、训练框架研发与 SRE，给出在 Kubernetes 集群上构建模型预训练集群网络的架构与步骤级实践。本文所述“预训练集网络”指承载大规模预训练任务的 GPU 集群网络：以 RDMA 承载参数同步，以 Multus 提供 Pod 多网络，以 Spine-Leaf 无损以太网或 InfiniBand 提供高带宽低时延的物理底座。内容覆盖需求与约束、总体架构、网络设计、组件配置、实施命令、验证压测、监控告警与故障处置。文档用于建立可评审、可执行的基线，不替代目标版本官方文档和组织变更流程。
*表 1  文档控制信息*
| 项目 | 内容 | 责任/状态 |
| --- | --- | --- |
| 文档版本 | V1.0 | 技术基线 |
| 集群基线 | Kubernetes 1.28+，容器运行时与主 CNI 按组织标准 | 小版本差异投产前核对 |
| 网络方案 | Multus 多网络 + host-device 或 SR-IOV 承载 RDMA；主网络保留 Calico/Cilium | 二选一，按硬件能力确定 |
| 物理网络 | Spine-Leaf；RoCEv2 无损以太网或 InfiniBand | 两者不混用同一计算平面 |
| 驱动与组件 | NVIDIA GPU 驱动、OFED 或 inbox 驱动、Network Operator、设备插件 | 版本需与内核和 GPU 型号匹配 |
| Owner / 评审人 | 待登记 | 由使用团队补齐 |
| 密级 / 生效范围 | 待登记 | 不得公开分发真实网段、设备名与集群地址 |
| 实测状态 | 未在真实集群执行带宽、NCCL 与故障演练 | 上线前完成隔离验证 |

## 0.2  版本基线与兼容性
预训练集群网络由四层叠加而成：物理网络（交换机、光模块、线缆）、节点网络（网卡、驱动、RDMA 设备）、Kubernetes 网络（CNI、Multus、NetworkAttachmentDefinition）以及训练侧网络（NCCL、套接字接口选择、拓扑约束）。任何一层版本变化都可能改变带宽与时延表现，必须以整体基线管理并记录快照。
RDMA 承载有 InfiniBand 与 RoCEv2 两条路线。InfiniBand 原生无损，运维重点在子网管理器与端口速率；RoCEv2 依赖以太网的无损队列（PFC、ECN、ETS），运维重点在交换机与网卡队列的一致性。两者在 Pod 内的呈现方式相同：通过 host-device 或 SR-IOV 把设备或虚拟功能交给容器，由 NCCL 直接使用。
*表 2  环境快照记录模板*
| 类别 | 必须记录的内容 | 验收证据 |
| --- | --- | --- |
| 物理网络 | 交换机型号与固件、端口速率、光模块、拓扑与 Rail 对应关系 | 拓扑图与端口表 |
| 节点硬件 | 服务器型号、GPU 型号与数量、网卡型号与数量、PCIe 拓扑 | lspci 与 BMC 清单 |
| 驱动与固件 | GPU 驱动、网卡固件、OFED 或 inbox 驱动版本 | nvidia-smi、ibv_devinfo 输出 |
| Kubernetes | 版本、运行时、主 CNI、Multus 版本、CRD | 版本输出与 Helm 记录 |
| 网络配置 | NAD 名称、设备名、VLAN/VNI、MTU、IP 网段 | 配置快照 |
| 训练组件 | NCCL 版本、框架版本、Operator 版本、镜像摘要 | 镜像摘要与 values |

## 0.3  使用约定与安全声明
- 示例命令使用 bash 与 kubectl；<大写占位符> 必须替换，不得原样执行。
- 示例网段使用 10.10.10.x（net0）与 10.10.20.x（RDMA）文档网段，生产环境不得照抄。
- 设备名（ib0、ens1f0、VF 编号）随硬件变化，必须以节点实际枚举为准。
- 交换机 PFC、ECN、MTU 与驱动升级属于高风险变更，须关联变更单并明确回滚步骤。
*表 3  变更记录*
| 版本 | 日期 | 变更说明 | 验证状态 |
| --- | --- | --- | --- |
| V1.0 | 2026-12-07 | 初始版本：需求、架构、网络设计、组件配置、实施步骤、验证、运维与故障处置 | 文档级评审；现场实测由使用团队完成后登记 |

# 1  摘要与核心结论
预训练的网络瓶颈主要来自参数同步：数据并行的 All-Reduce、张量并行的 All-to-All 与流水线并行的点对点传输。默认 Pod 网络走 VxLAN 或 IPIP 封装，无法提供 RDMA 所需的直达路径与巨页内存，因此预训练集群必须在 Pod 内额外挂载一张 RDMA 网卡，并让 NCCL 正确识别网卡与 GPU 的拓扑关系。本方案给出从物理拓扑到 Pod 注解的完整链路，并把每一步转化为可执行命令与验收检查点。
*表 4  核心结论*
| 主题 | 结论 | 必须形成的证据 |
| --- | --- | --- |
| 物理拓扑 | Spine-Leaf + Rail 对齐，计算/存储/管理三网隔离 | 拓扑图与端口对应表 |
| RDMA 路线 | RoCEv2 需 PFC/ECN/ETS 协同；InfiniBand 需 SM 与速率一致 | 交换机与网卡配置快照 |
| Pod 网络 | Multus 挂载第二网络，默认路由留在 net0 | NAD 与 Pod 注解 |
| 设备交付 | host-device 整卡直通或 SR-IOV VF + 设备插件 | 设备列表与资源分配 |
| 集合通信 | 显式指定 NCCL 网卡、HCA 与 GID 索引 | NCCL 日志与性能报告 |
| 拓扑调度 | 按拓扑域标签放置 rank，减少跨 Leaf 流量 | 节点标签与调度结果 |
| 可观测 | 带宽、丢包、PFC、NCCL 时延三类指标 | 告警规则与看板 |

## 1.1  非目标与边界
本方案不涉及训练算法与并行策略的选型，不设计跨集群联邦网络，也不替代数据中心网络的日常运维手册。存储网络只描述预训练场景下的接入方式与流量特征，详细存储方案另行成文。网络设备的具体配置命令以厂商文档为准，本文只给出关键字段与验证方法。
## 1.2  上线约束与风险总览
- 上线前必须在非生产集群完成带宽、NCCL 性能、节点故障与网卡故障四类验证。
- PFC 与 ECN 配置错误会导致吞吐骤降或拥塞扩散，变更须在隔离环境先行验证。
- RoCEv2 与 InfiniBand 不得在同一计算平面混用，扩容时必须沿用既定路线。
- 所有带宽与时延指标均为待实测项，本文默认值只是规划起点。
警告：若集群规模小于单机八卡且无跨节点并行需求，可暂不引入 RDMA 平面，以简化运维。
# 2  背景、现状与需求分析
## 2.1  业务背景
预训练任务通常由数十至数百个 GPU 节点组成一个作业，节点间以集合通信同步梯度或激活值。单次 All-Reduce 的数据量与参数量和并行度相关，千卡级作业的通信流量可达每秒数百 GB，毫秒级抖动也会被放大为整体训练时延。Kubernetes 提供统一的资源池与调度能力，但其默认网络不满足 RDMA 要求，这正是预训练集群网络需要专门设计的原因。
## 2.2  现状评估
*表 5  现状评估清单*
| 检查项 | 正常信号 | 风险信号 |
| --- | --- | --- |
| Pod 网络 | 主 CNI 稳定，MTU 与封装开销已评估 | MTU 不一致导致大包丢失 |
| RDMA 设备 | 节点可见 HCA，ibv_devinfo 状态为 PORT_ACTIVE | 设备缺失或端口 DOWN |
| 驱动 | GPU 驱动与 OFED/inbox 驱动版本匹配 | 驱动与内核不匹配，容器内不可见 |
| 交换机 | PFC/ECN 已按队列配置，端口无 CRC 错误 | PFC 风暴、丢弃计数增长 |
| Pod 接入 | Pod 内有 net1 且默认路由在 net0 | 默认路由漂移到 net1 |
| NCCL | NCCL 日志显示使用 IB/RoCE 与 GPUDirect | 回退到 Socket，带宽极低 |
| 调度 | rank 按拓扑域放置 | 随机分布，跨 Leaf 流量过大 |

## 2.3  需求清单
*表 6  功能与非功能需求*
| 编号 | 需求 | 验收标准 |
| --- | --- | --- |
| R1 | Pod 内可使用 RDMA 网卡 | ibv_devinfo 可见设备，端口 ACTIVE |
| R2 | 默认路由保持在 net0 | Pod 内 ip route 显示默认路由经 eth0 |
| R3 | NCCL 走 RDMA 与 GPUDirect | NCCL 日志含 NET/IB 与 GPU Direct RDMA |
| R4 | 设备可被 Kubernetes 调度 | rdma/hca 资源可请求并可分配 |
| R5 | rank 按拓扑域放置 | 同作业 rank 命中同一 Leaf |
| R6 | 无损网络 | PFC 与 ECN 计数合理，无持续丢包 |
| R7 | 三网隔离 | 计算/存储/管理流量互不影响 |
| R8 | 变更可回滚 | NAD、驱动、交换机配置可回退 |
| N1 | 节点间带宽 | 达到网卡标称的约定比例（待实测） |
| N2 | 集合通信时延 | NCCL 基准在目标内（待实测） |
| N3 | 可用性 | 单网卡或单链路故障不中断作业 |

## 2.4  约束与假设
- GPU 节点具备至少一张独立的 RDMA 网卡，且 PCIe 拓扑与 GPU 亲近。
- 交换机支持 RoCEv2 所需的 PFC、ECN 与 ETS，或已部署 InfiniBand 子网管理器。
- Kubernetes 已部署 Multus，主 CNI 不与第二网络争抢默认路由。
- 训练镜像内包含与驱动匹配的 NCCL 与框架版本。
## 2.5  网络技术选型对比
候选路线为 InfiniBand、RoCEv2 与普通以太网（TCP）。InfiniBand 性能与确定性最好，但成本与单一厂商依赖较高；RoCEv2 复用以太网生态，需要精细的无损配置；普通以太网无需额外配置，但无法满足千卡级参数同步的带宽与时延要求。综合成本、运维能力与供应链，本方案以 RoCEv2 为基线，并保留 InfiniBand 的接入方式说明。
*表 7  RDMA 路线对比*
| 维度 | InfiniBand | RoCEv2 | 普通以太网（TCP） |
| --- | --- | --- | --- |
| 带宽与时延 | 最高，时延最低 | 高，依赖无损配置 | 受限，时延抖动大 |
| 无损机制 | 链路层信用流控 | PFC + ECN + ETS | 依赖 TCP 重传 |
| 运维复杂度 | 中，需管理 SM | 高，交换机与网卡需协同 | 低 |
| 硬件成本 | 高 | 中，复用以太网交换机 | 低 |
| K8s 接入 | host-device / SR-IOV | host-device / SR-IOV | 默认 CNI |
| 适用规模 | 数百至数千 GPU | 数十至数千 GPU | 单机或小规模 |

# 3  总体架构与核心原理
## 3.1  系统架构
训练作业层、Kubernetes 网络层、GPU 节点层与物理网络层的关系如图 1 所示。
*图 1  预训练集群网络四层架构*
*表 8  核心组件职责*
| 组件 | 职责 | 运维关注点 |
| --- | --- | --- |
| Multus | 为 Pod 附加第二网络 | CRD 版本、委托 CNI 配置 |
| host-device / SR-IOV CNI | 把物理设备或 VF 移入 Pod | 设备名、VF 分配与回收 |
| Network Operator | 统一部署驱动、设备插件与 NAD | 版本与节点匹配 |
| 设备插件 | 把 rdma/hca 注册为可扩展资源 | 资源名与容量 |
| NCCL | 集合通信库，选择网卡与传输 | 环境变量与日志 |
| CoreDNS | 服务发现与域名解析 | ndots 与缓存 |
| NetworkPolicy | 限制 net0 的访问范围 | RDMA 流量不受其控制 |

## 3.2  网络分层与流量类型
计算、存储与管理三个平面的流量路径如图 2 所示。
*图 2  预训练集群三网平面与主要流量路径*
*表 9  流量类型与承载网络*
| 流量 | 方向 | 承载网络 | 特征 |
| --- | --- | --- | --- |
| 参数同步 | 东西向 | 计算平面（RDMA） | 周期性、大带宽、低时延 |
| 数据加载 | 南北向 | 存储平面 | 顺序读为主、突发 |
| 检查点 | 南北向 | 存储平面 | 周期性大文件写入 |
| 控制面 | 南北向 | 管理平面（net0） | 小流量、高频 |
| 日志与监控 | 南北向 | 管理平面（net0） | 持续、小包 |

## 3.3  Kubernetes 网络模型
Kubernetes 默认为每个 Pod 分配一个网络命名空间，由主 CNI 创建 eth0 并接入 Service 与 NetworkPolicy。Multus 在此基础上以“委托 CNI”方式按顺序调用多个 CNI 配置，第一个配置决定默认路由，后续配置只添加接口。因此 RDMA 网络必须放在第二位，并保持无默认路由。
Pod 内 eth0 与 net1 的关系及节点物理接口的对应关系如图 3 所示。
*图 3  Multus 多网络 Pod 部署拓扑*
*表 10  Kubernetes 网络对象*
| 对象 | 作用 | 关键配置 |
| --- | --- | --- |
| Multus CRD | 集群级，指定委托 CNI 与配置目录 | cniConfDir、binDir、kubeconfig |
| NetworkAttachmentDefinition | 命名空间或集群级，描述附加网络 | config（CNI JSON） |
| Pod 注解 | 声明要附加的 NAD | k8s.v1.cni.cncf.io/networks |
| NetworkStatus 注解 | Pod 创建后由 Multus 写入接口状态 | interfaces、default |
| ResourceQuota | 限制 rdma/hca 资源用量 | requests/limits |
| NetworkPolicy | 限制 eth0 流量 | 不影响 RDMA 设备 |

## 3.4  RDMA 与集合通信原理
NCCL 在启动时枚举可用的网卡与传输：Socket、IB（InfiniBand 或 RoCEv2）、CUDA（GPU 间 NVLink/PCIe）。它依据拓扑与带宽选择算法与协议，并优先使用 GPUDirect RDMA 让网卡直接访问 GPU 显存。要让 NCCL 做出正确选择，需通过环境变量限定网卡接口名、HCA 名称、GID 索引、流量类别与服务等级，避免误用管理网卡或回退到 Socket。
*表 11  常用 NCCL 环境变量*
| 变量 | 作用 | 示例取值 |
| --- | --- | --- |
| NCCL_SOCKET_IFNAME | 限制 Socket 使用的接口 | eth0 |
| NCCL_IB_HCA | 限定使用的 HCA | mlx5_1,mlx5_2 |
| NCCL_IB_GID_INDEX | RoCEv2 的 GID 索引 | 3（以网卡为准） |
| NCCL_IB_TC / NCCL_IB_SL | 流量类别与服务等级 | 与交换机队列一致 |
| NCCL_IB_QPS_PER_CONNECTION | 每连接的 QP 数 | 按带宽与规模调整 |
| NCCL_NET_GDR_LEVEL | GPUDirect RDMA 级别 | PHB 或 SYS |
| NCCL_DEBUG | 日志级别 | INFO（排障时） |

## 3.5  拓扑感知与调度
集合通信的性能与 rank 在物理拓扑中的分布强相关。同 Leaf 下的节点通信只需一跳，跨 Leaf 则经过 Spine。Kubernetes 通过拓扑分布约束与节点标签表达这一关系，调度器或作业启动器据此把同一作业的 rank 优先放在同一拓扑域。
*表 12  拓扑调度手段*
| 手段 | 机制 | 注意 |
| --- | --- | --- |
| 拓扑域标签 | 节点标记 topology.kubernetes.io/zone 与自定义 rail 标签 | 标签需与物理布线一致 |
| PodTopologySpread | 按拓扑键打散或聚集 | maxSkew 与 whenUnsatisfiable |
| 节点亲和 | 把作业限定在指定节点池 | 避免与在线业务混部 |
| 作业启动器 | Volcano/Kueue 的拓扑感知插件 | 以目标版本文档为准 |

## 3.6  地址与端口规划
*表 13  地址与端口规划模板*
| 项目 | 示例值 | 说明 |
| --- | --- | --- |
| Pod CIDR（net0） | 10.233.64.0/18 | 由主 CNI 分配 |
| Service CIDR | 10.233.0.0/18 | apiserver 参数 |
| RDMA 网段（net1） | 10.10.20.0/24（示例） | 每节点一个地址，静态或 IPAM |
| 管理网段 | 10.10.10.0/24（示例） | 节点 BMC 与带内 |
| MTU | 9000（示例） | Pod、网卡、交换机端口一致 |
| apiserver | 6443/tcp | kubelet 与控制面访问 |
| kubelet | 10250/tcp | 控制面到节点 |

# 4  网络架构设计
## 4.1  物理拓扑与 Rail 设计
物理拓扑采用两层 Spine-Leaf。每个 Leaf 下行连接一组 GPU 节点的同一编号网卡（一个 Rail），上行连接全部 Spine，使同一 Rail 内的通信在 Leaf 本地完成，跨 Rail 通信经 Spine 等价多路径转发。Leaf 与 Spine 的上联带宽比建议不低于收敛比要求，并在扩容时保持一致。
*表 14  物理拓扑设计要点*
| 项目 | 设计取值（示例） | 说明 |
| --- | --- | --- |
| 接入速率 | 400G（或 200G） | 按网卡与交换机能力 |
| Leaf 上联 | 8 × 400G 到 Spine | 收敛比按预算确定 |
| Rail 数 | 与每节点 RDMA 网卡数一致 | 常见 4 或 8 |
| 每 Rail 节点数 | Leaf 下行端口数 | 预留扩展端口 |
| 光模块 | 多模短距 / 单模长距 | 按机房距离 |
| 布线 | 按 Rail 编号固定端口 | 登记端口对应表 |

## 4.2  三网隔离与 VLAN/VNI 规划
计算、存储与管理三个平面在物理交换机上以独立端口与 VLAN 隔离；如需共用上行链路，则以 VNI 或 VRF 逻辑隔离，并在交换机为计算平面配置独立队列。Pod 内的 net1 只接入计算平面，存储流量可通过 net1 的第二个地址或独立 NAD 承载。
*表 15  VLAN/VNI 规划模板*
| 平面 | VLAN/VNI（示例） | 网段（示例） | 接入位置 |
| --- | --- | --- | --- |
| 计算 RDMA | 20 | 10.10.20.0/24 | 节点 ib0-ib3 / VF |
| 存储 | 30 | 10.10.30.0/24 | 节点存储网卡或 net1 |
| 带内管理 | 10 | 10.10.10.0/24 | 节点 bond0 / BMC |
| Pod 网络 | 由 CNI 决定 | 10.233.64.0/18 | 节点主网卡 |

## 4.3  IP 与 MTU 规划
RDMA 地址采用静态分配或主机本地 IPAM，确保 Pod 重建后地址稳定、可预测。MTU 必须端到端一致：Pod 接口、节点网卡、交换机端口、对端存储接口都使用同一值，否则 RoCEv2 大包会被丢弃或分片，带宽骤降。
*表 16  IP 与 MTU 规划*
| 项目 | 规则 | 检查方法 |
| --- | --- | --- |
| RDMA 地址 | 按节点编号分配，避开网关与保留地址 | ip addr show net1 |
| MTU | 全链路统一（示例 9000） | ip link show 与交换机端口配置 |
| 巨型帧路径 | 路径上所有跳点均需支持 | ping -M do -s 8972 |
| DNS | 训练 Pod 使用短域名或 hostAliases | nslookup |

## 4.4  无损网络：PFC、ETS 与 ECN
RoCEv2 依赖无损队列：PFC 在链路层对指定优先级施加反压，ETS 为其保留带宽，ECN 在交换机标记拥塞让发送端降速。三者必须协同：PFC 优先级与网卡 TC 一致，ECN 阈值与队列深度匹配，否则会出现 PFC 风暴或吞吐远低于预期。
*表 17  无损网络关键参数*
| 参数 | 作用 | 常见错误 |
| --- | --- | --- |
| PFC 优先级 | 对 RoCE 队列反压 | 优先级与 TC 不一致 |
| ETS 带宽 | 保证 RoCE 队列最小带宽 | 未预留导致与业务争抢 |
| ECN 最小/最大阈值 | 标记拥塞 | 阈值过高导致排队时延 |
| ECN 概率 | 标记概率 | 过高导致降速过快 |
| 网卡 TC/DSCP | RoCE 报文映射到队列 | DSCP 与交换机 ACL 不匹配 |

## 4.5  路由与 ECMP
三层 CLOS 依赖 ECMP 把跨 Leaf 流量分散到多条 Spine 链路。哈希键应包含五元组之外的更多字段，避免 NCCL 少量长连接集中到单条链路。链路故障时依赖 BGP 或静态等价路由收敛，收敛时间需在演练中测量。
*表 18  路由与 ECMP 要点*
| 项目 | 建议 | 验证 |
| --- | --- | --- |
| 哈希键 | 源/目的 IP、端口、协议，必要时加 RDMA 字段 | 交换机计数与链路分布 |
| 等价路径 | Spine 数量决定路径数 | 路由表与流量分布 |
| 收敛 | BGP 定时器按机房标准 | 链路断开演练 |
| 黑洞检测 | BFD 或快速检测 | 切换时间 |

## 4.6  多租户隔离
RDMA 流量绕过 iptables 与大多数 CNI 的策略执行点，NetworkPolicy 对 net1 无效。因此租户隔离必须依靠物理端口、VLAN/VNI 与设备分配：不同租户使用不同设备或 VF，并在交换机侧做 ACL。net0 仍按 NetworkPolicy 控制。
*表 19  隔离手段与适用范围*
| 手段 | 作用于 | 说明 |
| --- | --- | --- |
| NetworkPolicy | net0（eth0） | 限制 Pod 间与服务访问 |
| VLAN/VNI | net1 物理网络 | 租户或平面隔离 |
| SR-IOV VF | net1 设备 | 按 VF 分配给租户 |
| 交换机 ACL | RDMA 流量 | 基于 IP/端口限制 |
| RDMA 设备插件 | 资源配额 | 限制租户可用 HCA 数量 |

## 4.7  DNS 与服务发现
训练 Pod 启动时会并发解析大量服务名，CoreDNS 的搜索域与 ndots 配置会放大查询次数。建议在 Pod 中使用 FQDN 或 hostAliases 减少搜索，部署 NodeLocal DNSCache 降低集群核心 DNS 压力，并为 CoreDNS 设置资源与缓存。
*表 20  DNS 优化要点*
| 项目 | 建议 | 验证 |
| --- | --- | --- |
| ndots | 默认 5，按需调整 | resolv.conf |
| NodeLocal DNSCache | 节点级缓存 | 链路查询数 |
| CoreDNS 副本 | 按集群规模 | CPU 与 QPS |
| hostAliases | 为固定依赖添加静态解析 | getent hosts |

## 4.8  安全策略
net0 采用默认拒绝的 NetworkPolicy，仅放通 DNS、apiserver、监控与作业启动器所需端口。net1 不依赖 NetworkPolicy，须通过设备分配与交换机 ACL 控制。容器以非特权运行，设备访问通过设备插件与 CNI 完成，不授予 CAP_SYS_ADMIN。
*表 21  网络安全策略清单*
| 策略 | 对象 | 要求 |
| --- | --- | --- |
| 默认拒绝 | 训练命名空间 | 入站与出站均拒绝 |
| 放通 DNS | 所有 Pod | 53/udp 与 53/tcp |
| 放通 apiserver | Operator | 6443/tcp |
| 放通监控 | 监控命名空间 | 抓取端口 |
| 非特权 | 训练容器 | 无特权、无主机网络 |

# 5  组件部署与配置
## 5.1  组件清单
组件分为四组：网络插件（Multus、host-device 或 SR-IOV CNI）、驱动与设备（GPU 驱动、OFED 或 inbox 驱动、设备插件）、编排（Network Operator 或等价的 DaemonSet）、训练侧（NCCL 与框架）。各组版本必须与节点内核、GPU 型号匹配，并通过镜像摘要固定。
*表 22  组件清单*
| 组件 | 部署方式 | 职责 | 关键版本约束 |
| --- | --- | --- | --- |
| Multus | DaemonSet / Helm | 附加网络入口 | 与主 CNI 兼容 |
| host-device CNI | 二进制到 /opt/cni/bin | 整卡直通 | 内核与驱动匹配 |
| SR-IOV CNI | DaemonSet / Helm | VF 注入 | 网卡支持 SR-IOV |
| RDMA 设备插件 | DaemonSet | 注册 rdma/hca 资源 | 资源名与 NAD 一致 |
| Network Operator | Helm | 统一部署驱动与 NAD | 与 GPU Operator 兼容 |
| Node Feature Discovery | DaemonSet | 节点硬件标签 | 可选 |

## 5.2  Multus 配置
Multus 以 CRD 方式安装，配置中指定 CNI 配置目录、二进制目录与 kubeconfig。委托 CNI 的第一个配置决定默认路由，通常是主 CNI 的配置文件名。安装后需确认 Multus Pod 运行且 CRD 存在。
*表 23  Multus 关键配置*
| 配置项 | 示例值 | 说明 |
| --- | --- | --- |
| cniConfDir | /etc/cni/net.d | 主 CNI 与附加配置目录 |
| cniBinDir | /opt/cni/bin | CNI 二进制 |
| kubeconfig | /etc/kubernetes/kubelet.conf（示例） | 访问 apiserver |
| delegates | 主 CNI 配置名 | 决定 eth0 与默认路由 |
| logLevel | verbose（排障时） | 日志级别 |

## 5.3  RDMA CNI 选择
host-device 把整张物理网卡移入 Pod，独占带宽，配置简单；SR-IOV 把物理网卡虚拟为多个 VF，按需分配，适合多租户共享。预训练通常采用 host-device 整卡直通，以获得确定性能；多租户共享场景可用 SR-IOV。
*表 24  host-device 与 SR-IOV 对比*
| 维度 | host-device | SR-IOV |
| --- | --- | --- |
| 隔离 | 整卡独占 | VF 共享物理网卡 |
| 性能 | 最高 | 接近线速，受 PF 调度影响 |
| 配置 | 指定设备名 | 需 PF、VF 数量与资源名 |
| 适用 | 独占型预训练 | 多租户或弹性分配 |
| 回收 | Pod 删除后设备回到节点 | VF 释放并复位 |

## 5.4  Network Operator 配置
Network Operator 通过 NicClusterPolicy 声明驱动、设备插件、 secondary network 与 NAD 的部署。若已手动部署驱动与插件，应只开启需要的模块，避免重复部署导致设备被占用。
*表 25  NicClusterPolicy 常用字段*
| 字段 | 作用 | 注意 |
| --- | --- | --- |
| ofedDriver | 部署 OFED 驱动 | 与内核版本匹配 |
| rdmaSharedDevicePlugin | 注册 rdma/hca 资源 | 资源名与 Pod 请求一致 |
| secondaryNetwork | 部署 Multus、SR-IOV 与 CNI | 避免与已有部署重复 |
| deployCR | 是否自动创建 NAD | 按需 |

## 5.5  设备插件与资源
设备插件把 RDMA 设备暴露为扩展资源（如 rdma/hca_shared_devices_a）。Pod 通过 resources.requests 申请，设备插件把设备信息传递给 CNI。资源名、NAD 名称与 Pod 注解必须一致。
*表 26  设备插件配置要点*
| 项目 | 示例 | 说明 |
| --- | --- | --- |
| 资源名 | rdma/hca_shared_devices_a | 与 Pod 请求一致 |
| 设备列表 | ib0,ib1（示例） | 按节点实际设备 |
| NAD 名称 | rdma-net | 与 Pod 注解一致 |
| 每个 Pod 上限 | 1（整卡） | 避免超分 |

## 5.6  训练侧组件
训练镜像内应包含与驱动匹配的 NCCL、框架与 NCCL 测试工具。作业启动器负责创建带网络注解的 Pod，并把 rank 到节点的映射与拓扑域对齐。
*表 27  训练侧组件*
| 组件 | 职责 | 版本约束 |
| --- | --- | --- |
| NCCL | 集合通信 | 与 CUDA、驱动匹配 |
| NCCL tests | 性能验证 | 与 NCCL 同版本 |
| 框架 | Megatron-LM / PyTorch | 与镜像、CUDA 匹配 |
| 作业启动器 | JobSet / Volcano / Operator | 与 K8s 版本匹配 |

# 6  实施步骤一：集群前置准备
前置准备的目标是在部署任何 Kubernetes 网络组件之前，确认物理网络、节点硬件、驱动与内核满足 RDMA 要求。每一步都给出命令与通过标准，未通过不得进入下一步。
*表 28  前置准备步骤总览*
| 步骤 | 目标 | 产出 |
| --- | --- | --- |
| 6.1 | 硬件与固件检查 | 设备清单 |
| 6.2 | 内核与驱动检查 | 驱动版本记录 |
| 6.3 | 交换机侧配置 | PFC/ECN 配置快照 |
| 6.4 | 节点标签与拓扑登记 | 节点标签与拓扑表 |

## 6.1  硬件与固件检查
在每个 GPU 节点执行以下命令，确认 RDMA 设备可见、端口状态为 ACTIVE、固件版本一致。设备名与数量以实际硬件为准。
# 列出 IB/RoCE 设备与端口状态
ibstat
ibv_devinfo -v | grep -E "hca_id|port_lid|state|link_layer"
# 查看 PCIe 拓扑，确认网卡与 GPU 的亲和关系
nvidia-smi topo -m
lspci | grep -iE "mellanox|infiniband|ethernet"
# 查看网卡固件与驱动
ethtool -i <网卡名>
cat /sys/class/infiniband/<设备名>/fw_ver
*表 29  硬件检查验收*
| 检查项 | 通过标准 |
| --- | --- |
| 设备可见 | ibv_devinfo 列出全部 RDMA 设备 |
| 端口状态 | PORT_ACTIVE，link_layer 为 IB 或 Ethernet |
| 固件一致 | 同型号网卡固件版本一致 |
| PCIe 亲和 | 网卡与 GPU 同 NUMA 或直连 |
| 线缆与光模块 | 交换机端口 up，无告警 |

## 6.2  内核与驱动检查
确认 GPU 驱动、RDMA 驱动（OFED 或 inbox）与内核版本匹配；启用 IOMMU 与巨页（如需）；关闭网卡中断合并的自适应或按厂商建议固定。
# 驱动与内核版本
uname -r
nvidia-smi --query-gpu=driver_version --format=csv,noheader
modinfo mlx5_core | grep ^version
ofed_info -s 2>/dev/null || echo "inbox driver"
# IOMMU 与巨页
cat /proc/cmdline | grep -o "intel_iommu=on\|iommu=pt"
grep Huge /proc/meminfo
# 网卡队列与中断
ethtool -l <网卡名>
ethtool -c <网卡名>
*表 30  内核与驱动验收*
| 检查项 | 通过标准 |
| --- | --- |
| GPU 驱动 | nvidia-smi 正常输出 |
| RDMA 驱动 | modinfo 有版本，无报错 |
| IOMMU | 按组织标准开启或直通 |
| 巨页 | 数量满足作业请求 |
| 中断分布 | 中断分散到多 NUMA 节点 |

## 6.3  交换机侧配置
在 RoCEv2 场景下，交换机需为计算平面端口配置 PFC、ETS 与 ECN，并确保与网卡 TC 一致。以下为厂商无关的关键字段示例，具体命令以交换机文档为准。
# 关键字段（示例，命令因厂商而异）
# PFC：在计算平面端口对 priority 3 使能 PFC
# ETS：为 priority 3 预留带宽，保证 RoCE 队列
# ECN：在 RoCE 队列使能 WRED/ECN，设置最小/最大阈值与概率
# MTU：所有计算平面端口 9000（示例）
# ACL：限制 RoCE 流量仅在同 VNI 内
*表 31  交换机配置验收*
| 检查项 | 通过标准 |
| --- | --- |
| PFC | 仅对 RoCE 队列使能 |
| ETS | RoCE 队列带宽已预留 |
| ECN | RoCE 队列已使能 |
| MTU | 端口 MTU 一致 |
| PFC 计数 | 无持续增长 |

## 6.4  节点标签与拓扑登记
为 GPU 节点打上用途、机型与拓扑域标签，供调度器与作业启动器使用。标签值必须与物理布线一致，并在扩容时同步更新。
kubectl label node <节点名> node.kubernetes.io/instance-type=gpu-h100   nvidia.com/gpu.present=true   topology.kubernetes.io/zone=<机柜或区域>   topology.rail=<rail编号> --overwrite
# 登记 Rail 与交换机端口对应关系（示例）
# node-01 rail0 -> leaf-01 port 1/1
# node-02 rail0 -> leaf-01 port 1/2
*表 32  节点标签验收*
| 检查项 | 通过标准 |
| --- | --- |
| 用途标签 | GPU 节点均带用途标签 |
| 拓扑标签 | zone 与 rail 与布线一致 |
| 污点 | GPU 节点带专用污点 |
| 容量 | 节点可分配 GPU 数量正确 |

# 7  实施步骤二：网络组件部署
本步骤部署 Multus、RDMA CNI、设备插件与 Network Operator，并创建 NetworkAttachmentDefinition。建议先在单个非生产节点验证，再扩展到整个节点池。
*表 33  组件部署步骤总览*
| 步骤 | 目标 | 产出 |
| --- | --- | --- |
| 7.1 | 安装 Multus | CRD 与 DaemonSet |
| 7.2 | 部署 RDMA CNI 与 NAD | 附加网络可用 |
| 7.3 | 部署设备插件 | 扩展资源可分配 |
| 7.4 | Network Operator 托管（可选） | 统一配置 |
| 7.5 | 安装验收 | 验收记录 |

## 7.1  安装 Multus
以 Helm 安装 Multus thick 模式（示例），指定主 CNI 配置名与 CNI 目录。安装前确认主 CNI 的配置文件名，安装后确认 DaemonSet 全部就绪。
helm repo add multus <MULTUS_REPO_URL>
helm repo update
helm install multus multus/multus-cni   --namespace kube-system   --set cni.confDir=/etc/cni/net.d   --set cni.binDir=/opt/cni/bin   --set cni.config=<主CNI配置文件名>   --version <MULTUS_VERSION>
kubectl -n kube-system get pods -l app=multus
kubectl get crd network-attachment-definitions.k8s.cni.cncf.io
*表 34  Multus 安装验收*
| 检查项 | 通过标准 |
| --- | --- |
| CRD | network-attachment-definitions 存在 |
| DaemonSet | 全部 Running |
| 日志 | 无委托 CNI 错误 |
| 现有 Pod | 重启后网络正常 |

## 7.2  部署 RDMA CNI 与 NetworkAttachmentDefinition
把 host-device CNI 二进制放入所有节点的 /opt/cni/bin，并创建集群级 NAD。以下示例使用 host-device 把 ib0 整卡移入 Pod，IP 由静态分配或主机 IPAM 决定。设备名、网段与 MTU 必须替换。
# 分发 host-device 二进制（示例）
curl -L -o /tmp/host-device <RELEASE_URL>
install -m 0755 /tmp/host-device /opt/cni/bin/host-device
# NetworkAttachmentDefinition（集群级，示例）
apiVersion: k8s.cni.cncf.io/v1
kind: NetworkAttachmentDefinition
metadata:
name: rdma-net
namespace: default
spec:
config: |
{
"cniVersion": "1.0.0",
"name": "rdma-net",
"type": "host-device",
"device": "ib0",
"ipam": {
"type": "host-local",
"subnet": "10.10.20.0/24",
"resolvConf": "/etc/resolv.conf"
},
"mtu": 9000
}
*表 35  NAD 配置要点*
| 字段 | 示例 | 说明 |
| --- | --- | --- |
| type | host-device | 或 sriov |
| device | ib0 | 按节点实际设备 |
| mtu | 9000 | 与链路一致 |
| ipam | host-local 或 static | 地址可预测 |
| 默认路由 | 不在此 CNI 设置 | 避免覆盖 eth0 |

## 7.3  部署 RDMA 设备插件
设备插件以 DaemonSet 运行，按配置文件枚举设备并注册扩展资源。资源名必须与 Pod 的 resources.requests 一致。
# 设备插件配置（示例）
apiVersion: v1
kind: ConfigMap
metadata:
name: rdma-devices
namespace: kube-system
data:
config.json: |
{
"resourceList": [
{
"resourceName": "rdma/hca_shared_devices_a",
"rdmaHcaMax": 1,
"devices": ["ib0"]
}
]
}
- 
# DaemonSet 略：镜像使用 <RDMA_PLUGIN_IMAGE>，挂载 /sys/class/infiniband 与 /var/lib/kubelet/device-plugins
kubectl describe node <节点名> | grep rdma/hca
*表 36  设备插件验收*
| 检查项 | 通过标准 |
| --- | --- |
| DaemonSet | GPU 节点全部 Running |
| 资源注册 | 节点可分配 rdma/hca_shared_devices_a |
| 容量 | 与设备数一致 |
| 日志 | 无注册失败 |

## 7.4  Network Operator 托管（可选）
若使用 Network Operator 统一管理，只开启需要的模块，并确保与手动部署不冲突。以下 NicClusterPolicy 只部署 secondary network 与 NAD，不部署驱动。
apiVersion: mellanox.com/v1alpha1
kind: NicClusterPolicy
metadata:
name: pretrain-net
spec:
deployCR: true
secondaryNetwork:
cniPlugins:
image: <CNI_PLUGINS_IMAGE>
multus:
image: <MULTUS_IMAGE>
config: ""
sriovDevicePlugin:
enabled: false
ipamPlugin:
enabled: false
*表 37  Network Operator 验收*
| 检查项 | 通过标准 |
| --- | --- |
| Operator | Running |
| CRD | NicClusterPolicy 存在 |
| NAD | 自动创建且内容正确 |
| 冲突 | 无重复设备占用 |

## 7.5  安装验收
创建一个带 net1 注解的测试 Pod，确认接口、地址、路由与设备状态。以下命令在测试 Pod 内执行。
kubectl run net-test --image=<NETWORK_TEST_IMAGE> --restart=Never --overrides='
{"metadata":{"annotations":{"k8s.v1.cni.cncf.io/networks":"rdma-net"}},
"spec":{"containers":[{"name":"net-test","image":"<NETWORK_TEST_IMAGE>",
"command":["sleep","3600"]}]}}'
kubectl exec net-test -- ip addr show net1
kubectl exec net-test -- ip route show default
kubectl exec net-test -- ibv_devinfo
kubectl get pod net-test -o jsonpath='{.metadata.annotations.k8s.v1.cni.cncf.io/network-status}'
*表 38  网络组件安装验收矩阵*
| 验收项 | 操作 | 通过标准 |
| --- | --- | --- |
| Multus | get pods -n kube-system | 全部 Running |
| NAD | get network-attachment-definition | rdma-net 存在 |
| 设备插件 | describe node | rdma/hca 资源可见 |
| Pod 接口 | exec ip addr | net1 存在且地址正确 |
| 默认路由 | exec ip route | 经 eth0 |
| RDMA 设备 | exec ibv_devinfo | 设备可见，端口 ACTIVE |
| MTU | exec ip link | net1 MTU 与规划一致 |

# 8  实施步骤三：训练作业接入
本步骤把训练作业接入 RDMA 网络：Pod 添加 NAD 注解与资源请求，显式配置 NCCL 环境变量，并通过拓扑约束把 rank 放置到同一拓扑域。接入完成后以 NCCL 测试与单步训练验证。
*表 39  作业接入步骤总览*
| 步骤 | 目标 | 产出 |
| --- | --- | --- |
| 8.1 | 确认网络参数清单 | 参数表 |
| 8.2 | Pod 多网络注解 | 带 net1 的 Pod |
| 8.3 | NCCL 环境变量 | NCCL 配置 |
| 8.4 | 拓扑与亲和配置 | 调度结果 |
| 8.5 | 成组调度 | 作业整组启动 |
| 8.6 | 接入验收 | 验收记录 |

## 8.1  作业网络参数清单
每个作业在提交前必须填齐以下参数，缺一项都可能导致 NCCL 回退到 Socket 或默认路由漂移。
*表 40  作业网络参数清单*
| 参数 | 示例 | 来源 |
| --- | --- | --- |
| NAD 名称 | rdma-net | 平台提供 |
| RDMA 资源名 | rdma/hca_shared_devices_a | 设备插件配置 |
| NCCL_SOCKET_IFNAME | eth0 | Pod 接口名 |
| NCCL_IB_HCA | mlx5_1 | ibv_devinfo |
| NCCL_IB_GID_INDEX | 3 | RoCEv2 网卡 |
| 拓扑域 | zone=rack-01 | 节点标签 |
| 每节点 rank 数 | 8 | 作业并行度 |

## 8.2  Pod 多网络注解
以下为训练 Worker Pod 片段：注解声明附加网络，资源请求声明 RDMA 设备，securityContext 保持非特权。设备名、镜像与资源名按环境替换。
apiVersion: v1
kind: Pod
metadata:
name: train-worker-0
namespace: pretrain
annotations:
k8s.v1.cni.cncf.io/networks: rdma-net
spec:
restartPolicy: Never
nodeSelector:
nvidia.com/gpu.present: "true"
containers:
- name: worker
image: <TRAIN_IMAGE>
command: ["sleep", "3600"]
resources:
requests:
nvidia.com/gpu: 8
rdma/hca_shared_devices_a: 1
limits:
nvidia.com/gpu: 8
rdma/hca_shared_devices_a: 1
securityContext:
allowPrivilegeEscalation: false
capabilities:
drop: ["ALL"]
*表 41  Pod 注解验收*
| 检查项 | 通过标准 |
| --- | --- |
| 注解 | networks 指向 rdma-net |
| 接口 | Pod 内 net1 存在 |
| 状态注解 | network-status 列出两个接口，default 为 eth0 |
| 默认路由 | 经 eth0 |

## 8.3  NCCL 环境变量配置
在 Pod 的 env 或作业模板中显式设置 NCCL 变量，禁止依赖自动探测。首次部署时打开 NCCL_DEBUG=INFO 收集日志，确认传输与拓扑选择正确。
env:
- name: NCCL_SOCKET_IFNAME
value: "eth0"
- name: NCCL_IB_HCA
value: "mlx5_1"
- name: NCCL_IB_GID_INDEX
value: "3"
- name: NCCL_IB_TC
value: "<与交换机队列一致的TC>"
- name: NCCL_IB_SL
value: "<与交换机一致的SL>"
- name: NCCL_NET_GDR_LEVEL
value: "PHB"
- name: NCCL_DEBUG
value: "INFO"
- name: NCCL_DEBUG_SUBSYS
value: "INIT,NET,GRAPH"
*表 42  NCCL 日志检查点*
| 日志关键字 | 期望 | 异常处理 |
| --- | --- | --- |
| NET/IB | 使用 IB 或 RoCE 传输 | 检查 NCCL_IB_HCA 与设备 |
| NET/Socket | 不应出现 | 检查网卡与 GID 索引 |
| GPU Direct RDMA | 启用 | 检查驱动与 GDR 级别 |
| Using network | 正确网卡 | 检查 IFNAME |
| Connected all rings | 完成 | 检查 PFC 与路由 |

## 8.4  拓扑与亲和配置
把同一作业的 rank 优先放在同一拓扑域，减少跨 Leaf 流量。以下以节点亲和与 Pod 反亲和为例；如使用拓扑感知调度插件，按目标版本配置。
affinity:
nodeAffinity:
requiredDuringSchedulingIgnoredDuringExecution:
nodeSelectorTerms:
- matchExpressions:
- key: topology.kubernetes.io/zone
operator: In
values: ["<rack-01>"]
podAntiAffinity:
preferredDuringSchedulingIgnoredDuringExecution:
- weight: 100
podAffinityTerm:
labelSelector:
matchLabels:
job: <JOB_NAME>
topologyKey: kubernetes.io/hostname
*表 43  拓扑放置验收*
| 检查项 | 通过标准 |
| --- | --- |
| 节点范围 | rank 全部落在指定 zone |
| 每节点 rank | 不超过 GPU 数 |
| 跨 Leaf 流量 | 占比较低（待实测） |

## 8.5  成组调度
分布式训练要求所有 rank 同时启动，否则先启动的 rank 会阻塞等待。以下以 JobSet 为例（示例），通过 suspend 与队列标签配合 Kueue，或由 Volcano 的 PodGroup 保证 minMember。
apiVersion: jobset.x-k8s.io/v1alpha2
kind: JobSet
metadata:
name: <JOB_NAME>
namespace: pretrain
labels:
kueue.x-k8s.io/queue-name: <LOCAL_QUEUE>
spec:
suspend: true
replicatedJob:
- name: workers
replicas: 2
template:
spec:
parallelism: 1
completions: 1
template:
metadata:
annotations:
k8s.v1.cni.cncf.io/networks: rdma-net
spec:
containers:
- name: worker
image: <TRAIN_IMAGE>
command: ["<ENTRYPOINT>"]
*表 44  成组调度验收*
| 检查项 | 通过标准 |
| --- | --- |
| 整组启动 | 所有 rank 同时 Running |
| 部分失败 | 整组重试或失败 |
| 配额不足 | 整组等待，不部分启动 |

## 8.6  接入验收
接入验收以“接口正确、路由正确、NCCL 正确、性能达标”四项为准。任何一项不通过，回到对应章节排查。
*表 45  作业接入验收矩阵*
| 验收项 | 操作 | 通过标准 |
| --- | --- | --- |
| 接口 | ip addr | eth0 与 net1 |
| 路由 | ip route | 默认路由 eth0 |
| 设备 | ibv_devinfo | HCA 可见 |
| NCCL | 日志 | IB/RoCE + GDR |
| 连通 | ib_write_bw | 节点间可通信 |
| 性能 | all_reduce_perf | 达到目标比例（待实测） |

# 9  实施步骤四：灰度、扩容与回滚
## 9.1  灰度顺序
网络变更影响面大，按“单节点 → 单 Rail → 单 Leaf → 全集群”的顺序灰度，每一级至少运行一轮 NCCL 基准与短训练验证。
*表 46  灰度顺序与判据*
| 级别 | 范围 | 进入下一级的条件 |
| --- | --- | --- |
| L1 | 单个非生产节点 | 接口、路由、NCCL 正确 |
| L2 | 单 Rail（一个 Leaf 下） | 节点间带宽达标 |
| L3 | 单 Leaf 范围多作业 | 无 PFC 风暴与丢包 |
| L4 | 全集群 | 基准与演练通过 |

## 9.2  节点池扩容
扩容节点必须复用既有拓扑规则：按 Rail 编号接入、打同样的标签与污点、使用同一 NAD 与设备插件配置。新节点先以 cordon 状态加入，完成 6.x 检查后再开放调度。
*表 47  扩容检查清单*
| 检查项 | 通过标准 |
| --- | --- |
| 布线 | 按 Rail 规划接入 |
| 驱动 | 与现有节点一致 |
| 标签 | 用途、zone、rail 正确 |
| 设备 | rdma/hca 资源注册 |
| 基准 | NCCL 基准不低于同类节点 |

## 9.3  网络变更窗口
交换机 PFC/ECN、驱动升级与 NAD 修改安排在训练低谷窗口，变更前备份配置，变更后立即执行 10.2 与 10.3 的基准测试。
*表 48  变更窗口要求*
| 变更类型 | 窗口 | 回滚时间目标 |
| --- | --- | --- |
| 交换机配置 | 低谷，提前 3 天通知 | 15 分钟内 |
| 驱动升级 | 低谷，逐节点 | 30 分钟内 |
| NAD 修改 | 低谷，先测试命名空间 | 10 分钟内 |
| MTU 调整 | 低谷，全链路同步 | 30 分钟内 |

## 9.4  回滚步骤
回滚以“恢复上一份配置”为原则：NAD 与设备插件用 GitOps 回退版本；驱动升级失败则回退驱动并重启节点；交换机配置恢复备份并验证端口状态。
# 回滚 NAD（GitOps）
git revert <COMMIT> && git push
argocd app sync <APP_NAME>
# 回滚设备插件
kubectl -n kube-system rollout undo ds/<RDMA_PLUGIN_DS>
# 回滚驱动（示例，逐节点）
kubectl cordon <节点名>
<按厂商流程回退驱动并重启>
kubectl uncordon <节点名>
*表 49  回滚验收*
| 检查项 | 通过标准 |
| --- | --- |
| NAD | 恢复到上一版本 |
| Pod | 重建后接口正常 |
| 驱动 | ibv_devinfo 正常 |
| 基准 | NCCL 恢复到变更前水平 |

## 9.5  扩缩与回滚验收
*表 50  灰度与回滚验收*
| 场景 | 操作 | 通过标准 |
| --- | --- | --- |
| 灰度 L1 | 单节点接入 | 全部检查通过 |
| 灰度 L4 | 全集群 | 基准稳定 |
| 扩容 | 新节点加入 | 基准不低于均值 |
| 回滚 | 撤销变更 | 恢复到变更前 |

# 10  验证、压测与演练
验证分为四层：链路连通、链路带宽、集合通信性能、端到端训练。每层给出命令与通过标准，并保留结果作为基线。
## 10.1  验证矩阵
*表 51  验证矩阵*
| 层级 | 工具 | 指标 | 通过标准（示例） |
| --- | --- | --- | --- |
| 连通 | ping / ib_write_bw | 可达 | 无丢包 |
| 链路带宽 | ib_write_bw / iperf3 | Gb/s | 达到标称约定比例 |
| 集合通信 | nccl-tests | busbw | 达到目标（待实测） |
| 端到端 | 单步训练 | tokens/s、loss | 与基线一致 |
| 故障 | 断链/拔卡演练 | 收敛时间 | 在目标内 |

## 10.2  基础连通性与带宽
在两台节点的测试 Pod 内分别运行服务端与客户端，测量 RDMA 与 Socket 带宽。测试前确认 Pod 有 net1 且 MTU 一致。
# 服务端
ib_write_bw -d mlx5_1 -R
# 客户端
ib_write_bw -d mlx5_1 -R <服务端IP>
# 巨型帧与延迟
ping -M do -s 8972 <对端IP>
ib_send_lat -d mlx5_1 -R <服务端IP>
# TCP 基线（对比）
iperf3 -s                 # 服务端
iperf3 -c <服务端IP> -P 4 # 客户端
*表 52  带宽测试记录模板*
| 项目 | 记录内容 |
| --- | --- |
| 测试时间 | 日期与窗口 |
| 节点与设备 | 节点名、HCA、端口速率 |
| 带宽 | Gb/s（多轮取中位数） |
| 延迟 | 微秒 |
| 异常 | 丢包、重传、PFC 计数 |

## 10.3  NCCL 性能测试
在多节点 Pod 内运行 nccl-tests，观察 busbw 是否随节点数扩展。若带宽远低于预期，先看 NCCL 日志是否回退 Socket，再查 PFC 与 GID 索引。
# 单机 8 卡
all_reduce_perf -b 8 -e 8G -f 2 -g 8
# 双节点 16 卡（示例，使用 mpirun 或框架启动器）
mpirun -np 16 -H nodeA:8,nodeB:8 \
- x NCCL_IB_HCA=mlx5_1 -x NCCL_SOCKET_IFNAME=eth0 \
all_reduce_perf -b 8 -e 8G -f 2 -g 8
# 点对点与集合
all_gather_perf -b 8 -e 4G -f 2 -g 8
*表 53  NCCL 结果判读*
| 现象 | 可能原因 | 排查方向 |
| --- | --- | --- |
| busbw 很低 | 回退 Socket | NCCL 日志、IFNAME |
| 随节点数不扩展 | 跨 Leaf 拥塞 | ECMP、PFC 计数 |
| 偶发超时 | 丢包或 PFC 风暴 | 交换机计数、ECN |
| 启动卡住 | rank 未同时启动 | 成组调度 |

## 10.4  端到端训练验证
用小模型跑固定步数，记录吞吐、loss 曲线与通信占比，作为变更前后对比基线。
*表 54  端到端验证记录*
| 指标 | 记录方式 | 用途 |
| --- | --- | --- |
| 吞吐 tokens/s | 训练日志 | 性能基线 |
| 通信时间占比 | 框架 profiler | 定位瓶颈 |
| loss 曲线 | 日志 | 正确性 |
| 显存占用 | nvidia-smi | 容量 |

## 10.5  故障演练
在非生产集群演练链路故障、网卡故障与节点宕机，观察 NCCL 是否报错、作业是否按预期失败重试，以及路由收敛时间。
*表 55  故障演练场景*
| 场景 | 操作 | 观察项 | 通过标准 |
| --- | --- | --- | --- |
| 单链路断开 | shutdown 交换机端口 | 收敛时间、重传 | 作业不中断或按预期失败 |
| 网卡故障 | 禁用设备 | NCCL 报错与重试 | 整组重试 |
| 节点宕机 | 关机 | 作业失败语义 | 按策略重试 |
| PFC 风暴 | 模拟拥塞 | 计数与吞吐 | 告警触发 |

# 11  监控告警与日常运维
## 11.1  指标体系
监控覆盖三层：物理网络（端口、PFC、ECN、CRC）、节点网络（带宽、丢包、驱动）与训练侧（NCCL 时延、作业状态）。指标名称以目标版本为准。
*表 56  指标体系*
| 层级 | 指标 | 来源 |
| --- | --- | --- |
| 物理 | 端口流量、错包、PFC 帧、ECN 标记 | 交换机 SNMP/Telemetry |
| 节点 | 网卡带宽、丢包、重传、PCIe 错误 | node_exporter、DCGM |
| RDMA | HCA 计数、端口状态 | infiniband exporter |
| 训练 | 作业状态、吞吐、NCCL 日志 | 作业控制器、日志 |
| K8s | Pod 网络状态、设备分配 | kube-state-metrics |

## 11.2  PromQL 示例
以下为示例表达式，用于看板与告警；字段名以实际 exporter 为准。
# 节点 net1 接收带宽（示例）
rate(node_network_receive_bytes_total{device=~"ib.*|net1"}[5m]) * 8 / 1e9
# 网卡丢包（示例）
rate(node_network_receive_drop_total{device=~"ib.*"}[5m])
# 训练作业运行数（示例）
count(kube_job_status_active{namespace="pretrain"})
# RDMA 端口非活跃（示例，字段以 exporter 为准）
count(infiniband_port_state{state!="ACTIVE"})
*表 57  看板建议*
| 看板 | 内容 | 受众 |
| --- | --- | --- |
| 集群网络 | 带宽、丢包、PFC | 网络工程师 |
| 训练作业 | rank、吞吐、失败 | 训练研发 |
| 设备 | HCA 状态、温度 | 运维 |

## 11.3  告警规则
*表 58  告警规则*
| 告警 | 条件（示例） | 级别 |
| --- | --- | --- |
| PFC 持续增长 | 5 分钟内 PFC 帧速率高于阈值 | 高 |
| 端口 DOWN | RDMA 端口非 ACTIVE | 高 |
| 丢包 | 接口丢包速率高于阈值 | 中 |
| NCCL 回退 | 日志出现 NET/Socket | 中 |
| 作业失败率 | 失败作业比例升高 | 中 |
| 训练停滞 | 吞吐低于基线 | 中 |

## 11.4  日常巡检
*表 59  巡检清单*
| 频率 | 项目 | 通过标准 |
| --- | --- | --- |
| 每日 | PFC/ECN 计数 | 无持续增长 |
| 每日 | 端口状态 | 全部 ACTIVE |
| 每周 | 固件与驱动版本 | 与基线一致 |
| 每周 | 节点标签 | 与拓扑表一致 |
| 每月 | 基准测试 | 不低于基线 |

## 11.5  排障命令
按“设备 → 链路 → 交换机 → NCCL”的顺序排查，先确认节点内可见，再确认跨节点可达。
# 节点内
ibv_devinfo
ibstat
ethtool -S <网卡名> | grep -iE "err|drop|pause"
# 跨节点
ib_write_bw -d <HCA> <对端IP>
ibnetdiscover | head -n 40
perfquery <lid>
# 交换机（示例，命令因厂商而异）
show interface status
show priority-flow-control counters
*表 60  常见故障与处置*
| 现象 | 可能原因 | 处置 |
| --- | --- | --- |
| Pod 内无 net1 | NAD 缺失或注解错误 | 检查 NAD 与注解 |
| 默认路由在 net1 | CNI 配置了默认路由 | 去掉 ipam 默认路由 |
| ibv_devinfo 为空 | 驱动或设备未挂载 | 检查驱动与设备插件 |
| NCCL 回退 Socket | IFNAME/HCA 配置错误 | 修正环境变量 |
| 带宽低 | MTU 不一致或 PFC 错误 | 核对 MTU 与 PFC |
| 作业卡住 | rank 未同时启动 | 检查成组调度 |

# 12  安全、多租户与合规
## 12.1  隔离模型
预训练集群的隔离分为三层：设备隔离（不同租户使用不同 HCA 或 VF）、网络隔离（VLAN/VNI 与交换机 ACL）、Kubernetes 隔离（命名空间、ResourceQuota、NetworkPolicy）。net0 受 NetworkPolicy 约束，net1 不受，因此租户之间的 RDMA 隔离必须依靠设备与 VLAN。
*表 61  隔离模型*
| 层 | 手段 | 覆盖范围 |
| --- | --- | --- |
| 设备 | host-device 整卡或 SR-IOV VF 分配 | net1 |
| 网络 | VLAN/VNI、交换机 ACL | net1 与物理网络 |
| Kubernetes | 命名空间、配额、NetworkPolicy | net0 |
| 身份 | ServiceAccount、RBAC | 控制面 |

## 12.2  准入策略
通过准入策略强制训练 Pod 不使用 hostNetwork、不申请特权、必须携带 net1 注解并请求 rdma 资源，避免误配置导致网络绕行。
*表 62  准入策略清单*
| 策略 | 规则 | 目的 |
| --- | --- | --- |
| 禁止 hostNetwork | pod 不能为 hostNetwork | 避免绕过 CNI |
| 禁止特权 | 不允许 privileged | 最小权限 |
| 必须注解 | 训练命名空间 Pod 必须含 networks 注解 | 保证 RDMA 可用 |
| 资源配额 | 限制 rdma/hca 与 GPU 用量 | 公平分配 |

## 12.3  密钥与凭据
本文不涉及真实凭据。镜像拉取、交换机访问与监控凭据通过 Secret 或外部密钥管理注入，禁止写入 NAD、ConfigMap 或镜像。
## 12.4  审计与留痕
对 NAD、设备插件配置、交换机配置变更保留审计记录；训练作业的网络注解与资源请求纳入作业审计日志。审计保留期按组织合规要求执行。
*表 63  审计记录要求*
| 对象 | 记录内容 | 保留 |
| --- | --- | --- |
| NAD | 变更前后内容、操作人 | 按合规 |
| 交换机 | 配置快照、变更单号 | 按合规 |
| 作业 | 网络参数、调度结果 | 按合规 |

## 12.5  安全验收
*表 64  安全验收清单*
| 验收项 | 通过标准 |
| --- | --- |
| NetworkPolicy | 训练命名空间默认拒绝 |
| 准入 | 违规 Pod 被拒绝 |
| 设备配额 | 超配额被拒绝 |
| 凭据 | 无明文凭据 |

# 13  风险、预案与演进
## 13.1  风险登记
*表 65  风险登记表*
| 风险 | 影响 | 概率 | 应对 |
| --- | --- | --- | --- |
| PFC 风暴 | 全网吞吐骤降 | 中 | 按优先级使能、监测计数 |
| MTU 不一致 | 大包丢失 | 中 | 全链路核对与演练 |
| 驱动不匹配 | 容器内无设备 | 中 | 版本矩阵与预检 |
| ECMP 哈希不均 | 单链路拥塞 | 中 | 调整哈希键 |
| 扩容破坏拓扑 | 跨 Leaf 流量增加 | 低 | 按 Rail 规划接入 |
| GPU Operator 冲突 | 设备被重复管理 | 低 | 明确管理边界 |

## 13.2  故障预案
*表 66  故障预案*
| 场景 | 处置 | 恢复目标 |
| --- | --- | --- |
| PFC 风暴 | 定位源端口、限速或隔离、恢复配置 | 30 分钟 |
| 交换机故障 | 切换冗余链路、修复或更换 | 按冗余设计 |
| 驱动异常 | 回退驱动、逐节点重启 | 2 小时 |
| NAD 错误 | 回滚版本、重建 Pod | 30 分钟 |
| 大规模作业失败 | 整组重试、排查网络 | 按作业策略 |

## 13.3  排障速查
*表 67  排障速查表*
| 现象 | 首选命令 | 下一步 |
| --- | --- | --- |
| Pod 无 net1 | kubectl get pod -o yaml | 检查 NAD 与注解 |
| ibv_devinfo 为空 | kubectl exec -- ibv_devinfo | 检查驱动与设备插件 |
| NCCL 超时 | 查看 NCCL_DEBUG 日志 | 检查 PFC 与路由 |
| 带宽低 | ib_write_bw | 检查 MTU 与队列 |
| 作业部分启动 | kubectl get pods | 检查成组调度 |

## 13.4  演进路线
*表 68  演进路线*
| 阶段 | 内容 | 前提 |
| --- | --- | --- |
| 近期 | 基线稳定、监控完善 | 首轮验证通过 |
| 中期 | 拓扑感知调度自动化 | 调度插件就绪 |
| 远期 | 多集群网络与联邦训练 | 需求明确 |

# 14  附录
## 14.1  术语表
*表 69  术语表*
| 术语 | 说明 |
| --- | --- |
| RDMA | 远程直接内存访问 |
| RoCEv2 | 基于以太网的 RDMA |
| NCCL | NVIDIA 集合通信库 |
| Multus | Kubernetes 多网络插件 |
| NAD | NetworkAttachmentDefinition |
| Rail | 同编号网卡接入同一 Leaf 的拓扑 |
| PFC / ECN / ETS | 无损以太网机制 |
| GDR | GPUDirect RDMA |

## 14.2  端口清单
*表 70  端口清单（示例）*
| 用途 | 端口 | 方向 |
| --- | --- | --- |
| apiserver | 6443/tcp | 节点到控制面 |
| kubelet | 10250/tcp | 控制面到节点 |
| DNS | 53/udp、53/tcp | Pod 到 CoreDNS |
| 监控抓取 | 9100/tcp 等 | Prometheus 到节点 |
| RDMA | 无固定端口（IB/RoCE） | 节点间 |

## 14.3  检查清单
*表 71  上线检查清单*
| 阶段 | 检查项 | 证据 |
| --- | --- | --- |
| 准备 | 硬件、驱动、交换机 | 6.x 记录 |
| 部署 | Multus、NAD、设备插件 | 7.x 记录 |
| 接入 | 注解、NCCL、拓扑 | 8.x 记录 |
| 验证 | 带宽、NCCL、演练 | 10.x 记录 |
| 运维 | 监控、告警、巡检 | 11.x 记录 |

## 14.4  撰写与评审指引
本系列文档的章节结构固定为：元信息、摘要、背景与需求、总体架构、详细设计、组件配置、实施步骤、灰度回滚、验证演练、监控运维、安全合规、风险演进、附录。评审时按“结论是否可验证、步骤是否可执行、风险是否闭合”三项逐章核对；实测数据由使用团队补充后签收。
*表 72  本系列三份文档的分工*
| 文档 | 网络重点 | 主要流量 |
| --- | --- | --- |
| 预训练集群网络 | RDMA 参数同步、无损网络、拓扑调度 | 东西向集合通信 |
| 训练集群网络 | 存储接入、数据与检查点、隔离 | 南北向存储 |
| 推理集群网络 | 入口网关、负载均衡、长连接与 KV 传输 | 南北向请求 |
