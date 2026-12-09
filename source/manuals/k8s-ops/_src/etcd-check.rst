etcd 集群健康检查
=================

检查目的
--------

etcd 存储集群全部状态数据，响应变慢或磁盘告警会直接拖垮 apiserver。本检查项
关注成员健康、读写延迟、告警与容量水位。

检查步骤
--------

1. 确认 etcd Pod 全部运行：

   .. code-block:: bash

      kubectl get pods -n kube-system -l component=etcd -o wide

2. 进入 etcd 容器检查成员列表与端点健康：

   .. code-block:: bash

      ETCDCTL_API=3 etcdctl \
        --endpoints=https://127.0.0.1:2379 \
        --cacert=/etc/kubernetes/pki/etcd/ca.crt \
        --cert=/etc/kubernetes/pki/etcd/server.crt \
        --key=/etc/kubernetes/pki/etcd/server.key \
        endpoint health

3. 检查成员间同步状态与告警：

   .. code-block:: bash

      etcdctl endpoint status --cluster -w table
      etcdctl alarm list

4. 检查压缩水位与 DB 大小：

   .. code-block:: bash

      etcdctl endpoint status -w json | \
        python3 -c "import json,sys; [print(r['status']['dbSizeInUse']/1024/1024, 'MiB, revision:', r['header']['revision']) for r in json.load(sys.stdin)]"

判定标准
--------

.. list-table::
   :header-rows: 1
   :widths: 28 32 40

   * - 检查项
     - 判定标准
     - 异常处理
   * - 端点健康
     - 全部成员 ``true``
     - 单成员异常先查磁盘 IO 与网络，再查 raft 日志
   * - DB 大小
     - 低于配额 8 GiB 的 70%
     - 超限前执行压缩 + 碎片整理
   * - alarm
     - ``alarm list`` 为空
     - ``NOSPACE`` 告警见下方处置
   * - 一致性索引
     - 各成员 raft index 差值小
     - 持续落后成员逐出后重新加入

DB 超限处置
-----------

.. warning::

   碎片整理期间 etcd 会短暂卡顿，逐成员执行，确认集群健康后再处理下一台。

.. code-block:: bash

   # 1. 压缩历史（保留最近 5 个修订版本窗口）
   etcdctl compact $(etcdctl endpoint status -w json | python3 -c "import json,sys; print(json.load(sys.stdin)[0]['header']['revision'])")

   # 2. 逐成员整理碎片
   etcdctl defrag --cluster

   # 3. 解除告警
   etcdctl alarm disarm

备份验证
--------

每日巡检同时验证快照任务是否成功，且快照可恢复：

.. code-block:: bash

   # 检查最新快照时间
   ls -lt /var/backups/etcd/ | head -3

   # 用快照做一致性校验（不落库）
   ETCDCTL_API=3 etcdctl snapshot status /var/backups/etcd/snapshot.db -w table
