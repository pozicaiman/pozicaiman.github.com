GPU 资源巡检
================

检查目的
--------

GPU 是推理集群最稀缺的资源。本巡检关注四类问题：硬件故障（XID 错误）、显存泄漏、利用率水位异常与温度功耗越限，目标是把硬件级异常在影响业务前发现。

前置条件
--------

- 集群已部署 NVIDIA GPU Operator 与 DCGM Exporter
- Prometheus 已抓取 `DCGM_FI_*` 指标
- 执行节点具备 `kubectl` 集群管理员权限

检查步骤
--------

1. GPU 资源分配水位
~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   kubectl get nodes -o json | jq -r '.items[] | select(.status.allocatable."nvidia.com/gpu") | [.metadata.name, .status.allocatable."nvidia.com/gpu", (.status.allocatable."nvidia.com/gpu" | tostring)] | @tsv'

预期输出：每个 GPU 节点一行，allocatable 数量与节点实际卡数一致。数量为 0 或缺失说明 GPU 插件未就绪。

2. XID 硬件错误检查
~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   kubectl logs -n gpu-operator -l app=nvidia-dcgm-exporter --tail=50 | grep -i xid

或在 Prometheus 中查询近 24 小时 XID 事件：

.. code-block:: text

   increase(DCGM_FI_DEV_XID_ERRORS[24h]) > 0

判定标准：

.. list-table::
   :header-rows: 1

   * - XID 错误码
     - 含义
     - 处置动作
   * - 48
     - 双位 ECC 错误
     - 排水节点，GPU 重置，仍复现则报修
   * - 79
     - GPU 从总线掉落
     - 立即排水，重启节点，检查 PCIe 供电
   * - 31
     - GPU MMU 故障
     - 排水后重启，观察是否复现
   * - 43
     - GPU 进程被终止
     - 排查容器 OOM，无需硬件操作
   * - 13
     - 显存越界（应用侧）
     - 排查推理进程，非硬件故障

3. 显存泄漏判定
~~~~~~~~~~~~~~~~~~

.. code-block:: text

   DCGM_FI_DEV_FB_USED / DCGM_FI_DEV_FB_TOTAL > 0.9

连续 30 分钟高于 90% 且请求量平稳（对比 `vllm:num_requests_running` 无增长），判定为显存泄漏：

- 确认泄漏 Pod：`kubectl top pod --containers | sort -k3 -h | head`
- 重启泄漏 Pod：`kubectl delete pod <pod> -n <ns>`，Pod 重建后观察是否复现
- 复现则采集 `py-spy dump` 或开启 vLLM 的 `--debug` 日志上报

4. 利用率与温度功耗水位
~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   avg by (instance) (DCGM_FI_DEV_GPU_UTIL)
   max by (instance) (DCGM_FI_DEV_GPU_TEMP)
   max by (instance) (DCGM_FI_DEV_POWER_USAGE)

判定标准：

.. list-table::
   :header-rows: 1

   * - 指标
     - 正常区间
     - 越限处置
   * - GPU 利用率
     - 40% ~ 85%
     - 长期低于 10% 检查是否存在空闲副本；持续 95% 以上评估扩容
   * - GPU 温度
     - 低于 83°C
     - 越限检查机房散热与风扇，必要时降频限流
   * - 功耗
     - 低于 TDP 的 95%
     - 接近 TDP 且温度同步越限时优先处理散热

巡检记录要求
------------

- XID 事件必须登记硬件台账并附 `nvidia-smi -q` 输出截图
- 显存泄漏处置需保留 Pod 名、镜像版本与复现时间线
- 所有越限项按「当日闭环 / 排期处置」标注责任人与期限
