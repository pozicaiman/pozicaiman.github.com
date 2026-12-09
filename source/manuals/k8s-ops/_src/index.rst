Kubernetes 集群运维操作手册
===========================

本手册面向值班 SRE 与平台运维人员，覆盖集群日常巡检、常见故障处置的标准化操作流程。

.. note::

   本手册由 Sphinx + Read the Docs 主题构建，随站点发布在 ``/manuals/k8s-ops/`` 路径下。
   手册内容与博客文章相互独立，可单独迭代和版本化。

适用范围
--------

- Kubernetes 1.26 及以上版本的自建集群
- 使用 containerd 作为容器运行时
- 已部署 Prometheus + Alertmanager 的监控体系

.. toctree::
   :maxdepth: 2
   :caption: 目录

   inspection
   cert-check
   etcd-check
   network-check
   security-check
   incident
