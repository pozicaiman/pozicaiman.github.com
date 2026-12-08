---
title: "基于 Kubernetes 集群构建模型训练集网络架构实践操作"
date: 2026-12-08 16:49:32
categories:
  - LLMOps
tags:
  - Kubernetes
  - 模型训练
  - 网络架构
  - LLMOps
  - GPU
order: 3
---


# 0  文档元信息
## 0.1  文档控制与适用范围
本文面向 AI 平台工程师、存储工程师与 SRE，给出在 Kubernetes 集群上构建模型训练集群网络的架构与步骤级实践。本文所述“训练集网络”指承载 SFT、LoRA 与中等规模全参训练的 GPU 集群网络：以存储平面承载数据集读取与检查点写入，以计算平面承载 NCCL 参数同步，以管理平面承载控制面与镜像拉取。与预训练集群相比，训练集群规模更小、作业更频繁、数据读取更细碎，网络设计的重心从“极限带宽”转向“稳定吞吐、突发隔离与快速接入”。
*表 1  文档控制信息*
| 项目 | 内容 | 责任/状态 |
| --- | --- | --- |
| 文档版本 | V1.0 | 技术基线 |
| 集群基线 | Kubernetes 1.28+，主 CNI 按组织标准 | 小版本差异投产前核对 |
| 网络方案 | Multus 附加存储网卡（net1）；计算 RDMA 复用预训练集群方案 | net1 独立 VLAN |
| 存储方案 | 并行文件系统或对象存储 + 本地缓存；CSI 接入 | 按组织选型 |
| 驱动与组件 | 存储网卡驱动、CSI 驱动、Multus、缓存组件 | 版本需与内核匹配 |
| Owner / 评审人 | 待登记 | 由使用团队补齐 |
| 密级 / 生效范围 | 待登记 | 不得公开分发真实网段与存储地址 |
| 实测状态 | 未在真实集群执行带宽、挂载与故障演练 | 上线前完成隔离验证 |

## 0.2  版本基线与兼容性
训练集群的网络与存储高度耦合：Pod 通过 PV 挂载存储，挂载走 net1 或 net0 取决于 CSI 驱动与 NAD 配置；数据加载器在 Pod 内并发读取，带宽与元数据性能同时影响训练吞吐。因此版本基线必须同时记录 Kubernetes、CNI、CSI 驱动、存储客户端与训练框架版本。
存储网络有 TCP 与 RDMA 两类承载。TCP（NFS、S3、CephFS）通用性好，适合中小规模；RDMA（NFS over RDMA、NVMe-oF）提供更高带宽与更低时延，但要求存储端与客户端支持。两者在 Pod 内都表现为挂载点，对训练框架透明。
*表 2  环境快照记录模板*
| 类别 | 必须记录的内容 | 验收证据 |
| --- | --- | --- |
| 物理网络 | 交换机、端口速率、存储 VLAN、收敛比 | 拓扑图与端口表 |
| 节点硬件 | 网卡型号与数量、NVMe 容量、PCIe 拓扑 | lspci 与 BMC 清单 |
| 存储后端 | 类型、版本、带宽、IOPS、容量 | 存储侧报表 |
| Kubernetes | 版本、运行时、主 CNI、Multus、CSI 驱动 | 版本输出与 Helm 记录 |
| 挂载参数 | 文件系统类型、挂载选项、IO 大小 | mount 输出 |
| 训练组件 | 框架版本、DataLoader 配置、检查点策略 | 作业模板 |

## 0.3  使用约定与安全声明
- 示例命令使用 bash 与 kubectl；<大写占位符> 必须替换，不得原样执行。
- 示例网段使用 10.10.10.x（net0）与 10.10.30.x（存储）文档网段，生产环境不得照抄。
- 存储地址、桶名、卷名与凭据均以占位符表示，禁止写入文档。
- 挂载参数、QoS 与存储后端配置变更属于高风险变更，须关联变更单并明确回滚。
*表 3  变更记录*
| 版本 | 日期 | 变更说明 | 验证状态 |
| --- | --- | --- | --- |
| V1.0 | 2026-12-07 | 初始版本：需求、架构、网络与存储设计、组件配置、实施步骤、验证、运维与故障处置 | 文档级评审；现场实测由使用团队完成后登记 |

# 1  摘要与核心结论
训练集群的网络效率取决于三件事：数据能否以足够吞吐送进 GPU、检查点能否在不阻塞训练的前提下写出、作业之间能否互不干扰。本方案以“三网分离 + 存储专用 net1 + 本地缓存 + QoS 隔离”为主线，把存储平面从管理平面中剥离，并通过 CSI、StorageClass 与 PVC 模板把接入过程标准化。每一步都给出命令与验收检查点。
*表 4  核心结论*
| 主题 | 结论 | 必须形成的证据 |
| --- | --- | --- |
| 三网分离 | 存储平面独立 VLAN，镜像拉取走管理平面 | 拓扑图与 VLAN 表 |
| Pod 接入 | Multus 挂载存储网卡为 net1，默认路由留在 net0 | NAD 与 Pod 注解 |
| 存储接入 | CSI + StorageClass + PVC，挂载参数固化在模板 | PVC 与挂载输出 |
| 数据加载 | 本地缓存吸收热点，DataLoader 并发与预取按存储能力设置 | 吞吐记录 |
| 检查点 | 异步分片写入，目录按作业与步数分层 | 写入时延与成功率 |
| 隔离 | NetworkPolicy 限制 net0，QoS 限制存储突发 | 策略与 QoS 配置 |
| 可观测 | 带宽、IOPS、时延、挂载状态四类指标 | 告警规则与看板 |

## 1.1  非目标与边界
本方案不设计存储系统本身的架构与容量，不涉及数据标注与预处理算法，也不替代存储厂商的运维手册。计算平面的 RDMA 与 NCCL 配置在《基于 Kubernetes 集群构建模型预训练集网络架构实践操作》中详述，本文只引用其结论。
## 1.2  上线约束与风险总览
- 上线前必须完成挂载验证、数据加载吞吐、检查点写入与存储故障四类演练。
- net1 若被错误配置为默认路由，镜像拉取与 apiserver 访问会中断，必须逐 Pod 校验。
- 检查点突发写入可能挤占数据读取带宽，必须以 QoS 或目录策略隔离。
- 所有吞吐与时延指标均为待实测项，本文默认值只是规划起点。
警告：存储后端若不支持多客户端并发写同一目录，检查点必须按 rank 分目录或分片写入。
# 2  背景、现状与需求分析
## 2.1  业务背景
训练集群承载 SFT、LoRA、RLHF 与中等规模全参训练，作业持续数小时到数天，数据集从数十 GB 到数 TB。训练过程以小批顺序读为主，检查点按步数周期性写入大文件；作业频繁创建与销毁，要求存储挂载快速、稳定、可预测。Kubernetes 提供资源池与调度，但默认 Pod 网络与存储挂载分离，需要通过网络与存储的联合设计才能达到稳定吞吐。
## 2.2  现状评估
*表 5  现状评估清单*
| 检查项 | 正常信号 | 风险信号 |
| --- | --- | --- |
| 存储网络 | 独立 VLAN，带宽与存储后端匹配 | 与管理或计算共用链路 |
| 挂载方式 | CSI 统一挂载，参数固化 | 手工挂载、参数不一致 |
| 缓存 | 节点本地缓存命中率稳定 | 每次冷启动全量读取 |
| 检查点 | 异步写入，不影响训练步 | 同步阻塞，步时抖动 |
| DNS | 解析稳定，无超时 | 挂载时解析慢 |
| 镜像 | 走管理平面，P2P 分发 | 拉取占用存储带宽 |
| 隔离 | 命名空间级 NetworkPolicy | 任意 Pod 可访问存储 |

## 2.3  需求清单
*表 6  功能与非功能需求*
| 编号 | 需求 | 验收标准 |
| --- | --- | --- |
| R1 | Pod 可挂载存储 PV | 挂载成功且可读写 |
| R2 | 存储流量走 net1 | 路由与接口符合规划 |
| R3 | 默认路由保持 net0 | 镜像拉取与 apiserver 正常 |
| R4 | 挂载参数统一 | 模板固化，禁止手工变更 |
| R5 | 检查点异步写入 | 训练步时不抖动 |
| R6 | 作业间隔离 | NetworkPolicy 与 QoS 生效 |
| N1 | 数据读取吞吐 | 达到训练需求（待实测） |
| N2 | 检查点写入时延 | 在窗口内（待实测） |
| N3 | 挂载时间 | 新 Pod 在目标内可读 |
| N4 | 故障恢复 | 存储节点故障不丢数据 |

## 2.4  约束与假设
- 每个 GPU 节点具备独立存储网卡，接入独立 VLAN。
- 存储后端支持多客户端并发读写，或已约定分片写入策略。
- Kubernetes 已部署 Multus 与目标 CSI 驱动。
- 训练镜像包含存储客户端与训练框架，挂载点路径在作业模板中固定。
## 2.5  存储网络技术选型对比
候选方案为并行文件系统（NFS/CephFS/Lustre 类）、对象存储（S3 兼容）与块存储（RBD/NVMe-oF）。并行文件系统适合共享读写与检查点；对象存储成本低、适合数据集与归档，但需缓存层；块存储性能好但不便于多 Pod 共享。本方案以“并行文件系统承载检查点与共享数据、对象存储承载原始数据集、本地缓存吸收热点”为基线。
*表 7  存储网络承载方案对比*
| 维度 | 并行文件系统 | 对象存储 + 缓存 | 块存储 |
| --- | --- | --- | --- |
| 共享读写 | 原生支持 | 需缓存层 | 单写多读受限 |
| 检查点 | 适合 | 适合归档 | 适合本地 |
| 吞吐 | 高 | 取决于缓存命中 | 高 |
| 运维 | 中 | 中 | 低 |
| K8s 接入 | CSI | CSI / S3 SDK | CSI |

# 3  总体架构与核心原理
## 3.1  系统架构
训练作业层、Kubernetes 网络与存储层、节点层与物理网络层的关系如图 1 所示。
*图 1  训练集群网络四层架构*
*表 8  核心组件职责*
| 组件 | 职责 | 运维关注点 |
| --- | --- | --- |
| Multus | 为 Pod 附加存储网络 | 默认路由不变 |
| host-device CNI | 把存储网卡移入 Pod | 设备名与 MTU |
| CSI 驱动 | 创建、挂载、卸载 PV | 版本与权限 |
| StorageClass | 定义卷参数与绑定策略 | 参数固化 |
| 缓存组件 | 在节点缓存热点数据 | 容量与命中率 |
| CoreDNS | 服务发现 | 解析时延 |
| NetworkPolicy | 限制 net0 访问 | 按命名空间放通 |

## 3.2  流量模型与带宽估算
训练网络流量分为数据读取、检查点写入、参数同步与控制面四类。数据读取带宽可由“样本大小 × 批大小 × 每秒步数 × 并行 rank 数”估算，检查点写入带宽可由“模型与优化器状态大小 ÷ 允许的写入窗口”估算。以下为估算口径示例，数值仅为设计参数。
*表 9  流量估算口径*
| 流量 | 估算口径 | 示例 |
| --- | --- | --- |
| 数据读取 | 样本大小 × 批大小 × 步频 × rank 数 | 1 MB × 4 × 2 步/s × 16 rank ≈ 128 MB/s |
| 检查点写入 | 状态大小 ÷ 写入窗口 | 200 GB ÷ 600 s ≈ 333 MB/s |
| 参数同步 | 参数量 × 并行策略系数（待实测） | 由 NCCL 基准确定 |
| 控制面 | apiserver QPS 与日志量 | 小流量 |
| 镜像拉取 | 镜像大小 × 并发节点数 ÷ 窗口 | 由 P2P 分发缓解 |

## 3.3  Kubernetes 存储对象
Kubernetes 通过 PV、PVC、StorageClass 与 CSI 驱动把存储抽象为卷。训练作业只声明 PVC，不关心后端；平台通过 StorageClass 固化参数，通过 CSI 驱动完成挂载。
*表 10  Kubernetes 存储对象*
| 对象 | 作用 | 关键配置 |
| --- | --- | --- |
| PV | 后端卷的集群内表示 | 容量、访问模式、CSI 引用 |
| PVC | Pod 对存储的请求 | StorageClass、访问模式、容量 |
| StorageClass | 卷参数模板 | provisioner、parameters、reclaimPolicy |
| CSIDriver | 驱动能力声明 | attachRequired、volumeLifecycleModes |
| VolumeAttributesClass | 卷属性分类 | 按需 |
| mountOptions | 挂载参数 | 在 StorageClass 或 PV 中固化 |

## 3.4  数据与检查点流量特征
数据集导入、训练读取与检查点写入的路径如图 2 所示。
*图 2  训练数据与检查点数据流*
*表 11  流量特征与网络要求*
| 流量 | 模式 | 网络要求 |
| --- | --- | --- |
| 数据读取 | 持续、小批、多客户端 | 稳定吞吐、低时延、元数据快 |
| 检查点写入 | 周期性、大文件、突发 | 高带宽、可突发、QoS 隔离 |
| 数据集导入 | 批量、一次性 | 可调度在低谷 |
| 日志与指标 | 持续、小包 | 不占存储平面 |

## 3.5  多网络与存储接入
Pod 通过 Multus 获得 net1，存储流量从 net1 直出；也可由 CSI 驱动在节点侧挂载后以 bind 方式传入 Pod，此时流量走节点网络栈。两种方式的取舍是“Pod 内可见存储网卡”与“挂载简单稳定”。训练集群推荐后者（节点挂载 + bind），并以 net1 承载需要 Pod 直连存储的场景。
*表 12  存储接入方式对比*
| 方式 | 流量路径 | 优点 | 限制 |
| --- | --- | --- | --- |
| 节点挂载 + bind | 节点网络栈 | 稳定、CSI 原生 | Pod 不感知网卡 |
| Pod 内挂载 | net1 | Pod 可见、租户隔离 | 需容器内客户端与权限 |
| FUSE 挂载 | Pod 内用户态 | 灵活、支持对象存储 | CPU 开销与时延 |

## 3.6  地址与端口规划
*表 13  地址与端口规划模板*
| 项目 | 示例值 | 说明 |
| --- | --- | --- |
| Pod CIDR（net0） | 10.233.64.0/18 | 由主 CNI 分配 |
| Service CIDR | 10.233.0.0/18 | apiserver 参数 |
| 存储网段（net1） | 10.10.30.0/24（示例） | 每节点一个地址 |
| 管理网段 | 10.10.10.0/24（示例） | 节点与带内 |
| NFS | 2049/tcp | 文件服务 |
| S3 / 对象存储 | 443/tcp | HTTPS |
| Ceph | 3300、6789/tcp 等 | 以版本为准 |
| MTU | 1500 或 9000（按后端） | 与存储端一致 |

# 4  网络架构设计
## 4.1  物理拓扑与三网分离
计算、存储与管理三个平面的分离方式及数据流如图 3 所示。
*图 3  训练集群三网分离与数据流*
训练集群沿用 Spine-Leaf，但存储 Leaf 与计算 Leaf 分开部署，存储平面独立 VLAN 与独立上联。存储平面带宽按存储后端能力与节点数规划，收敛比按预算确定。
*表 14  物理拓扑设计要点*
| 项目 | 设计取值（示例） | 说明 |
| --- | --- | --- |
| 存储接入 | 25G 或 100G | 按后端能力 |
| 存储 VLAN | 30（示例） | 独立广播域 |
| 存储 Leaf 上联 | 按收敛比 | 避免与管理共用 |
| 计算平面 | 沿用预训练方案 | RDMA 独立 |
| 管理平面 | 带内 VLAN | 镜像与控制面 |
| 布线 | 按节点编号固定端口 | 登记端口对应表 |

## 4.2  VLAN/VNI 规划
*表 15  VLAN/VNI 规划模板*
| 平面 | VLAN/VNI（示例） | 网段（示例） | 接入位置 |
| --- | --- | --- | --- |
| 计算 RDMA | 20 | 10.10.20.0/24 | ib0-ib3（可选） |
| 存储 | 30 | 10.10.30.0/24 | 节点存储网卡 / net1 |
| 带内管理 | 10 | 10.10.10.0/24 | 节点 bond0 / BMC |
| Pod 网络 | 由 CNI 决定 | 10.233.64.0/18 | 节点主网卡 |

## 4.3  IP 与 MTU 规划
存储网段按节点编号分配，保证 Pod 重建后地址可预测。MTU 以存储后端支持为准：NFS 与对象存储通常 1500，RDMA 存储可 9000；两端必须一致。
*表 16  IP 与 MTU 规划*
| 项目 | 规则 | 检查方法 |
| --- | --- | --- |
| 存储地址 | 按节点编号分配 | ip addr show net1 |
| MTU | 与存储端一致 | ip link show |
| 路径 MTU | 全程无分片 | ping -M do -s <大小> |
| DNS | 存储域名可解析 | nslookup |
| NFS 版本 | 与后端一致 | nfsstat -m |

## 4.4  存储网络 QoS
检查点写入与数据读取共用存储平面时，需要用 QoS 隔离突发：在存储端设置每客户端带宽上限，在交换机为存储 VLAN 配置队列与缓冲，在 Pod 侧限制 DataLoader 并发与检查点并发。
*表 17  QoS 手段*
| 层 | 手段 | 目的 |
| --- | --- | --- |
| 存储后端 | 每客户端限速、目录配额 | 防止单作业占满 |
| 交换机 | 队列、缓冲、ECN | 吸收突发 |
| Pod | DataLoader 并发、检查点并发 | 控制源头 |
| Kubernetes | ResourceQuota、PVC 容量 | 限制用量 |

## 4.5  服务发现与 DNS
存储挂载依赖域名解析，解析失败会直接导致 Pod 启动失败。建议为存储域名配置 NodeLocal DNSCache 或 hostAliases，减少对 CoreDNS 的依赖；同时限制 CoreDNS 的转发与缓存。
*表 18  DNS 配置要点*
| 项目 | 建议 | 验证 |
| --- | --- | --- |
| 存储域名 | 固定、可解析 | nslookup |
| NodeLocal DNSCache | 部署 | 链接查询数 |
| hostAliases | 必要时 | getent hosts |
| CoreDNS 缓存 | 开启 | QPS |

## 4.6  出口与镜像分发
镜像拉取走管理平面，不占用存储带宽；大规模节点同时拉取时通过 P2P 分发（如 Dragonfly）或仓库镜像缓存降低出口压力。作业镜像建议固定摘要，避免拉取不一致。
*表 19  镜像分发要点*
| 项目 | 建议 | 验证 |
| --- | --- | --- |
| 仓库 | 内部 mirror 或代理 | 拉取时延 |
| P2P 分发 | 大规模时启用 | 出口带宽 |
| 镜像固定 | 使用摘要 | 一致性 |
| 拉取策略 | IfNotPresent | 重启时延 |

## 4.7  多租户隔离
租户隔离以命名空间、NetworkPolicy 与 PVC 权限为主；存储侧以目录配额与访问凭据隔离。net1 不受 NetworkPolicy 控制，若 Pod 直连存储，必须在存储端做 ACL。
*表 20  隔离手段*
| 手段 | 覆盖 | 说明 |
| --- | --- | --- |
| NetworkPolicy | net0 | 限制访问存储服务 |
| 命名空间 + RBAC | 控制面 | 限制 PVC 与 Secret |
| 存储 ACL | 存储侧 | 按凭据限制目录 |
| 目录配额 | 存储侧 | 限制用量 |

## 4.8  安全策略
net0 默认拒绝，仅放通 DNS、apiserver、镜像仓库与存储服务端口；训练容器非特权，存储凭据通过 Secret 注入，不写入 PV 或镜像。
*表 21  网络安全策略清单*
| 策略 | 对象 | 要求 |
| --- | --- | --- |
| 默认拒绝 | 训练命名空间 | 入站与出站均拒绝 |
| 放通存储 | 训练 Pod | 仅存储服务端口 |
| 放通镜像 | 节点 | 仓库端口 |
| 放通 DNS | 所有 Pod | 53 |
| 非特权 | 训练容器 | 无特权 |

# 5  组件部署与配置
## 5.1  组件清单
组件分为网络（Multus、host-device CNI）、存储（CSI 驱动、StorageClass、缓存组件）与训练侧（DataLoader、检查点策略）。所有组件版本与节点内核、存储后端匹配。
*表 22  组件清单*
| 组件 | 部署方式 | 职责 | 关键约束 |
| --- | --- | --- | --- |
| Multus | DaemonSet / Helm | 附加网络 | 默认路由不变 |
| host-device CNI | 二进制 | 存储网卡直通 | 内核匹配 |
| CSI 驱动 | StatefulSet / DaemonSet | PV 生命周期 | 与后端版本匹配 |
| StorageClass | 集群对象 | 卷参数模板 | 参数固化 |
| 缓存组件 | DaemonSet | 热点缓存 | NVMe 容量 |
| P2P 分发 | DaemonSet | 镜像分发 | 按规模 |

## 5.2  Multus 与存储 NAD
存储 NAD 把存储网卡作为 net1 附加到 Pod。若采用节点挂载 + bind 方式，则不需要 NAD，但需要在节点侧完成挂载并配置 CSI 的 hostPath 或 bind。
*表 23  存储 NAD 配置要点*
| 字段 | 示例 | 说明 |
| --- | --- | --- |
| name | storage-net | 与注解一致 |
| type | host-device | 或 macvlan/ipvlan |
| device | ens1f0（示例） | 存储网卡 |
| mtu | 1500 或 9000 | 与后端一致 |
| ipam | host-local | 地址可预测 |
| 默认路由 | 不设置 | 保持 net0 |

## 5.3  CNI 选择
存储网卡接入方式有 host-device（整卡直通）与 macvlan/ipvlan（共享父接口）。整卡直通性能最好，macvlan 适合多 Pod 共享一张网卡。
*表 24  CNI 方案对比*
| 维度 | host-device | macvlan / ipvlan |
| --- | --- | --- |
| 性能 | 最高 | 接近线速 |
| 共享 | 独占 | 多 Pod 共享 |
| 配置 | 简单 | 需父接口与 VLAN |
| 排障 | 直观 | 需看父接口 |

## 5.4  CSI 驱动
CSI 驱动负责卷的创建、附加、挂载与卸载。按存储后端选择对应驱动，并以 Helm 固定版本；驱动的 Controller 与 Node 插件需要正确的 RBAC 与挂载权限。
*表 25  CSI 驱动配置要点*
| 项目 | 说明 | 注意 |
| --- | --- | --- |
| 驱动版本 | 与后端匹配 | 查兼容矩阵 |
| Controller 副本 | 按可用性要求 | leader election |
| Node 插件 | 每节点一个 | 挂载传播 |
| RBAC | 最小权限 | 避免过度授权 |
| 挂载传播 | HostToContainer / Bidirectional | 按需 |

## 5.5  StorageClass
StorageClass 固化后端参数、挂载选项与回收策略。训练命名空间通过 PVC 引用 StorageClass，禁止在 PVC 中写后端特有参数。
*表 26  StorageClass 参数*
| 参数 | 示例 | 说明 |
| --- | --- | --- |
| provisioner | <CSI_PROVISIONER> | 驱动名 |
| parameters | 后端参数 | 按后端文档 |
| reclaimPolicy | Retain | 训练数据保留 |
| volumeBindingMode | WaitForFirstConsumer | 拓扑感知 |
| mountOptions | 按后端 | 固化 |
| allowVolumeExpansion | true | 可扩容 |

## 5.6  缓存组件
缓存组件在节点本地缓存热点数据，减少对存储后端的重复读取。缓存容量按数据集热集与节点数估算，缓存目录放在本地 NVMe。
*表 27  缓存配置要点*
| 项目 | 建议 | 验证 |
| --- | --- | --- |
| 缓存目录 | 本地 NVMe | 磁盘容量 |
| 容量上限 | 按热集估算 | 命中率 |
| 失效策略 | 按作业或 TTL | 一致性 |
| 预取 | 按顺序读开启 | 吞吐 |

# 6  实施步骤一：集群前置准备
前置准备确认存储网络、节点硬件、挂载能力与 DNS 满足要求，每一步给出命令与通过标准。
*表 28  前置准备步骤总览*
| 步骤 | 目标 | 产出 |
| --- | --- | --- |
| 6.1 | 存储网络硬件检查 | 设备清单 |
| 6.2 | 存储服务连通性 | 连通记录 |
| 6.3 | 内核与挂载能力 | 参数记录 |
| 6.4 | 节点标签与存储登记 | 标签与登记表 |

## 6.1  存储网络硬件检查
在每个 GPU 节点确认存储网卡可见、链路 up、MTU 与 VLAN 符合规划。
ip -br link show
ethtool <存储网卡名> | grep -E "Speed|Link detected"
ethtool -i <存储网卡名>
ip -d link show <存储网卡名>   # 查看 VLAN 设备
cat /sys/class/net/<存储网卡名>/mtu
*表 29  硬件检查验收*
| 检查项 | 通过标准 |
| --- | --- |
| 网卡可见 | ip link 列出存储网卡 |
| 链路 | Link detected: yes |
| 速率 | 与规划一致 |
| VLAN | VLAN 设备存在且 ID 正确 |
| MTU | 与存储端一致 |

## 6.2  存储服务连通性
从节点测试存储服务端口与挂载能力。NFS 使用 showmount 与临时挂载，对象存储使用 curl 或客户端，Ceph 使用 ceph 命令。
# NFS
showmount -e <NFS_SERVER>
mkdir -p /mnt/test && mount -t nfs -o vers=4.1 <NFS_SERVER>:/<导出路径> /mnt/test
df -h /mnt/test && umount /mnt/test
# 对象存储
curl -sS -o /dev/null -w "%{http_code}\n" https://<S3_ENDPOINT>/<BUCKET>/
# Ceph（示例）
ceph -s
*表 30  连通性验收*
| 检查项 | 通过标准 |
| --- | --- |
| NFS 导出 | 可见导出路径 |
| 临时挂载 | 挂载成功并可写 |
| 对象存储 | HTTP 200 或 403（鉴权） |
| 时延 | 在目标内（待实测） |

## 6.3  内核与挂载能力
确认内核支持目标文件系统与挂载选项，NFS 客户端版本、Ceph 内核客户端或 FUSE 可用，并记录当前参数。
cat /proc/filesystems | grep -E "nfs|ceph|fuse"
modinfo nfs | grep ^version
nfsstat -m
sysctl fs.file-max net.core.rmem_max net.core.wmem_max
*表 31  内核与挂载验收*
| 检查项 | 通过标准 |
| --- | --- |
| 文件系统 | 目标类型已支持 |
| NFS 版本 | 与后端一致 |
| 挂载参数 | 记录并可固化 |
| 文件句柄 | 满足 DataLoader 并发 |

## 6.4  节点标签与存储登记
为节点打上存储网卡与缓存能力标签，并登记节点与存储接入点的对应关系。
kubectl label node <节点名> storage.net/present=true \
storage.local-cache-nvme=true \
topology.kubernetes.io/zone=<区域> --overwrite
*表 32  节点标签验收*
| 检查项 | 通过标准 |
| --- | --- |
| 存储标签 | GPU 节点均带标签 |
| 缓存标签 | 有 NVMe 的节点标记 |
| 拓扑标签 | 与布线一致 |

# 7  实施步骤二：网络与存储组件部署
本步骤部署 Multus、存储 NAD、CSI 驱动、StorageClass 与缓存组件，先在单个非生产命名空间验证。
*表 33  组件部署步骤总览*
| 步骤 | 目标 | 产出 |
| --- | --- | --- |
| 7.1 | 安装 Multus（若未部署） | CRD 与 DaemonSet |
| 7.2 | 创建存储 NAD | 附加网络 |
| 7.3 | 部署 CSI 驱动 | PV 生命周期 |
| 7.4 | 创建 StorageClass 与 PVC | 可挂载卷 |
| 7.5 | 部署缓存组件 | 本地缓存 |
| 7.6 | 安装验收 | 验收记录 |

## 7.1  安装 Multus（若未部署）
若集群已部署 Multus（如与预训练集群共用），跳过本步并确认 CRD 存在。
kubectl get crd network-attachment-definitions.k8s.cni.cncf.io
kubectl -n kube-system get pods -l app=multus
*表 34  Multus 验收*
| 检查项 | 通过标准 |
| --- | --- |
| CRD | 存在 |
| DaemonSet | Running |

## 7.2  创建存储 NAD
以下示例把存储网卡 ens1f0 作为 net1 附加到 Pod，使用 host-local IPAM。设备名、网段与 MTU 按环境替换。
apiVersion: k8s.cni.cncf.io/v1
kind: NetworkAttachmentDefinition
metadata:
name: storage-net
namespace: default
spec:
config: |
{
"cniVersion": "1.0.0",
"name": "storage-net",
"type": "host-device",
"device": "ens1f0",
"ipam": {"type": "host-local", "subnet": "10.10.30.0/24"},
"mtu": 1500
}
*表 35  存储 NAD 验收*
| 检查项 | 通过标准 |
| --- | --- |
| NAD | storage-net 存在 |
| Pod 接口 | net1 存在 |
| 默认路由 | 仍在 eth0 |

## 7.3  部署 CSI 驱动
以 NFS CSI 为例（示例），其他后端替换为对应驱动与参数。安装后确认 Controller 与 Node 插件就绪。
helm repo add csi-nfs <CSI_NFS_REPO_URL>
helm install csi-nfs csi-nfs/csi-driver-nfs \
- namespace kube-system \
- set controller.replicas=2 \
- version <CSI_NFS_VERSION>
kubectl -n kube-system get pods -l app.kubernetes.io/name=csi-driver-nfs
kubectl get csidriver
*表 36  CSI 驱动验收*
| 检查项 | 通过标准 |
| --- | --- |
| Controller | Running |
| Node 插件 | 每节点 Running |
| CSIDriver | 已注册 |
| RBAC | 无权限错误 |

## 7.4  创建 StorageClass 与 PVC
创建 StorageClass 固化参数，并创建测试 PVC 验证绑定与挂载。
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
name: train-data
provisioner: nfs.csi.k8s.io
parameters:
server: <NFS_SERVER>
share: /<导出路径>
reclaimPolicy: Retain
volumeBindingMode: WaitForFirstConsumer
mountOptions:
- nfsvers=4.1
- hard
- 
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
name: test-pvc
namespace: train-test
spec:
accessModes: ["ReadWriteMany"]
resources:
requests:
storage: 100Gi
storageClassName: train-data
*表 37  StorageClass 与 PVC 验收*
| 检查项 | 通过标准 |
| --- | --- |
| StorageClass | 存在且参数正确 |
| PVC | Pending（等待消费者）或 Bound |
| 挂载 | Pod 内可读写 |
| 回收策略 | Retain |

## 7.5  部署缓存组件
缓存组件以 DaemonSet 运行，挂载本地 NVMe 目录作为缓存盘。以下为通用要点，具体以所选组件文档为准。
# 通用要点（示例）
# 1. DaemonSet 挂载 /mnt/cache（本地 NVMe）
# 2. 配置缓存目录与容量上限
# 3. 配置后端地址与凭据（Secret 注入）
# 4. 为训练 Pod 以 hostPath 或 PV 挂载缓存目录
kubectl -n kube-system get ds <CACHE_DS_NAME>
kubectl -n kube-system logs ds/<CACHE_DS_NAME> --tail=50
*表 38  缓存组件验收*
| 检查项 | 通过标准 |
| --- | --- |
| DaemonSet | Running |
| 缓存目录 | 已挂载且可写 |
| 容量 | 与配置一致 |
| 日志 | 无后端连接错误 |

## 7.6  安装验收
创建带 net1 注解并挂载 PVC 的测试 Pod，确认接口、路由、挂载与读写。
kubectl run storage-test -n train-test --image=<TEST_IMAGE> --restart=Never \
- overrides='<含 annotations.k8s.v1.cni.cncf.io/networks=storage-net 与 PVC 卷的 JSON>'
kubectl -n train-test exec storage-test -- ip route show default
kubectl -n train-test exec storage-test -- mount | grep /mnt/data
kubectl -n train-test exec storage-test -- dd if=/dev/zero of=/mnt/data/test.bin bs=1M count=1024 oflag=direct
*表 39  网络与存储组件安装验收矩阵*
| 验收项 | 操作 | 通过标准 |
| --- | --- | --- |
| Multus | get pods | Running |
| NAD | get nad | storage-net 存在 |
| CSI | get csidriver | 已注册 |
| PVC | get pvc | Bound |
| 挂载 | exec mount | 挂载点存在 |
| 读写 | exec dd | 写入成功 |
| 默认路由 | exec ip route | 经 eth0 |

# 8  实施步骤三：训练作业接入
本步骤把训练作业接入存储：Pod 挂载 PVC、配置 net1（如需）、设置 DataLoader 与检查点策略，并成组启动。
*表 40  作业接入步骤总览*
| 步骤 | 目标 | 产出 |
| --- | --- | --- |
| 8.1 | 参数清单 | 参数表 |
| 8.2 | Pod 多网络与 PVC | 可挂载的 Pod |
| 8.3 | 挂载参数与 DataLoader | 读取配置 |
| 8.4 | 检查点策略 | 写入配置 |
| 8.5 | 成组调度 | 作业整组启动 |
| 8.6 | 接入验收 | 验收记录 |

## 8.1  作业网络与存储参数清单
*表 41  参数清单*
| 参数 | 示例 | 来源 |
| --- | --- | --- |
| NAD 名称 | storage-net | 平台提供 |
| StorageClass | train-data | 平台提供 |
| 挂载路径 | /mnt/data、/mnt/ckpt | 作业模板 |
| 挂载选项 | nfsvers=4.1,hard | StorageClass |
| DataLoader 并发 | num_workers=8（示例） | 按存储能力 |
| 检查点目录 | /mnt/ckpt/<JOB>/step-<N> | 作业模板 |
| 拓扑域 | zone=rack-01 | 节点标签 |

## 8.2  Pod 多网络与 PVC
以下为训练 Worker Pod 片段：注解声明存储网络，卷声明 PVC 挂载到固定路径。如采用节点挂载 + bind，则去掉注解，使用 hostPath 或 CSI 的 bind 模式。
apiVersion: v1
kind: Pod
metadata:
name: train-worker-0
namespace: train
annotations:
k8s.v1.cni.cncf.io/networks: storage-net
spec:
restartPolicy: Never
nodeSelector:
nvidia.com/gpu.present: "true"
containers:
- name: worker
image: <TRAIN_IMAGE>
command: ["sleep", "3600"]
volumeMounts:
- name: data
mountPath: /mnt/data
readOnly: true
- name: ckpt
mountPath: /mnt/ckpt
volumes:
- name: data
persistentVolumeClaim:
claimName: train-data-pvc
readOnly: true
- name: ckpt
persistentVolumeClaim:
claimName: train-ckpt-pvc
*表 42  Pod 接入验收*
| 检查项 | 通过标准 |
| --- | --- |
| 注解 | networks 指向 storage-net |
| 接口 | net1 存在 |
| 默认路由 | 经 eth0 |
| 挂载 | /mnt/data 与 /mnt/ckpt 存在 |
| 权限 | 可读写（ckpt） |

## 8.3  挂载参数与 DataLoader
挂载参数影响吞吐与稳定性：NFS 建议 hard 挂载与合理 rsize/wsize，对象存储走 FUSE 时需关注缓存与并发；DataLoader 的 worker 数与预取按存储后端能力设置，避免打开过多文件句柄。
*表 43  挂载参数与读取配置*
| 项目 | 建议 | 说明 |
| --- | --- | --- |
| NFS 挂载 | nfsvers=4.1,hard | 避免软挂载丢数据 |
| rsize/wsize | 按后端建议 | 影响吞吐 |
| DataLoader worker | 按 CPU 与存储能力 | 过多会争抢 |
| 预取 | prefetch_factor 2-4（示例） | 吸收时延 |
| 文件句柄 | ulimit -n 提高 | 避免 too many open files |
| 本地缓存 | 开启 | 吸收热点 |

## 8.4  检查点策略
检查点采用异步分片写入：每个 rank 写自己的分片，由主 rank 或独立任务写元数据；写入窗口与训练步解耦，写入失败不影响训练步但需告警。
*表 44  检查点策略*
| 项目 | 策略 | 目的 |
| --- | --- | --- |
| 写入方式 | 异步、分片 | 不阻塞训练 |
| 目录 | 按作业与步数分层 | 易管理 |
| 频率 | 按步数或时间 | 平衡恢复点与开销 |
| 保留 | 保留最近 N 份 | 控制容量 |
| 校验 | 写入后校验摘要 | 可恢复 |
| 归档 | 转对象存储 | 降低文件系统压力 |

## 8.5  成组调度
训练作业要求所有 rank 同时启动。以下为 JobSet 片段（示例），配合 Kueue 或 Volcano 保证整组启动。
apiVersion: jobset.x-k8s.io/v1alpha2
kind: JobSet
metadata:
name: <JOB_NAME>
namespace: train
labels:
kueue.x-k8s.io/queue-name: <LOCAL_QUEUE>
spec:
suspend: true
replicatedJob:
- name: workers
replicas: 2
template:
spec:
template:
metadata:
annotations:
k8s.v1.cni.cncf.io/networks: storage-net
spec:
containers:
- name: worker
image: <TRAIN_IMAGE>
volumeMounts:
- {name: data, mountPath: /mnt/data, readOnly: true}
- {name: ckpt, mountPath: /mnt/ckpt}
volumes:
- name: data
persistentVolumeClaim: {claimName: train-data-pvc, readOnly: true}
- name: ckpt
persistentVolumeClaim: {claimName: train-ckpt-pvc}
*表 45  成组调度验收*
| 检查项 | 通过标准 |
| --- | --- |
| 整组启动 | 所有 rank 同时 Running |
| 配额不足 | 整组等待 |
| 部分失败 | 整组重试 |

## 8.6  接入验收
*表 46  作业接入验收矩阵*
| 验收项 | 操作 | 通过标准 |
| --- | --- | --- |
| 接口与路由 | ip addr / ip route | net1 存在，默认路由 eth0 |
| 挂载 | mount | 两个挂载点 |
| 读写 | dd / touch | data 只读、ckpt 可写 |
| 读取吞吐 | fio / 训练日志 | 达到目标（待实测） |
| 检查点 | 触发一次保存 | 异步完成，步时不抖 |

# 9  实施步骤四：灰度、扩容与回滚
## 9.1  灰度顺序
按“单命名空间 → 单节点池 → 全集群”的顺序灰度，每一级运行数据读取与检查点验证。
*表 47  灰度顺序与判据*
| 级别 | 范围 | 进入下一级的条件 |
| --- | --- | --- |
| L1 | 测试命名空间 | 挂载、读写、路由正确 |
| L2 | 单节点池 | 吞吐与检查点达标 |
| L3 | 全集群 | 监控与演练通过 |

## 9.2  存储扩容
存储扩容包括后端扩容与网络扩容。后端扩容由存储团队执行；网络扩容需保证存储 VLAN 与 Leaf 上联不收敛过度，并更新端口表。
*表 48  扩容检查清单*
| 检查项 | 通过标准 |
| --- | --- |
| 后端容量 | 满足增长 |
| VLAN | 仍独立 |
| 上联 | 收敛比在目标内 |
| 缓存 | 按节点数扩展 |
| 登记 | 端口表更新 |

## 9.3  变更窗口
StorageClass、CSI 驱动与挂载参数变更安排在训练低谷，变更前备份配置，变更后执行 10.2 与 10.3 的基准。
*表 49  变更窗口要求*
| 变更类型 | 窗口 | 回滚时间目标 |
| --- | --- | --- |
| StorageClass | 低谷，先测试命名空间 | 10 分钟 |
| CSI 驱动升级 | 低谷，逐节点 | 30 分钟 |
| 挂载参数 | 低谷，重建 Pod | 20 分钟 |
| 存储后端 | 由存储团队安排 | 按存储预案 |

## 9.4  回滚步骤
回滚以恢复上一份配置为原则：StorageClass 与 PVC 用 GitOps 回退；CSI 驱动用 rollout undo；挂载参数变更通过重建 Pod 生效。
git revert <COMMIT> && git push
argocd app sync <APP_NAME>
kubectl -n kube-system rollout undo ds/<CSI_NODE_DS>
kubectl -n train rollout restart jobset/<JOB_NAME>   # 重建 Pod（示例）
*表 50  回滚验收*
| 检查项 | 通过标准 |
| --- | --- |
| StorageClass | 恢复 |
| PVC | 仍可挂载 |
| Pod | 重建后正常 |
| 吞吐 | 恢复到变更前 |

## 9.5  验收
*表 51  灰度与回滚验收*
| 场景 | 操作 | 通过标准 |
| --- | --- | --- |
| 灰度 L1 | 测试命名空间 | 全部检查通过 |
| 灰度 L3 | 全集群 | 监控稳定 |
| 扩容 | 新节点/新存储 | 吞吐达标 |
| 回滚 | 撤销变更 | 恢复 |

# 10  验证、压测与演练
验证分为挂载、带宽、数据加载、检查点与故障五类，每类给出命令与通过标准。
## 10.1  验证矩阵
*表 52  验证矩阵*
| 层级 | 工具 | 指标 | 通过标准（示例） |
| --- | --- | --- | --- |
| 挂载 | mount / dd | 成功 | 可读写 |
| 带宽 | fio / s3 工具 | MB/s、IOPS | 达到后端约定比例 |
| 数据加载 | 训练日志 | samples/s | 满足训练 |
| 检查点 | 计时 | 写入窗口 | 在目标内 |
| 故障 | 断网 / 后端故障 | 恢复时间 | 在目标内 |

## 10.2  存储基准
在 Pod 内对挂载点执行顺序读写与随机读写，记录多轮结果；对象存储使用对应工具测试上传下载。
# 顺序读 / 顺序写（Pod 内）
fio -name=seqread -filename=/mnt/data/fio.bin -rw=read -bs=1M -size=8G -direct=1 -iodepth=16
fio -name=seqwrite -filename=/mnt/ckpt/fio.bin -rw=write -bs=1M -size=8G -direct=1 -iodepth=16
# 随机读（元数据与小文件）
fio -name=randread -filename=/mnt/data/fio.bin -rw=randread -bs=4k -size=8G -direct=1 -iodepth=32
# 对象存储（示例，使用所选工具）
# <S3_TOOL> cp --endpoint https://<S3_ENDPOINT> /mnt/data/test.bin s3://<BUCKET>/test.bin
*表 53  存储基准记录模板*
| 项目 | 记录内容 |
| --- | --- |
| 时间 | 日期与窗口 |
| 挂载点与后端 | PV、StorageClass |
| 吞吐 | MB/s（多轮中位数） |
| IOPS / 时延 | 随机读 |
| 异常 | 超时、重试 |

## 10.3  数据加载吞吐
用训练框架的 DataLoader 跑固定步数，记录每秒样本数与 CPU、网络利用率，确认 GPU 不因数据等待而空转。
# 训练日志中的数据加载指标（示例）
# samples/s = 全局批大小 × 每秒步数
# 观察 GPU 利用率与 DataLoader 等待时间
# 节点侧观察存储网卡吞吐
sar -n DEV 1 10 | grep <存储网卡名>
*表 54  数据加载判读*
| 现象 | 可能原因 | 排查方向 |
| --- | --- | --- |
| GPU 等待 | 读取吞吐不足 | 存储带宽、worker 数 |
| 吞吐波动 | 元数据或缓存冷 | 缓存命中、元数据 |
| 文件句柄错误 | 并发过多 | ulimit、worker 数 |
| 挂载卡住 | 网络或后端异常 | DNS、链路、后端 |

## 10.4  检查点演练
触发一次完整检查点保存与恢复，记录写入窗口、校验结果与恢复耗时。
*表 55  检查点演练记录*
| 指标 | 记录方式 | 通过标准 |
| --- | --- | --- |
| 写入窗口 | 计时 | 在目标内 |
| 校验 | 摘要比对 | 一致 |
| 恢复耗时 | 计时 | 在目标内 |
| 训练步时 | 日志 | 无明显抖动 |

## 10.5  故障演练
在非生产集群演练存储链路中断、后端节点故障与 DNS 故障，观察 Pod 行为与恢复时间。
*表 56  故障演练场景*
| 场景 | 操作 | 观察项 | 通过标准 |
| --- | --- | --- | --- |
| 存储链路断开 | shutdown 端口 | 挂载是否卡住 | 按 hard 挂载恢复 |
| 后端节点故障 | 下线节点 | 读写是否继续 | 由后端冗余保证 |
| DNS 故障 | 停止 CoreDNS | 新 Pod 挂载 | 有本地缓存或告警 |
| 缓存盘满 | 填充缓存 | 命中率 | 自动淘汰 |

# 11  监控告警与日常运维
## 11.1  指标体系
监控覆盖存储后端、节点存储网络、挂载状态与训练读取四层。指标名称以目标版本为准。
*表 57  指标体系*
| 层级 | 指标 | 来源 |
| --- | --- | --- |
| 存储后端 | 带宽、IOPS、时延、容量 | 存储监控 |
| 节点网络 | 存储网卡带宽、丢包、重传 | node_exporter |
| 挂载 | 挂载状态、挂载时延 | 自定义 exporter |
| 缓存 | 命中率、容量 | 缓存组件 |
| 训练 | samples/s、等待时间 | 训练日志 |

## 11.2  PromQL 示例
# 存储网卡接收带宽（示例）
rate(node_network_receive_bytes_total{device=~"ens1f0|net1"}[5m]) * 8 / 1e6
# 存储网卡丢包（示例）
rate(node_network_receive_drop_total{device=~"ens1f0"}[5m])
# 挂载不可用（示例，自定义指标）
count(storage_mount_ok{namespace="train"} == 0)
# PVC 使用率（示例，kubelet volume 指标）
kubelet_volume_stats_used_bytes / kubelet_volume_stats_capacity_bytes
*表 58  看板建议*
| 看板 | 内容 | 受众 |
| --- | --- | --- |
| 存储网络 | 带宽、丢包、时延 | 存储/网络工程师 |
| 训练读取 | samples/s、等待 | 训练研发 |
| 容量 | PVC 使用率 | 运维 |

## 11.3  告警规则
*表 59  告警规则*
| 告警 | 条件（示例） | 级别 |
| --- | --- | --- |
| 挂载失败 | Pod 挂载错误持续 | 高 |
| 存储网卡丢包 | 速率高于阈值 | 中 |
| PVC 接近满 | 使用率高于阈值 | 中 |
| 缓存命中率低 | 低于阈值 | 低 |
| 训练等待 | GPU 等待时间升高 | 中 |
| DNS 失败 | 解析失败率升高 | 中 |

## 11.4  日常巡检
*表 60  巡检清单*
| 频率 | 项目 | 通过标准 |
| --- | --- | --- |
| 每日 | 挂载状态 | 无失败 |
| 每日 | 丢包与重传 | 无增长 |
| 每周 | PVC 容量 | 有余量 |
| 每周 | 缓存命中率 | 稳定 |
| 每月 | 存储基准 | 不低于基线 |

## 11.5  排障命令
按“挂载 → 链路 → 后端 → 读取”的顺序排查。
# 挂载
mount | grep /mnt
nfsstat -m
kubectl describe pvc <PVC_NAME>
# 链路
ip -s link show <存储网卡名>
ethtool -S <存储网卡名> | grep -iE "err|drop"
# 后端
showmount -e <NFS_SERVER>
ceph -s   # 示例
# 读取
cat /proc/loadavg
cat /proc/<PID>/io
*表 61  常见故障与处置*
| 现象 | 可能原因 | 处置 |
| --- | --- | --- |
| PVC Pending | 无 StorageClass 或拓扑不匹配 | 检查 SC 与节点标签 |
| 挂载失败 | CSI 权限或后端不可达 | 看 CSI 日志 |
| 读取慢 | 缓存冷或带宽不足 | 预热缓存、调 worker |
| 检查点慢 | 后端限速或并发高 | QoS 与并发调整 |
| 解析失败 | DNS 配置 | NodeLocal / hostAliases |

# 12  安全、多租户与合规
## 12.1  隔离模型
训练集群的隔离以命名空间与 PVC 权限为主，网络层以 NetworkPolicy 限制 net0，存储层以目录配额与凭据隔离。net1 若启用，需在存储端配置 ACL。
*表 62  隔离模型*
| 层 | 手段 | 覆盖范围 |
| --- | --- | --- |
| Kubernetes | 命名空间、RBAC、ResourceQuota | 控制面与资源 |
| 网络 | NetworkPolicy | net0 |
| 存储 | 目录配额、凭据、ACL | 数据 |
| 身份 | ServiceAccount、Secret | 凭据 |

## 12.2  准入策略
通过准入策略强制训练 Pod 使用指定 StorageClass、挂载点路径与网络注解，禁止 hostNetwork 与特权容器。
*表 63  准入策略清单*
| 策略 | 规则 | 目的 |
| --- | --- | --- |
| 禁止 hostNetwork | Pod 不得 hostNetwork | 避免绕过 CNI |
| 禁止特权 | 不允许 privileged | 最小权限 |
| StorageClass 白名单 | 只允许平台 SC | 防止随意使用后端 |
| 注解校验 | 训练 Pod 必须含 networks 注解 | 保证存储网络 |

## 12.3  密钥与凭据
存储凭据通过 Secret 或外部密钥管理注入，CSI 驱动的凭据放在 driver 的 Secret 中，禁止写入 StorageClass 参数或镜像。
## 12.4  审计与留痕
对 StorageClass、PVC、CSI 驱动配置的变更保留审计记录；训练作业的挂载与网络参数纳入作业审计。保留期按组织合规要求执行。
*表 64  审计记录要求*
| 对象 | 记录内容 | 保留 |
| --- | --- | --- |
| StorageClass | 变更前后 | 按合规 |
| PVC | 创建、扩容、删除 | 按合规 |
| 作业 | 挂载与网络参数 | 按合规 |

## 12.5  安全验收
*表 65  安全验收清单*
| 验收项 | 通过标准 |
| --- | --- |
| NetworkPolicy | 默认拒绝 |
| 准入 | 违规 Pod 被拒绝 |
| 凭据 | 无明文 |
| 配额 | 超限被拒绝 |

# 13  风险、预案与演进
## 13.1  风险登记
*表 66  风险登记表*
| 风险 | 影响 | 概率 | 应对 |
| --- | --- | --- | --- |
| 默认路由漂移到 net1 | 镜像与 apiserver 不通 | 中 | NAD 不设默认路由、逐 Pod 校验 |
| 检查点突发 | 数据读取被挤占 | 高 | QoS 与并发限制 |
| 缓存冷启动 | 首轮吞吐低 | 高 | 预热与预取 |
| PVC 扩容失败 | 作业中断 | 低 | 提前扩容与监控 |
| DNS 解析慢 | Pod 启动慢 | 中 | NodeLocal DNSCache |
| 存储后端故障 | 读写失败 | 低 | 后端冗余与演练 |

## 13.2  故障预案
*表 67  故障预案*
| 场景 | 处置 | 恢复目标 |
| --- | --- | --- |
| 挂载失败 | 检查 CSI 与后端、重建 Pod | 30 分钟 |
| 存储网卡故障 | 切换链路、更换网卡 | 按冗余 |
| 后端不可用 | 切换备用后端或暂停作业 | 按存储预案 |
| PVC 满 | 扩容或清理 | 1 小时 |
| DNS 故障 | 恢复 CoreDNS 或使用 hostAliases | 30 分钟 |

## 13.3  排障速查
*表 68  排障速查表*
| 现象 | 首选命令 | 下一步 |
| --- | --- | --- |
| PVC Pending | kubectl describe pvc | 检查 SC 与拓扑 |
| 挂载失败 | kubectl describe pod | 看 CSI 日志 |
| 读取慢 | fio | 检查缓存与带宽 |
| 检查点慢 | 计时与后端监控 | 检查 QoS |
| 解析失败 | nslookup | 检查 DNS |

## 13.4  演进路线
*表 69  演进路线*
| 阶段 | 内容 | 前提 |
| --- | --- | --- |
| 近期 | 基线稳定、监控完善 | 首轮验证通过 |
| 中期 | 缓存预热与数据编排自动化 | 缓存组件就绪 |
| 远期 | 跨集群数据联邦 | 需求明确 |

# 14  附录
## 14.1  术语表
*表 70  术语表*
| 术语 | 说明 |
| --- | --- |
| CSI | 容器存储接口 |
| PV / PVC | 持久卷与声明 |
| StorageClass | 存储类模板 |
| Multus | 多网络插件 |
| NAD | NetworkAttachmentDefinition |
| DataLoader | 训练数据加载器 |
| QoS | 服务质量控制 |

## 14.2  端口清单
*表 71  端口清单（示例）*
| 用途 | 端口 | 方向 |
| --- | --- | --- |
| NFS | 2049/tcp | 节点到存储 |
| S3 / 对象存储 | 443/tcp | 节点到存储 |
| Ceph | 3300、6789/tcp | 节点到存储 |
| apiserver | 6443/tcp | 节点到控制面 |
| 镜像仓库 | 443/tcp | 节点到仓库 |

## 14.3  检查清单
*表 72  上线检查清单*
| 阶段 | 检查项 | 证据 |
| --- | --- | --- |
| 准备 | 存储网络、连通、内核 | 6.x 记录 |
| 部署 | Multus、NAD、CSI、SC | 7.x 记录 |
| 接入 | Pod、挂载、检查点 | 8.x 记录 |
| 验证 | 基准、演练 | 10.x 记录 |
| 运维 | 监控、告警、巡检 | 11.x 记录 |

## 14.4  撰写与评审指引
本系列文档的章节结构固定为：元信息、摘要、背景与需求、总体架构、详细设计、组件配置、实施步骤、灰度回滚、验证演练、监控运维、安全合规、风险演进、附录。评审时按“结论是否可验证、步骤是否可执行、风险是否闭合”三项逐章核对；实测数据由使用团队补充后签收。
*表 73  本系列三份文档的分工*
| 文档 | 网络重点 | 主要流量 |
| --- | --- | --- |
| 预训练集群网络 | RDMA 参数同步、无损网络、拓扑调度 | 东西向集合通信 |
| 训练集群网络 | 存储接入、数据与检查点、隔离 | 南北向存储 |
| 推理集群网络 | 入口网关、负载均衡、长连接与 KV 传输 | 南北向请求 |
