**大模型部署常用工具和命令汇总**
====================================

这份汇总按照企业级大模型私有化部署、GPU 推理服务、模型管理、容器化部署、Kubernetes 集群部署及性能调优的实际运维场景组织。

重点不只是罗列工具，而是形成一套从 **GPU 环境准备 → 模型下载 → 模型加载 → 推理服务 → API 调用 → 性能监控 → 故障排查 → 集群化部署** 的完整命令手册。

**一、大模型部署技术全景**
------------------------------

**LLM Deployment Stack**
------------------------------------------------

**应用接入层**

OpenAI API / WebUI / Dify / LangChain / RAG / Agent

**推理服务层**

vLLM / SGLang / Ollama / TGI / Triton / llama.cpp

**模型与加速层**

Transformers / PyTorch / CUDA / TensorRT-LLM / FlashAttention / GGUF

**基础设施层**

NVIDIA GPU / NVIDIA Container Toolkit / Docker / Kubernetes / Prometheus

**二、常用工具分类**
------------------------

.. list-table::
   :header-rows: 1

   * - 分类
     - 工具
     - 主要用途
   * - GPU 管理
     - NVIDIA Driver / CUDA
     - GPU 驱动、计算环境
   * - GPU 容器
     - NVIDIA Container Toolkit
     - Docker GPU 支持
   * - 模型下载
     - Hugging Face CLI / ModelScope
     - 下载模型、数据集
   * - 模型管理
     - Ollama / ModelScope
     - 模型拉取、管理
   * - 推理框架
     - vLLM
     - 高并发模型推理
   * - 推理框架
     - SGLang
     - 高性能 LLM 推理
   * - 推理框架
     - llama.cpp
     - GGUF、CPU/GPU 混合推理
   * - 推理框架
     - TensorRT-LLM
     - NVIDIA GPU 推理优化
   * - 推理框架
     - TGI
     - Transformer 推理服务
   * - 推理服务
     - Triton Inference Server
     - 多模型推理服务
   * - 模型开发
     - Transformers / PyTorch
     - 模型加载、推理、训练
   * - 量化工具
     - bitsandbytes / GPTQ / AWQ
     - 模型量化
   * - 微调工具
     - LLaMA-Factory / Axolotl
     - SFT、LoRA、QLoRA
   * - API 网关
     - LiteLLM
     - 模型统一 API
   * - 模型 WebUI
     - Open WebUI
     - 模型交互界面
   * - 监控
     - DCGM Exporter / Prometheus
     - GPU 监控
   * - 集群管理
     - Kubernetes / KServe
     - 模型服务编排

**三、GPU 环境检查与基础命令**
--------------------------------------

这是部署前最重要的一层。GPU 驱动、CUDA、容器运行时不匹配，是模型部署失败的常见原因。

**3.1 NVIDIA GPU 检查**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   # GPU 型号、显存、利用率
   nvidia-smi

   # 持续监控
   watch -n 1 nvidia-smi

   # GPU 详细信息
   nvidia-smi -q

   # GPU 型号
   nvidia-smi --query-gpu=name --format=csv

   # 显存使用情况
   nvidia-smi --query-gpu=index,name,memory.total,memory.used,memory.free \
     --format=csv

   # GPU 利用率、温度、功耗
   nvidia-smi --query-gpu=index,utilization.gpu,utilization.memory,temperature.gpu,power.draw \
     --format=csv

   # GPU 进程
   nvidia-smi pmon -c 1

   # 进程占用显存
   nvidia-smi --query-compute-apps=pid,process_name,used_memory \
     --format=csv

   # GPU 拓扑
   nvidia-smi topo -m

   # 驱动版本
   nvidia-smi --query-gpu=driver_version --format=csv

**3.2 CUDA 环境检查**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   # CUDA Toolkit 版本
   nvcc --version

   # CUDA 相关环境变量
   env | grep -E 'CUDA|NVIDIA|CUDNN'

   # CUDA 安装目录
   ls -lh /usr/local/cuda*

   # 动态库
   ldconfig -p | grep -E 'libcuda|libcudart|libcudnn'

   # PyTorch CUDA 检查
   python -c "import torch; print(torch.__version__); print(torch.version.cuda); print(torch.cuda.is_available())"

   # GPU 数量
   python -c "import torch; print(torch.cuda.device_count())"

   # GPU 型号
   python -c "import torch; print(torch.cuda.get_device_name(0))"

注意：`nvidia-smi` 显示的 CUDA Version 是驱动支持的 CUDA 最高版本，不等于本机实际安装的 CUDA Toolkit 版本。

**3.3 NVIDIA Container Toolkit**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   # 查看组件
   nvidia-container-cli --version
   nvidia-ctk --version

   # 配置 Docker GPU Runtime
   sudo nvidia-ctk runtime configure --runtime=docker

   # 重启 Docker
   sudo systemctl restart docker

   # 测试容器 GPU
   docker run --rm --gpus all \
     nvidia/cuda:12.4.1-base-ubuntu22.04 \
     nvidia-smi

   # 查看 Docker GPU 设备
   docker info | grep -i runtime

Docker GPU 配置以 NVIDIA 官方安装指南为准。

`image <https://www.google.com/s2/favicons?domain=https://docs.nvidia.com\&sz=32>`_

NVIDIA Container Toolkit

**四、模型下载与管理工具**
------------------------------

**4.1 Hugging Face CLI**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

工具：hf / huggingface_hub

安装：

.. code-block:: text

   pip install -U huggingface_hub

常用命令：

.. code-block:: text

   # 登录
   hf auth login

   # 查看帮助
   hf --help

   # 下载完整模型
   hf download Qwen/Qwen3-8B \
     --local-dir /data/models/Qwen3-8B

   # 指定下载文件
   hf download Qwen/Qwen3-8B \
     config.json tokenizer.json \
     --local-dir /data/models/Qwen3-8B

   # 指定版本
   hf download Qwen/Qwen3-8B \
     --revision main \
     --local-dir /data/models/Qwen3-8B

   # 查看缓存
   hf cache ls

   # 清理缓存
   hf cache prune

官方 CLI 目前采用 `hf` 命令，具体参数参考官方文档。

`image <https://www.google.com/s2/favicons?domain=https://huggingface.co\&sz=32>`_

Hugging Face+1

**4.2 ModelScope**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

国内模型下载常用工具。

.. code-block:: text

   # 安装
   pip install -U modelscope

   # 下载模型
   modelscope download \
     --model Qwen/Qwen3-8B \
     --local_dir /data/models/Qwen3-8B

   # 下载数据集
   modelscope download \
     --dataset swift/COIG-CQIA \
     --local_dir /data/datasets/COIG-CQIA

**4.3 Ollama 模型管理**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

`Get Started with Ollama <https://images.openai.com/static-rsc-4/FNamFTM36HoKMb4aexzhG6qEPsP4TEw9AkYI2P_dkVd050bWxz8EsTq6d4W9c90bUjsbq4gTLK_ALf6tQmusIbIWhyVmoVlldS_ear1KOMXlUHJ_U8LA3_qiPELtVnXlE2HK2ZFPqxrJDPQWajZCDxdNUYIBOMrDrX1ieWiVgoI?purpose=inline>`_

安装后常用命令：

.. code-block:: text

   # 启动服务
   ollama serve

   # 下载模型
   ollama pull qwen3:8b

   # 查看本地模型
   ollama list

   # 运行模型
   ollama run qwen3:8b

   # 查看模型运行状态
   ollama ps

   # 查看模型信息
   ollama show qwen3:8b

   # 删除模型
   ollama rm qwen3:8b

   # 复制模型
   ollama cp qwen3:8b qwen3:8b-backup

   # 查看版本
   ollama --version

**4.4 模型文件格式**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1

   * - 格式
     - 说明
     - 常见用途
   * - safetensors
     - 安全张量文件
     - Transformers、vLLM
   * - PyTorch bin
     - PyTorch 权重
     - Transformers
   * - GGUF
     - 量化模型格式
     - llama.cpp、Ollama
   * - AWQ
     - 低比特量化
     - GPU 推理
   * - GPTQ
     - 低比特量化
     - GPU 推理
   * - FP16/BF16
     - 半精度权重
     - GPU 推理
   * - FP8
     - 8 位浮点
     - 支持 FP8 的 GPU
   * - INT8/INT4
     - 整数量化
     - 显存优化

**五、主流模型推理框架命令**
--------------------------------

这是整个部署体系的核心。

**5.1 vLLM —— 企业级 GPU 推理首选之一**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

重点掌握

`Architecture Overview - vLLM <https://images.openai.com/static-rsc-4/cVauNBc4W3E4VtAM1lmrKnbijCR91PJZdfuxBCfaKdAA1SdburgwpudYq5qAVfDNc9YVixFRWl9lad7Qw7qpyCPxsSiBzc5brM_QM0D4LWPXr1KKuuYA-TR1nVatC4U4GRgw0tCIaGL_H-JvG8_3BueYbXZDeMimAi07hZVTVzY?purpose=inline>`_

安装：

.. code-block:: text

   pip install vllm

启动模型：

.. code-block:: text

   # 基础启动
   vllm serve Qwen/Qwen3-8B

   # 指定端口
   vllm serve Qwen/Qwen3-8B \
     --host 0.0.0.0 \
     --port 8000

   # 指定 GPU
   CUDA_VISIBLE_DEVICES=0 \
   vllm serve Qwen/Qwen3-8B

   # 多 GPU 张量并行
   vllm serve Qwen/Qwen3-32B \
     --tensor-parallel-size 2

   # 限制显存使用比例
   vllm serve Qwen/Qwen3-8B \
     --gpu-memory-utilization 0.9

   # 指定最大上下文长度
   vllm serve Qwen/Qwen3-8B \
     --max-model-len 8192

   # 启用模型信任代码
   vllm serve /data/models/Qwen3-8B \
     --trust-remote-code

   # 指定模型名称
   vllm serve /data/models/Qwen3-8B \
     --served-model-name qwen3-8b

查看服务：

.. code-block:: text

   # 模型列表
   curl http://127.0.0.1:8000/v1/models

   # 健康检查
   curl http://127.0.0.1:8000/health

   # 查看指标
   curl http://127.0.0.1:8000/metrics

调用模型：

.. code-block:: text

   curl http://127.0.0.1:8000/v1/chat/completions \
     -H "Content-Type: application/json" \
     -d '{
       "model": "qwen3-8b",
       "messages": [
         {"role": "user", "content": "介绍一下 Kubernetes"}
       ],
       "temperature": 0.7,
       "max_tokens": 512
     }'

Docker 部署：

.. code-block:: text

   docker run -d \
     --name vllm \
     --gpus all \
     --ipc=host \
     -p 8000:8000 \
     -v /data/models:/models \
     vllm/vllm-openai:latest \
     --model /models/Qwen3-8B \
     --host 0.0.0.0 \
     --port 8000 \
     --served-model-name qwen3-8b

生产环境建议固定镜像版本，不要直接使用 `latest`。

官方文档：`vLLM Documentation <https://docs.vllm.ai/en/latest/?utm_source=chatgpt.com>`_。

`image <https://www.google.com/s2/favicons?domain=https://docs.vllm.ai\&sz=32>`_

vLLM+1

**5.2 SGLang —— 高性能推理**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   # 安装
   pip install "sglang[all]"

   # 启动服务
   python -m sglang.launch_server \
     --model-path Qwen/Qwen3-8B \
     --host 0.0.0.0 \
     --port 30000

   # 指定 GPU
   CUDA_VISIBLE_DEVICES=0,1 \
   python -m sglang.launch_server \
     --model-path Qwen/Qwen3-32B \
     --tp 2 \
     --port 30000

   # 测试 API
   curl http://127.0.0.1:30000/v1/models

主要关注：

- RadixAttention
- Prefix Cache
- Continuous Batching
- Tensor Parallelism
- Speculative Decoding
官方文档：`SGLang Documentation <https://docs.sglang.ai/?utm_source=chatgpt.com>`_。

**5.3 llama.cpp —— 轻量化与 GGUF 推理**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   # 编译（需要 CUDA 时）
   cmake -B build -DGGML_CUDA=ON
   cmake --build build --config Release -j

   # 命令行运行
   ./build/bin/llama-cli \
     -m /data/models/model.gguf \
     -p "介绍一下大模型"

   # 启动 API 服务
   ./build/bin/llama-server \
     -m /data/models/model.gguf \
     --host 0.0.0.0 \
     --port 8080

   # 指定 GPU 层数
   ./build/bin/llama-server \
     -m /data/models/model.gguf \
     -ngl 99 \
     --port 8080

   # 查看帮助
   ./build/bin/llama-server --help

**5.4 TensorRT-LLM —— NVIDIA 推理优化**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   # 查看 TensorRT-LLM 安装版本
   python -c "import tensorrt_llm; print(tensorrt_llm.__version__)"

   # 查看命令
   trtllm-build --help

   # 查看运行服务相关命令
   trtllm-serve --help

它涉及模型转换、权重构建、Engine 构建和推理服务，具体流程依模型架构和版本而不同。

**5.5 其他框架**
~~~~~~~~~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1

   * - 框架
     - 定位
     - 优先使用场景
   * - `TGI <https://huggingface.co/docs/text-generation-inference?utm_source=chatgpt.com>`_
     - Hugging Face 推理服务
     - 已有 TGI 生态
   * - `Triton <https://docs.nvidia.com/deeplearning/triton-inference-server/?utm_source=chatgpt.com>`_
     - 多框架推理服务
     - 多模型、多任务推理
   * - `TensorRT-LLM <https://github.com/NVIDIA/TensorRT-LLM?utm_source=chatgpt.com>`_
     - NVIDIA 推理优化
     - NVIDIA GPU 性能优化
   * - `llama.cpp <https://github.com/ggml-org/llama.cpp?utm_source=chatgpt.com>`_
     - CPU/GPU 本地推理
     - 边缘端、量化模型
   * - `Ollama <https://docs.ollama.com/?utm_source=chatgpt.com>`_
     - 模型本地管理
     - 快速验证、个人开发

**六、Docker / Docker Compose 部署命令**
--------------------------------------------------------------------

**6.1 Docker 常用命令**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   # 查看镜像
   docker images

   # 拉取推理镜像
   docker pull vllm/vllm-openai:latest

   # 查看容器
   docker ps -a

   # 查看 GPU 容器状态
   docker stats

   # 查看容器日志
   docker logs -f vllm

   # 进入容器
   docker exec -it vllm bash

   # 查看容器 GPU
   docker exec -it vllm nvidia-smi

   # 查看容器资源限制
   docker inspect vllm

   # 重启服务
   docker restart vllm

   # 删除容器
   docker rm -f vllm

   # 清理无用镜像
   docker image prune -a

**6.2 Docker Compose 部署示例**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text


   services:
     vllm:
       image: vllm/vllm-openai:latest
       container_name: vllm
       restart: unless-stopped

       ports:
         - "8000:8000"

       volumes:
         - /data/models:/models
         - /data/vllm-cache:/root/.cache/vllm

       environment:
         CUDA_VISIBLE_DEVICES: "0,1"

       ipc: host

       deploy:
         resources:
           reservations:
             devices:
               - driver: nvidia
                 count: all
                 capabilities: [gpu]

       command:
         - --model
         - /models/Qwen3-8B
         - --host
         - 0.0.0.0
         - --port
         - "8000"
         - --tensor-parallel-size
         - "2"


.. code-block:: text

   # 启动
   docker compose up -d

   # 查看状态
   docker compose ps

   # 查看日志
   docker compose logs -f vllm

   # 重启
   docker compose restart

   # 停止并删除容器
   docker compose down

   # 更新镜像
   docker compose pull
   docker compose up -d

注意：上述示例假设宿主机有两张可用 GPU，且模型支持对应的张量并行配置。

**七、Kubernetes 大模型部署**
--------------------------------------------

对于已经拥有 Kubernetes 多集群运维体系的环境，建议重点掌握 GPU Operator、Device Plugin、NVIDIA DCGM Exporter、vLLM Deployment 和模型存储。

`Edge Computing Solutions For Enterprise | NVIDIA <https://images.openai.com/static-rsc-4/6KMq981sFIRIt697Qq6SDQlolEGPARN8gMVYUcjOrL91Q3LIJLPqs1A-JXGWSMuC1zuNNG-MbamBuT8BhnoaGKUS2bAVvDPmJSlJY6DA8QIdZ2pMoRk1FG8IlZJ2MUBIKP3SFi0RrhIGVabuOdIgIot_NkDTyQkaodxith0VMBY?purpose=inline>`_

**7.1 GPU 节点检查**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   # 节点标签
   kubectl get nodes --show-labels | grep -i gpu

   # GPU 资源
   kubectl describe node gpu-node01 | grep -A10 Allocatable

   # GPU 资源总览
   kubectl get nodes \
     -o custom-columns=NAME:.metadata.name,GPU:.status.allocatable.nvidia\\.com/gpu

   # GPU Pod
   kubectl get pods -A -o wide | grep -i gpu

   # 查看 GPU Device Plugin
   kubectl get pods -A | grep nvidia

   # 查看 GPU Operator
   kubectl get pods -n gpu-operator

**7.2 GPU 测试 Pod**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text


   apiVersion: v1
   kind: Pod
   metadata:
     name: gpu-test
     namespace: default
   spec:
     restartPolicy: Never
     containers:
       - name: cuda
         image: nvidia/cuda:12.4.1-base-ubuntu22.04
         command: ["bash", "-c", "nvidia-smi && sleep 3600"]
         resources:
           limits:
             nvidia.com/gpu: 1


.. code-block:: text

   kubectl apply -f gpu-test.yaml

   kubectl get pod gpu-test -w

   kubectl exec -it gpu-test -- nvidia-smi

   kubectl describe pod gpu-test

   kubectl delete pod gpu-test

**7.3 vLLM Deployment**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text


   apiVersion: apps/v1
   kind: Deployment
   metadata:
     name: vllm
     namespace: llm
   spec:
     replicas: 1
     selector:
       matchLabels:
         app: vllm
     template:
       metadata:
         labels:
           app: vllm
       spec:
         containers:
           - name: vllm
             image: vllm/vllm-openai:latest
             command: ["vllm"]
             args:
               - serve
               - /models/Qwen3-8B
               - --host
               - "0.0.0.0"
               - --port
               - "8000"
             ports:
               - containerPort: 8000
             resources:
               limits:
                 nvidia.com/gpu: 1
             volumeMounts:
               - name: models
                 mountPath: /models
                 readOnly: true
         volumes:
           - name: models
             hostPath:
               path: /data/models
               type: Directory


配套 Service：

.. code-block:: text


   apiVersion: v1
   kind: Service
   metadata:
     name: vllm
     namespace: llm
   spec:
     selector:
       app: vllm
     ports:
       - name: http
         port: 8000
         targetPort: 8000
     type: ClusterIP


.. code-block:: text

   # 创建 Namespace
   kubectl create namespace llm

   # 部署
   kubectl apply -f vllm.yaml

   # 查看部署状态
   kubectl get deployment,pod,svc -n llm

   # 查看 GPU 分配
   kubectl describe pod -n llm

   # 查看启动日志
   kubectl logs -f deployment/vllm -n llm

   # 端口转发
   kubectl port-forward svc/vllm 8000:8000 -n llm

   # 测试 API
   curl http://127.0.0.1:8000/v1/models

   # 查看资源
   kubectl top pod -n llm
   kubectl top node

生产部署注意：

#. 模型文件建议使用分布式存储、共享 PVC 或模型缓存服务，不建议依赖节点 `hostPath`。
#. GPU 资源应通过 `nvidia.com/gpu` 调度。
#. 多 GPU 模型要保证 GPU 分配、拓扑及通信环境满足要求。
#. 配置 Readiness、Liveness、启动探针时，要考虑模型冷启动时间。
#. GPU 推理服务不宜直接按照普通 CPU Deployment 的方式进行弹性扩缩容，需要结合显存、KV Cache、请求队列和模型加载成本。

**八、大模型性能监控与诊断**
--------------------------------

**8.1 GPU 监控**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1

   * - 工具
     - 主要监控内容
   * - nvidia-smi
     - GPU 显存、温度、利用率
   * - DCGM
     - GPU 硬件指标、健康状态
   * - DCGM Exporter
     - Prometheus GPU 指标
   * - Prometheus
     - 指标采集
   * - Grafana
     - 可视化监控
   * - Nsight Systems
     - CPU/GPU 执行分析
   * - Nsight Compute
     - CUDA Kernel 性能分析

DCGM Exporter 支持独立容器、Helm 和 GPU Operator 等部署方式。

`image <https://www.google.com/s2/favicons?domain=https://docs.nvidia.com\&sz=32>`_

NVIDIA DCGM Documentation+1

安装 DCGM Exporter：

.. code-block:: text

   helm repo add gpu-helm-charts \
     https://nvidia.github.io/dcgm-exporter/helm-charts

   helm repo update

   helm install dcgm-exporter \
     gpu-helm-charts/dcgm-exporter \
     -n gpu-monitoring \
     --create-namespace

查看指标：

.. code-block:: text

   curl http://GPU_NODE_IP:9400/metrics

   # 过滤 GPU 指标
   curl -s http://GPU_NODE_IP:9400/metrics \
     | grep '^DCGM_FI_'

**8.2 vLLM 性能指标**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   # 查看所有指标
   curl -s http://127.0.0.1:8000/metrics

   # 请求吞吐量
   curl -s http://127.0.0.1:8000/metrics \
     | grep -E 'request_success|generation_tokens'

   # 等待队列
   curl -s http://127.0.0.1:8000/metrics \
     | grep -E 'num_requests_waiting|num_requests_running'

   # KV Cache 使用率
   curl -s http://127.0.0.1:8000/metrics \
     | grep -i kv_cache

   # TTFT
   curl -s http://127.0.0.1:8000/metrics \
     | grep -i time_to_first_token

   # Token 生成速度
   curl -s http://127.0.0.1:8000/metrics \
     | grep -i time_per_output_token

**8.3 核心性能指标**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1

   * - 指标
     - 英文
     - 关注点
   * - 首 Token 延迟
     - TTFT
     - 首次响应速度
   * - Token 间隔时间
     - ITL / TPOT
     - 生成流畅度
   * - 请求吞吐量
     - Request Throughput
     - 每秒请求数
   * - Token 吞吐量
     - Token Throughput
     - 每秒生成 Token
   * - KV Cache
     - KV Cache Usage
     - 上下文缓存占用
   * - GPU 利用率
     - GPU Utilization
     - 计算资源利用
   * - 显存使用
     - VRAM Usage
     - 模型与缓存占用
   * - 等待请求
     - Waiting Requests
     - 推理排队情况
   * - 并发请求
     - Running Requests
     - 正在执行的请求

特别关注：GPU 利用率低不一定代表服务没有压力，也可能是请求调度、CPU Tokenization、数据传输或显存约束导致的瓶颈。

**九、大模型常见故障排查命令**
----------------------------------

.. list-table::
   :header-rows: 1

   * - 故障现象
     - 排查命令
     - 主要排查方向
   * - GPU 不可见
     - `nvidia-smi`
     - 驱动、设备
   * - 容器 GPU 不可见
     - `docker run --gpus all ... nvidia-smi`
     - Container Toolkit
   * - CUDA 不可用
     - `python -c "import torch; print(torch.cuda.is_available())"`
     - PyTorch/CUDA
   * - 显存不足
     - `nvidia-smi`
     - OOM、模型大小、KV Cache
   * - 模型加载失败
     - `df -h; du -sh /data/models/*`
     - 模型文件、磁盘
   * - API 无法访问
     - `ss -lntp`
     - 端口、网络
   * - 推理超时
     - `curl -v`
     - 服务状态、排队
   * - 容器异常退出
     - `docker logs`
     - 启动日志
   * - Pod 无法启动
     - `kubectl describe pod`
     - GPU 调度、挂载
   * - Pod OOMKilled
     - `kubectl describe pod`
     - 内存限制
   * - GPU 温度过高
     - `nvidia-smi -q`
     - 温度、功耗
   * - NCCL 通信异常
     - `NCCL_DEBUG=INFO`
     - 多卡通信、拓扑

**9.1 OOM 排查**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   # GPU 显存
   nvidia-smi

   # 内核 OOM 日志
   dmesg -T | grep -i -E 'oom|killed process'

   # 容器内存限制
   docker inspect vllm | grep -i -E 'Memory|OOM'

   # Pod OOM 状态
   kubectl describe pod <pod> -n llm

   # 查看 GPU 进程
   nvidia-smi pmon -c 1

**9.2 NCCL 多卡通信排查**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   # 查看 GPU 拓扑
   nvidia-smi topo -m

   # NCCL 日志
   export NCCL_DEBUG=INFO

   # 输出更详细日志
   export NCCL_DEBUG_SUBSYS=INIT,GRAPH

   # 检查网卡
   ip addr

   # 检查 IB 设备
   ibstat

   # 检查 PCIe
   lspci | grep -i nvidia

**9.3 服务端口和网络排查**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   # 检查端口
   ss -lntp | grep 8000

   # 检查 API
   curl -v http://127.0.0.1:8000/health

   # 检查连接
   ss -antp | grep 8000

   # 检查 DNS
   nslookup llm.example.com

   # 检查容器网络
   docker network ls

   # 检查 Pod 网络
   kubectl exec -it <pod> -n llm -- \
     curl http://vllm:8000/health

**十、模型压测与性能基准测试**
----------------------------------

**10.1 vLLM 自带 Benchmark**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   # 查看压测工具
   vllm bench serve --help

   # 在线服务压测
   vllm bench serve \
     --backend openai \
     --base-url http://127.0.0.1:8000 \
     --model qwen3-8b \
     --dataset-name random \
     --random-input-len 512 \
     --random-output-len 128 \
     --num-prompts 100

   # 测试不同并发量
   # 可修改 num-prompts 和请求速率进行对比

**10.2 常用压测工具**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1

   * - 工具
     - 主要用途
   * - vllm bench
     - vLLM 推理性能测试
   * - GenAI-Perf
     - LLM 推理性能测试
   * - NVIDIA Nsight
     - GPU 性能分析
   * - Locust
     - 并发业务压测
   * - k6
     - HTTP API 压测
   * - Apache Bench
     - 简单 HTTP 压测
   * - wrk
     - HTTP 高并发测试

推荐：模型推理基准测试使用 vLLM Benchmark 或 GenAI-Perf；业务接口压测使用 Locust 或 k6。

**十一、模型量化与微调工具**
--------------------------------

**11.1 bitsandbytes**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   pip install bitsandbytes

   # 检查安装
   python -c "import bitsandbytes as bnb; print(bnb.__version__)"

常见量化类型：

- FP16
- BF16
- INT8
- NF4
- FP4

**11.2 GPTQ / AWQ**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   # 安装 AutoAWQ（旧项目可能存在版本兼容问题）
   pip install autoawq

   # GPTQ 工具
   pip install auto-gptq

注意：量化工具的维护状态、模型架构兼容性和推理框架支持情况需要单独确认，不要仅凭安装成功就认定模型可正常推理。

**11.3 LLaMA-Factory**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   # 下载项目
   git clone https://github.com/hiyouga/LLaMA-Factory.git

   cd LLaMA-Factory

   # 安装
   pip install -e ".[torch,metrics]"

   # WebUI
   llamafactory-cli webui

   # 查看命令
   llamafactory-cli --help

   # 训练
   llamafactory-cli train examples/train_lora/qwen3_lora_sft.yaml

适合学习 SFT、LoRA、QLoRA、DPO、PPO、GRPO 等训练流程。

**十二、模型 API 网关与应用接入**
------------------------------------------

**12.1 LiteLLM**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

统一管理不同模型提供商的 API。

.. code-block:: text

   # 安装
   pip install 'litellm[proxy]'

   # 启动代理
   litellm --model openai/qwen3-8b \
     --api_base http://127.0.0.1:8000/v1 \
     --port 4000

**12.2 Open WebUI**
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   docker run -d \
     --name open-webui \
     -p 3000:8080 \
     -e OLLAMA_BASE_URL=http://host.docker.internal:11434 \
     -v open-webui:/app/backend/data \
     --restart always \
     ghcr.io/open-webui/open-webui:main

**12.3 Dify**
~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: text

   git clone https://github.com/langgenius/dify.git

   cd dify/docker

   cp .env.example .env

   docker compose up -d

适合搭建：

- 企业知识库 RAG
- AI Agent
- 工作流
- 模型 API 接入
- 企业 AI 应用平台

**十三、常用工具安装速查表**
--------------------------------

.. list-table::
   :header-rows: 1

   * - 工具
     - 安装命令
   * - PyTorch
     - `pip install torch`
   * - Transformers
     - `pip install transformers`
   * - vLLM
     - `pip install vllm`
   * - SGLang
     - `pip install "sglang[all]"`
   * - Ollama
     - `curl -fsSL https://ollama.com/install.sh \| sh`
   * - Hugging Face
     - `pip install -U huggingface_hub`
   * - ModelScope
     - `pip install modelscope`
   * - bitsandbytes
     - `pip install bitsandbytes`
   * - LLaMA-Factory
     - `pip install llamafactory`
   * - LiteLLM
     - `pip install 'litellm[proxy]'`
   * - FastAPI
     - `pip install fastapi uvicorn`
   * - LangChain
     - `pip install langchain`
   * - LlamaIndex
     - `pip install llama-index`
   * - Prometheus Client
     - `pip install prometheus-client`

注意：实际部署时建议采用独立 Python 虚拟环境或固定版本的容器镜像，避免 PyTorch、CUDA、vLLM 之间的依赖冲突。

**十四、建议重点掌握的工具优先级**
--------------------------------------

结合企业私有化部署、Kubernetes、自动化运维及 AI SRE 建设，可以将学习重点分成五个阶段。

**大模型部署技能学习路线**
------------------------------

#. **第一阶段：GPU 基础设施**
必须掌握

NVIDIA Driver、CUDA、cuDNN、NVIDIA Container Toolkit、nvidia-smi、DCGM。

验收：独立完成 GPU 节点环境搭建、驱动检查和 Docker GPU 容器验证。

#. **第二阶段：模型管理与推理**
必须掌握

Hugging Face、ModelScope、Ollama、Transformers、vLLM、SGLang。

验收：独立部署一个 7B/8B 模型，提供 OpenAI 兼容 API。

#. **第三阶段：性能优化**
重点深入

Tensor Parallel、Continuous Batching、KV Cache、AWQ、GPTQ、FP8、FlashAttention、NCCL。

验收：完成单卡、多卡性能对比，分析 TTFT、TPOT、吞吐量和显存。

#. **第四阶段：Kubernetes 集群部署**
重点深入

GPU Operator、Device Plugin、DCGM Exporter、vLLM Deployment、PVC、KServe、HPA。

验收：实现 GPU 资源调度、推理服务部署、监控、故障恢复。

#. **第五阶段：企业 AI 平台工程**
架构能力

LiteLLM、Dify、RAG、Agent、MCP、模型网关、模型路由、鉴权、限流、配额、审计。

验收：建设多模型统一接入、统一监控、统一管理的企业 AI 推理平台。

**十五、官方文档与项目仓库**
--------------------------------

以下是值得长期收藏的资料：

.. list-table::
   :header-rows: 1

   * - 项目
     - 官方资料
   * - NVIDIA CUDA
     - `CUDA Toolkit <https://developer.nvidia.com/cuda-toolkit?utm_source=chatgpt.com>`_
   * - NVIDIA Container Toolkit
     - `官方文档 <https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/?utm_source=chatgpt.com>`_
   * - vLLM
     - `官方文档 <https://docs.vllm.ai/?utm_source=chatgpt.com>`_
   * - SGLang
     - `官方文档 <https://docs.sglang.ai/?utm_source=chatgpt.com>`_
   * - Ollama
     - `GitHub <https://github.com/ollama/ollama?utm_source=chatgpt.com>`_
   * - Hugging Face
     - `官方文档 <https://huggingface.co/docs?utm_source=chatgpt.com>`_
   * - ModelScope
     - `官方平台 <https://modelscope.cn/?utm_source=chatgpt.com>`_
   * - llama.cpp
     - `GitHub <https://github.com/ggml-org/llama.cpp?utm_source=chatgpt.com>`_
   * - TensorRT-LLM
     - `GitHub <https://github.com/NVIDIA/TensorRT-LLM?utm_source=chatgpt.com>`_
   * - DCGM Exporter
     - `GitHub <https://github.com/NVIDIA/dcgm-exporter?utm_source=chatgpt.com>`_
   * - KServe
     - `官方文档 <https://kserve.github.io/website/?utm_source=chatgpt.com>`_
   * - LLaMA-Factory
     - `GitHub <https://github.com/hiyouga/LLaMA-Factory?utm_source=chatgpt.com>`_
   * - LiteLLM
     - `官方文档 <https://docs.litellm.ai/?utm_source=chatgpt.com>`_

**十六、推荐进一步整理成企业级命令手册**
--------------------------------------------

建议把以上内容扩展为一套《LLM Deployment & Operations Handbook》，采用和传统 Linux/Kubernetes 运维手册类似的组织方式。

**LLM Deployment & Operations Handbook**

建议版本 V1.0

.. code-block:: text

   llm-deployment-handbook/
   ├── 01-gpu-infrastructure/
   │   ├── nvidia-driver.md
   │   ├── cuda-cudnn.md
   │   └── container-toolkit.md
   ├── 02-model-management/
   │   ├── huggingface.md
   │   ├── modelscope.md
   │   └── ollama.md
   ├── 03-inference-framework/
   │   ├── vllm.md
   │   ├── sglang.md
   │   ├── llama-cpp.md
   │   └── tensorrt-llm.md
   ├── 04-container-deployment/
   │   ├── docker.md
   │   └── docker-compose.md
   ├── 05-kubernetes/
   │   ├── gpu-operator.md
   │   ├── vllm-deployment.md
   │   └── kserve.md
   ├── 06-performance/
   │   ├── benchmark.md
   │   ├── kv-cache.md
   │   └── quantization.md
   ├── 07-monitoring/
   │   ├── dcgm-exporter.md
   │   ├── prometheus.md
   │   └── grafana.md
   ├── 08-troubleshooting/
   │   ├── cuda-error.md
   │   ├── gpu-oom.md
   │   └── nccl-error.md
   ├── 09-model-gateway/
   │   ├── litellm.md
   │   └── openai-api.md
   └── 10-automation/
       ├── install.sh
       ├── deploy.sh
       ├── health-check.sh
       └── benchmark.sh

推荐文档格式：Markdown + MkDocs Material；每条命令附适用版本、执行条件、预期输出、风险和回滚方法。

**最值得优先建设的实战项目：Kubernetes 多 GPU 大模型推理平台。**

将 vLLM + NVIDIA GPU Operator + DCGM Exporter + Prometheus + Grafana + LiteLLM 组合起来，实现模型部署、GPU 调度、API 服务、性能监控、统一路由及自动化运维。这比单纯熟悉某一个推理框架更有平台工程价值。
