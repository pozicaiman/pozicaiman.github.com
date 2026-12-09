证书到期检查
============

检查目的
--------

kubeadm 集群的证书默认有效期为 1 年，证书过期会导致 kube-apiserver 拒绝连接、
节点无法心跳、组件全部失联。本检查项用于提前发现 90 天内即将到期的证书。

前置条件
--------

- 在控制面节点执行，具备 root 权限
- ``kubeadm`` 版本与集群初始化版本一致

检查步骤
--------

1. 查看全部证书到期时间：

   .. code-block:: bash

      kubeadm certs check-expiration

2. 预期输出中关注 ``EXPIRES`` 列与 ``RESIDUAL TIME`` 列：

   .. code-block:: text

      CERTIFICATE                EXPIRES                  RESIDUAL TIME
      admin.conf                 Dec 07, 2027 09:00 UTC   364d
      apiserver                  Dec 07, 2027 09:00 UTC   364d
      apiserver-etcd-client      Dec 07, 2027 09:00 UTC   364d

3. 单独验证 kubelet 证书轮换（kubelet 证书由 kubelet 自动轮换，不随 kubeadm 管理）：

   .. code-block:: bash

      openssl x509 -in /var/lib/kubelet/pki/kubelet-client-current.pem -noout -enddate

判定标准
--------

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - 剩余有效期
     - 处置动作
   * - 大于 90 天
     - 正常，记录检查结果
   * - 30 ~ 90 天
     - 排期安排证书续期变更窗口
   * - 小于 30 天
     - 立即续期，并通知值班组
   * - 已过期
     - 按故障处置，续期后重启控制面组件

证书续期
--------

.. warning::

   续期前必须备份 ``/etc/kubernetes/pki`` 目录。续期后需逐台重启控制面静态 Pod，
   多控制面集群必须逐节点操作，避免集群同时不可用。

.. code-block:: bash

   # 备份
   cp -r /etc/kubernetes/pki /etc/kubernetes/pki.bak.$(date +%Y%m%d)

   # 续期全部证书（不会更新 kubelet.conf 中由 bootstrap 签发的证书）
   kubeadm certs renew all

   # 重启控制面组件使新证书生效
   crictl ps -A --name kube-apiserver -q | xargs crictl stop

常见问题
--------

- **RESIDUAL TIME 为 <none>**：证书已过期，组件可能仍以缓存凭据运行，重启后会立即失联，先续期再重启。
- **CA 过期**：CA 证书过期必须按社区流程轮换整个信任链，工作量远大于普通证书，务必在到期 180 天前启动。
