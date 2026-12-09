集群网络连通性检查
==================

检查目的
--------

覆盖 Pod 间通信、Service 转发与 DNS 解析三条链路。网络类故障占运行期故障的
比重高，且表象（超时、连不上）与根因（CNI、kube-proxy、CoreDNS）距离远，
需要按固定顺序逐层排查。

检查步骤
--------

1. 部署巡检用双副本测试 Pod：

   .. code-block:: bash

      kubectl run net-check --image=busybox:1.36 --restart=Never \
        --overrides='{"spec":{"nodeName":"<node-a>"}}' -- sleep 3600
      kubectl run net-check2 --image=busybox:1.36 --restart=Never \
        --overrides='{"spec":{"nodeName":"<node-b>"}}' -- sleep 3600

2. 跨节点 Pod 直连（验证 CNI 隧道）：

   .. code-block:: bash

      kubectl exec net-check -- ping -c 3 <pod2-ip>

3. ClusterIP 转发（验证 kube-proxy 规则）：

   .. code-block:: bash

      kubectl exec net-check -- wget -qO- --timeout=3 http://kube-dns.kube-system.svc:8080/healthz

4. DNS 解析（验证 CoreDNS 链路）：

   .. code-block:: bash

      kubectl exec net-check -- nslookup kubernetes.default.svc.cluster.local

5. 检查 CoreDNS 自身状态：

   .. code-block:: bash

      kubectl get pods -n kube-system -l k8s-app=kube-dns
      kubectl logs -n kube-system -l k8s-app=kube-dns --tail=20

分层判定
--------

.. list-table::
   :header-rows: 1
   :widths: 26 37 37

   * - 层级
     - 通过标准
     - 失败时的排查方向
   * - Pod 直连
     - ping 通且丢包 0
     - CNI 插件状态、VXLAN/IPIP 隧道、节点防火墙
   * - Service 转发
     - wget 返回 ok
     - iptables/IPVS 规则、endpoints 是否为空
   * - DNS 解析
     - 返回 ClusterIP
     - CoreDNS 副本、上游转发、NodeLocal DNSCache

Endpoints 为空快速定位
----------------------

.. note::

   Service 通、Pod 直连通，但业务报连接拒绝，多半是 Selector 匹配不到 Pod
   或就绪探针失败导致 endpoints 为空。

.. code-block:: bash

   kubectl get endpoints <svc-name> -n <namespace>
   kubectl get pods -n <namespace> -l '<selector-from-svc>' -o wide

清理测试资源
------------

巡检结束后删除测试 Pod，避免残留干扰镜像安全扫描：

.. code-block:: bash

   kubectl delete pod net-check net-check2 --force --grace-period=0
