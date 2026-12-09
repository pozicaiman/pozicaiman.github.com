推理服务巡检
============

检查目的
--------

推理服务巡检关注用户可感知的三个质量维度：排队是否堆积、首 token 延迟是否超标、KV Cache 是否接近上限。vLLM 原生暴露 `/metrics` 端点，巡检以指标为主、日志为辅。

前置条件
--------

- vLLM Pod 以 `--disable-log-requests` 之外的标准参数运行，`/metrics` 可访问
- Prometheus 已配置 vLLM 的 ServiceMonitor
- 巡检基线：正常时段 TTFT P99 与排队长度的历史中位数

检查步骤
--------

1. 服务健康与副本就绪
~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   kubectl get pods -n llm-serving -l app=vllm -o wide
   kubectl exec -n llm-serving <vllm-pod> -- curl -s localhost:8000/health

预期：全部 Pod `Running` 且就绪探针通过，`/health` 返回 200。

2. 排队长度巡检
~~~~~~~~~~~~~~~~~~

.. code-block:: text

   vllm:num_requests_waiting

判定标准：

.. list-table::
   :header-rows: 1

   * - 排队请求数
     - 状态
     - 处置
   * - 持续为 0
     - 正常
     - 无需操作
   * - 短时 1 ~ 10 后回落
     - 可接受
     - 记录流量峰值时间点
   * - 持续大于 10
     - 异常
     - 扩容副本或下调 `max_num_seqs` 提升单请求吞吐

3. 首 token 延迟（TTFT）巡检
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   histogram_quantile(0.99, rate(vllm:time_to_first_token_seconds_bucket[5m]))

判定标准：

- TTFT P99 低于基线 1.5 倍：正常
- 超过基线 1.5 倍且排队为 0：优先检查 KV Cache 占用与预热状态
- 超过基线 3 倍：按容量故障处置，触发限流或扩容

4. KV Cache 占用巡检
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   vllm:gpu_cache_usage_perc

判定标准：

.. list-table::
   :header-rows: 1

   * - KV Cache 占用
     - 状态
     - 处置
   * - 低于 70%
     - 正常
     - 无需操作
   * - 70% ~ 90% 波动
     - 关注
     - 评估上下文长度分布，必要时开启 prefix caching
   * - 持续高于 90%
     - 异常
     - 提高 `gpu_memory_utilization`（需显存余量）或扩容

5. 请求成功率巡检
~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   sum(rate(vllm:e2e_request_latency_seconds_count[5m]))
     /
   sum(rate(vllm:request_success_total[5m]) + rate(vllm:request_error_total[5m]))

错误率高于 1% 时拉取近期日志定位：

.. code-block:: bash

   kubectl logs -n llm-serving <vllm-pod> --tail=200 | grep -iE "error|abort|oom"

处置动作速查
------------

.. list-table::
   :header-rows: 1

   * - 现象
     - 首选动作
     - 回退动作
   * - 排队堆积
     - 水平扩容副本
     - 网关侧临时限流保护存量请求
   * - TTFT 超标且队列空
     - 开启 prefix caching
     - 调低 `max_model_len`
   * - KV Cache 越限
     - 扩容
     - 降低单卡并发（`max_num_seqs`）
   * - OOM 频发
     - 调低 `gpu_memory_utilization`
     - 限制单请求最大输出 token
