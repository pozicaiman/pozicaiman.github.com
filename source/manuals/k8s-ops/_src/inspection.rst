日常巡检
========

巡检目标
--------

每日值班开始前完成一轮集群巡检，确认控制面、节点与关键工作负载处于健康状态。

巡检项与判定标准
----------------

.. list-table::
   :header-rows: 1
   :widths: 24 36 40

   * - 巡检项
     - 执行命令
     - 判定标准
   * - 节点状态
     - ``kubectl get nodes -o wide``
     - 全部 ``Ready``，无 ``NotReady`` / ``SchedulingDisabled``
   * - 控制面组件
     - ``kubectl get pods -n kube-system``
     - 核心组件均 ``Running``，重启次数无持续增长
   * - 异常 Pod
     - ``kubectl get pods -A --field-selector=status.phase!=Running``
     - 无长时间 ``Pending`` / ``CrashLoopBackOff``
   * - 节点资源
     - ``kubectl top nodes``
     - CPU / 内存使用率低于 80%
   * - 存储容量
     - ``kubectl get pv``
     - 无 ``Released`` / ``Failed`` 状态的 PV

快速巡检脚本
------------

.. code-block:: bash

   #!/usr/bin/env bash
   set -euo pipefail

   echo "== 节点状态 =="
   kubectl get nodes -o wide

   echo "== 非 Running Pod =="
   kubectl get pods -A --field-selector=status.phase!=Running

   echo "== 节点资源 =="
   kubectl top nodes

.. warning::

   ``kubectl top`` 依赖 metrics-server。若命令报错，先确认 metrics-server 是否正常，
   再判断是否为节点资源异常。

巡检记录
--------

巡检结果记录到值班表，异常项需附带截图与处置链接，便于复盘。
