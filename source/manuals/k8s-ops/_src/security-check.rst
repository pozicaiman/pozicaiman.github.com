安全合规检查
============

检查目的
--------

定期确认集群没有偏离安全基线：不存在裸跑特权容器、越权 RBAC 绑定、
过期镜像与暴露的危险端口。本页命令无需额外安装组件，适合纳入周检。

容器运行时安全
--------------

1. 扫描特权与敏感挂载的 Pod：

   .. code-block:: bash

      kubectl get pods -A -o json | python3 -c "
      import json,sys
      for p in json.load(sys.stdin)['items']:
          for c in p['spec'].get('containers', []):
              sc = c.get('securityContext', {})
              risky = sc.get('privileged') or sc.get('allowPrivilegeEscalation') is not False
              hostpath = any(v.get('hostPath') for v in p['spec'].get('volumes', []))
              if risky or hostpath:
                  print(p['metadata']['namespace'], p['metadata']['name'], c['name'])
      "

2. 确认异常结果都是受控白名单（监控 agent、CNI、设备插件等）。

镜像与镜像源
------------

.. list-table::
   :header-rows: 1
   :widths: 34 66

   * - 检查项
     - 执行方式
   * - 非信任镜像源
     - ``kubectl get pods -A -o jsonpath='{range .items[*]}{.spec.containers[*].image}{\"\\n\"}{end}'' | grep -v <内部 registry 域名>``
   * - 使用 latest 标签
     - 上述输出追加 ``| grep -E ':latest$|:[^/]*$'`` 逐条确认
   * - 镜像漏洞扫描
     - 周期任务调用 trivy/grype 扫描 registry，高危镜像阻断发布

RBAC 最小权限
-------------

1. 列出集群角色绑定中的异常主体：

   .. code-block:: bash

      kubectl get clusterrolebindings -o json | python3 -c "
      import json,sys
      for b in json.load(sys.stdin)['items']:
          for s in b.get('subjects', []):
              if s.get('kind') in ('User','Group') and s.get('name') == 'system:anonymous':
                  print('匿名绑定:', b['metadata']['name'])
      "

2. 检查是否残留 ``cluster-admin`` 的过度授权：

   .. code-block:: bash

      kubectl get clusterrolebindings -o jsonpath='{range .items[?(@.roleRef.name==\"cluster-admin\")]}{.metadata.name}{\"\\n\"}{end}'

3. 匿名访问必须关闭：

   .. code-block:: bash

      # apiserver 启动参数中 anonymous-auth 应为 true（认证入口）但
      # system:anonymous 不应绑定任何写权限角色
      kubectl get clusterrolebinding system:anonymous -o jsonpath='{.roleRef}'

网络暴露面
----------

.. warning::

   ``hostPort``、``hostNetwork`` 与 NodePort 会绕过 NetworkPolicy 的部分约束，
   周检中必须核对清单与变更记录一致。

.. code-block:: bash

   # hostNetwork / hostPort 清单
   kubectl get pods -A -o json | python3 -c "
   import json,sys
   for p in json.load(sys.stdin)['items']:
       hn = p['spec'].get('hostNetwork')
       hp = [(c['name'], [port.get('hostPort') for port in c.get('ports',[]) if port.get('hostPort')]) for c in p['spec'].get('containers',[])]
       if hn or any(x[1] for x in hp):
           print(p['metadata']['namespace'], p['metadata']['name'], 'hostNetwork:', bool(hn), hp)
   "

   # 危险 NodePort 段（如 etcd 2379、kubelet 10250 被误发布）
   kubectl get svc -A -o jsonpath='{range .items[*]}{.metadata.namespace}/{.metadata.name} {.spec.type} {.spec.ports[*].nodePort}{\"\\n\"}{end}' | grep -E '2379|10250|10252'

整改闭环
--------

1. 巡检发现项登记到安全台账，标注风险等级与责任团队。
2. 高危项（匿名绑定、过期镜像）24 小时内整改；中危项排期至下个迭代。
3. 白名单项每季度复核一次，已下线的组件及时摘除。
