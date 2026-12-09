网关与路由巡检
==============

检查目的
--------

LiteLLM 网关承载统一路由、限流、故障转移与成本核算。巡检目标是确认三条链路可用：请求路由正确、fallback 生效、预算与限流策略符合配置预期。

前置条件
--------

- LiteLLM Proxy 已部署并接入 Prometheus
- 具备 LiteLLM 管理接口访问凭据
- 已知当前生效的路由配置版本（config.yaml）

检查步骤
--------

1. 网关健康端点
~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   curl -s http://litellm-gateway:4000/health/liveliness
   curl -s http://litellm-gateway:4000/health/readiness | jq '.healthy_count, .unhealthy_count'

判定标准：liveliness 返回 `I'm alive!`；readiness 中 `unhealthy_count` 为 0。存在不健康后端时，确认其是否已在路由配置中被摘除。

2. 路由分布巡检
~~~~~~~~~~~~~~~~~~

.. code-block:: text

   sum by (model) (rate(litellm_proxy_requests_total[15m]))

判定标准：

- 各模型请求比例与业务预期一致
- 指向同一后端的请求集中于单副本时检查负载均衡策略
- 出现预期外模型名称时排查是否为回退路由误触发

3. Fallback 触发巡检
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   increase(litellm_proxy_fallback_calls_total[24h])

判定标准：

.. list-table::
   :header-rows: 1

   * - 触发量
     - 状态
     - 处置
   * - 0
     - 正常
     - 无需操作
   * - 偶发且目标后端健康
     - 关注
     - 记录触发原因（超时/5xx），观察复现频率
   * - 持续增长
     - 异常
     - 主后端按推理服务巡检流程排查，必要时手动摘除

4. 限流与错误码巡检
~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   sum by (code) (rate(litellm_proxy_request_status_code_total[15m]))

判定标准：

- 429 比例低于 1%：正常；升高时核对触发的是网关限流还是上游配额
- 5xx 集中于单一后端：摘除该后端并保留现场
- 401/403 突增：立即排查凭据泄露或配置回滚事件

5. 成本与预算巡检
~~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   curl -s -H "Authorization: Bearer <admin-key>" \
     http://litellm-gateway:4000/spend/view | jq '.[:5]'

判定标准：

- 各团队/密钥花费未超出月度预算的 80%
- 接近预算的条目确认预算告警已配置
- 出现异常大额调用时核对调用方身份与请求量曲线

巡检记录要求
------------

- fallback 触发记录需附时间点与主后端当时的指标快照
- 限流调整属于变更操作，需在变更单中注明影响密钥与生效时间
- 成本异常项当日完成归属确认
