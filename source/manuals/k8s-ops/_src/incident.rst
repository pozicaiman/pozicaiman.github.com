常见故障处置
============

Pod 一直 Pending
----------------

**现象**：Pod 处于 ``Pending``，``kubectl describe pod`` 的 Events 中出现
``Insufficient cpu``、``node(s) had taint`` 或 ``no nodes available``。

**处置步骤**：

1. 查看调度失败原因：

   .. code-block:: bash

      kubectl describe pod <pod-name> -n <namespace> | sed -n '/Events/,$p'

2. 核对资源请求与节点可分配资源：

   .. code-block:: bash

      kubectl describe node <node-name> | sed -n '/Allocated resources/,$p'

3. 按原因处理：

   - 资源不足：扩容节点或下调 ``requests``
   - 污点排斥：确认是否需要为该工作负载添加 ``tolerations``
   - 亲和性冲突：检查 ``nodeSelector`` / ``affinity`` 配置

Pod 频繁重启
------------

**现象**：``RESTARTS`` 持续增长，状态在 ``Running`` 与 ``CrashLoopBackOff`` 之间切换。

**处置步骤**：

1. 查看上一次容器退出原因：

   .. code-block:: bash

      kubectl logs <pod-name> -n <namespace> --previous

2. 查看退出码与探针配置：

   .. code-block:: bash

      kubectl get pod <pod-name> -n <namespace> -o jsonpath='{.status.containerStatuses[*].lastState}'

3. 常见原因与处理：

   .. list-table::
      :header-rows: 1
      :widths: 30 70

      * - 原因
        - 处理
      * - 应用启动即退出
        - 检查配置、依赖服务连通性
      * - 存活探针过严
        - 放宽 ``initialDelaySeconds`` / ``failureThreshold``
      * - OOMKilled
        - 提高内存 ``limits`` 或排查内存泄漏

回滚变更
--------

变更引发故障时，优先回滚到上一个可用版本：

.. code-block:: bash

   kubectl rollout undo deployment/<name> -n <namespace>
   kubectl rollout status deployment/<name> -n <namespace>

.. note::

   回滚前确认数据库等有状态依赖是否存在不可逆变更，避免回滚后数据不兼容。
