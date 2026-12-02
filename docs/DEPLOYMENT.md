# Vireo Deployment Guide

Complete guide for deploying Vireo in production environments.

---

## 📚 Table of Contents

1. [Overview](#overview)
   - [Reference server: what actually runs today](#reference-server-what-actually-runs-today)
2. [Local Development](#local-development)
3. [Docker Deployment](#docker-deployment)
4. [Kubernetes Deployment](#kubernetes-deployment)
5. [Cloud Deployment](#cloud-deployment)
6. [Edge Deployment](#edge-deployment)
7. [Monitoring](#monitoring)
8. [Scaling](#scaling)
9. [Troubleshooting](#troubleshooting)

---

## Overview

Vireo can be deployed in various environments:

| Environment | Use Case | Resources |
|-------------|----------|-----------|
| Development | Testing and development | Minimum |
| Staging | Pre-production validation | Moderate |
| Production | Live deployment | High/Scaling |
| Edge | IoT, mobile, Raspberry Pi | Minimal |

### Deployment Architecture
┌─────────────────────────────────────────────────────────────┐
│ LOAD BALANCER │
│ (Nginx / HAProxy) │
└─────────────────────┬───────────────────────────────────────┘
│
┌─────────────┼─────────────┐
│ │ │
┌───────▼──────┐ ┌─────▼─────┐ ┌───▼────────┐
│ Agent 1 │ │ Agent 2 │ │ Agent N │
│ (Python) │ │ (Rust) │ │(TypeScript)│
└──────────────┘ └───────────┘ └────────────┘
│ │ │
└─────────────┼─────────────┘
│
┌─────────────────────▼───────────────────────────────────────┐
│ MESSAGE BUS │
│ (Redis / RabbitMQ / Kafka) │
└─────────────────────────────────────────────────────────────┘
│
┌─────────────────────▼───────────────────────────────────────┐
│ DATABASE │
│ (PostgreSQL / MongoDB) │
└─────────────────────────────────────────────────────────────┘

text

---

## Reference server: what actually runs today

> The rest of this guide also describes target architectures (Kubernetes,
> multi-replica, message bus). **The reference API server keeps agents,
> contracts and sessions in process memory (`api/state.py`)**, so it must run
> as **one process** — one gunicorn worker (threads are fine), one container,
> `replicas: 1`. Scaling it out requires moving that state to a shared store first.

### Start it

| Where | Command |
|---|---|
| Local demo (Windows) | `start_vireo.bat` → http://localhost:5000/ |
| Local demo (any OS) | `python -m api.server` → http://localhost:5000/ |
| Production (Linux) | `gunicorn --workers 1 --threads 8 --bind 0.0.0.0:8000 api.wsgi:app` |
| Docker | `docker compose up -d` (uses `docker/Dockerfile.python`, target `production`) |

Flask is a **WSGI** app: use gunicorn / waitress / mod_wsgi with `api.wsgi:app`.
`uvicorn api.server:app` never worked (uvicorn is ASGI, and `api.server` has no `app`).

### Security modes — `VIREO_SECURITY_MODE`

| | `demo` (default) | `secure` (Docker production image) |
|---|---|---|
| State-changing endpoints | open | require an API key (`X-API-Key: <key>` or `Authorization: Bearer <key>`) |
| `/api/crypto/generate_keys`, `/sign`, `/test_trust` (handle private keys) | enabled | **403** |
| Generated private keys in responses | returned once | **never** |
| `POST /api/v3/did/create` without `public_key_hex` | server generates a key | **400** — generate keys client-side |
| Server key store (`VIREO_KEY_STORE`, agents the server signs for) | plaintext JSON, owner-only file | **encrypted**: Argon2id + XSalsa20-Poly1305 with `VIREO_KEYSTORE_PASSPHRASE` (required, else custody → 503) |
| Unsigned binary messages (`VIREO_ALLOW_UNSIGNED_WIRE=1`) | allowed if the flag is set | **always rejected** |
| `VIREO_NONCE_SYNC` default | `NORMAL` | `FULL` |
| `python -m api.server` on a non-loopback `VIREO_HOST` | refuses to start (override: `VIREO_ALLOW_REMOTE_DEMO=1`) | allowed |

Always public (read-only or self-authenticating): `GET /api/health`, `/api/v3/status`,
`/api/docs`, `/api/v3/agents`, `/api/providers`, `POST /api/crypto/verify`,
`/api/v3/did/verify`, `/api/v3/trust/respond` (Ed25519 proof) and
`POST /api/v3/message` (Ed25519-signed message, see below).

API keys (only SHA-256 hashes are stored, in `VIREO_API_KEYS`, default `var/api_keys.json`):

```bash
python -m api.auth create --label admin          # prints the key ONCE
python -m api.auth list
python -m api.auth revoke <key_id>
docker compose exec vireo python -m api.auth create --label admin   # in Docker
```

The web UI asks for the key on the Security tab and keeps it in `sessionStorage`.

### Signed messages — `POST /api/v3/message`

The v3.1 wire format has no signature field (adding one would change every
canonical byte string), so the signature travels next to the canonical bytes.
Both bindings are verified by `core.protocol.verification.verify_wire_message`,
**before** the nonce is recorded:

* HTTP: `Content-Type: application/octet-stream`, body = canonical bytes,
  headers `X-Vireo-Signature` (hex) and `X-Vireo-Sender-DID`.
* Any transport: `Content-Type: application/vnd.vireo.signed-frame`, body =
  `"VSIG" | 0x01 | u16 DID length | DID | 64-byte signature | canonical bytes`
  (`VireoMessage.to_signed_frame()`, `core/protocol/signed_frame.py`).

### Replay protection durability — `VIREO_NONCE_SYNC`

The nonce store is SQLite in WAL mode (`VIREO_NONCE_DB`).

| Value | Survives process crash | Survives OS crash / power loss | Cost |
|---|---|---|---|
| `NORMAL` (demo default) | yes | the last few commits may be lost → those messages could be replayed within the ±5 min clock-skew window | ~0.06 ms per message |
| `FULL` (secure default) | yes | yes (fsync per commit) | ~8× slower, still ≪ one Ed25519 verify on most disks |
| `EXTRA` | yes | yes, plus directory fsync | slowest |

Set it explicitly to override the mode default. Both process-crash guarantees
are covered by `tests/unit/test_nonce_manager.py::test_committed_nonce_survives_process_crash`.

### LLM providers (autonomous negotiation, chat)

| Provider id | Configure | Model override |
|---|---|---|
| `ollama` | reachable `OLLAMA_URL` + an installed model | `VIREO_OLLAMA_MODEL` (default: first installed) |
| `claude` | `ANTHROPIC_API_KEY` (official `anthropic` SDK) | `VIREO_CLAUDE_MODEL` (default `claude-opus-5-5`) |
| `openai`, `mistral`, `deepseek`, `qwen` | `OPENAI_API_KEY`, `MISTRAL_API_KEY`, `DEEPSEEK_API_KEY`, `QWEN_API_KEY` | `VIREO_<ID>_MODEL` |
| `gemini`, `cohere`, `aleph_alpha` | `GEMINI_API_KEY`, `COHERE_API_KEY`, `ALEPH_ALPHA_API_KEY` | `VIREO_<ID>_MODEL` |

Hard limits apply to every proposal before and after the LLM:
`VIREO_MAX_COST_USD` (10), `VIREO_MAX_TOKENS_LIMIT` (100000). Per-decision budget:
`VIREO_LLM_MAX_TOKENS` (400), `VIREO_LLM_TIMEOUT_SEC` (60). Without a configured
provider — or when the LLM fails, refuses, or answers off-schema — the
deterministic policy decides and the response says why.

---

## Local Development

### Python

```bash
# Clone repository
git clone https://github.com/vireo-ai/vireo-ai-communicator-3
cd vireo-ai-communicator-3

# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Install Vireo in development mode
pip install -e .

# Run tests
pytest tests/ -v

# Start development server
VIREO_HOST=0.0.0.0 VIREO_PORT=8000 python -m api.server   # dev server (Flask is WSGI, not ASGI)
Rust
bash
# Install Rust
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh

# Build
cd vireo-ai-communicator-3
cargo build

# Run tests
cargo test

# Run in development
cargo run --bin vireo-server
TypeScript
bash
# Install dependencies
cd vireo-ai-communicator-3/sdk/typescript
npm install

# Build
npm run build

# Run tests
npm test

# Start development server
npm run dev
Docker Deployment
Docker Compose (Development)
yaml
# docker-compose.yml
version: '3.8'

services:
  # Vireo API Server
  vireo-api:
    build:
      context: .
      dockerfile: docker/Dockerfile.python
    container_name: vireo-api
    ports:
      - "8000:8000"
    environment:
      - VIREO_ENV=development
      - VIREO_LOG_LEVEL=debug
      - REDIS_URL=redis://redis:6379
      - DATABASE_URL=postgresql://postgres:postgres@postgres:5432/vireo
    volumes:
      - ./data:/app/data
      - ./config:/app/config
    depends_on:
      - redis
      - postgres
    restart: unless-stopped

  # Redis Message Bus
  redis:
    image: redis:7-alpine
    container_name: vireo-redis
    ports:
      - "6379:6379"
    volumes:
      - redis-data:/data
    restart: unless-stopped

  # PostgreSQL Database
  postgres:
    image: postgres:15-alpine
    container_name: vireo-postgres
    environment:
      - POSTGRES_USER=postgres
      - POSTGRES_PASSWORD=postgres
      - POSTGRES_DB=vireo
    ports:
      - "5432:5432"
    volumes:
      - postgres-data:/var/lib/postgresql/data
    restart: unless-stopped

  # Vireo Web Dashboard
  vireo-web:
    build:
      context: .
      dockerfile: docker/Dockerfile.wasm
    container_name: vireo-web
    ports:
      - "3000:3000"
    environment:
      - VIREO_API_URL=http://vireo-api:8000
    restart: unless-stopped

volumes:
  redis-data:
  postgres-data:
Production Dockerfile
dockerfile
# docker/Dockerfile.python (Production)
FROM python:3.11-slim

# Install system dependencies
RUN apt-get update && apt-get install -y \
    gcc \
    g++ \
    make \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Set working directory
WORKDIR /app

# Copy requirements first for better caching
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application
COPY . .

# Install Vireo
RUN pip install -e .

# Create non-root user
RUN useradd -m -u 1000 vireo && chown -R vireo:vireo /app
USER vireo

# Run with gunicorn
CMD ["gunicorn", "--workers", "1", "--threads", "8", "--bind", "0.0.0.0:8000", "api.wsgi:app"]
Docker Commands
bash
# Build images
docker-compose build

# Start services
docker-compose up -d

# View logs
docker-compose logs -f

# Stop services
docker-compose down

# Stop and remove volumes
docker-compose down -v

# Scale agents
# NOT SUPPORTED for the reference server (in-memory state) - keep one instance:
# docker-compose up -d --scale vireo-api=3
Kubernetes Deployment
Kubernetes Manifests
yaml
# kubernetes/deployment.yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: vireo-api
  namespace: vireo
  labels:
    app: vireo-api
spec:
  replicas: 1   # reference server keeps state in memory: do not raise until state is shared
  selector:
    matchLabels:
      app: vireo-api
  template:
    metadata:
      labels:
        app: vireo-api
    spec:
      containers:
      - name: vireo-api
        image: vireo-api:latest
        imagePullPolicy: Always
        ports:
        - containerPort: 8000
        env:
        - name: VIREO_ENV
          value: "production"
        - name: REDIS_URL
          valueFrom:
            secretKeyRef:
              name: redis-secret
              key: url
        - name: DATABASE_URL
          valueFrom:
            secretKeyRef:
              name: postgres-secret
              key: url
        resources:
          requests:
            memory: "512Mi"
            cpu: "250m"
          limits:
            memory: "1Gi"
            cpu: "500m"
        livenessProbe:
          httpGet:
            path: /health
            port: 8000
          initialDelaySeconds: 30
          periodSeconds: 10
        readinessProbe:
          httpGet:
            path: /ready
            port: 8000
          initialDelaySeconds: 5
          periodSeconds: 5
        volumeMounts:
        - name: config
          mountPath: /app/config
      volumes:
      - name: config
        configMap:
          name: vireo-config

---
# kubernetes/service.yaml
apiVersion: v1
kind: Service
metadata:
  name: vireo-api-service
  namespace: vireo
spec:
  selector:
    app: vireo-api
  ports:
  - port: 80
    targetPort: 8000
  type: LoadBalancer

---
# kubernetes/ingress.yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: vireo-ingress
  namespace: vireo
  annotations:
    nginx.ingress.kubernetes.io/ssl-redirect: "true"
    cert-manager.io/cluster-issuer: "letsencrypt-prod"
spec:
  tls:
  - hosts:
    - api.vireo.ai
    secretName: vireo-tls
  rules:
  - host: api.vireo.ai
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: vireo-api-service
            port:
              number: 80
Helm Chart
yaml
# helm/vireo/values.yaml
replicaCount: 3

image:
  repository: vireo-api
  tag: latest
  pullPolicy: Always

service:
  type: LoadBalancer
  port: 80

ingress:
  enabled: true
  host: api.vireo.ai

resources:
  limits:
    cpu: 500m
    memory: 1Gi
  requests:
    cpu: 250m
    memory: 512Mi

config:
  environment: production
  logLevel: info

redis:
  enabled: true
  host: redis-master
  port: 6379

postgres:
  enabled: true
  host: postgres-postgresql
  port: 5432
  database: vireo

storage:
  enabled: true
  size: 10Gi

monitoring:
  enabled: true
  prometheus:
    enabled: true
  grafana:
    enabled: true
Kubernetes Commands
bash
# Create namespace
kubectl create namespace vireo

# Deploy
kubectl apply -f kubernetes/

# Check status
kubectl get pods -n vireo

# View logs
kubectl logs -f deployment/vireo-api -n vireo

# Scale
# NOT SUPPORTED for the reference server (in-memory state):
# kubectl scale deployment vireo-api -n vireo --replicas=5

# Update
kubectl set image deployment/vireo-api vireo-api=latest -n vireo

# Rollback
kubectl rollout undo deployment/vireo-api -n vireo
Cloud Deployment
AWS Deployment
python
# deploy/aws.py
import boto3
from vireo.deploy import AWSDeployer

deployer = AWSDeployer(
    region="us-east-1",
    cluster_name="vireo-cluster",
    service_name="vireo-api"
)

# Deploy to ECS
deployer.deploy_ecs(
    task_definition="vireo-task.json",
    desired_count=3,
    min_healthy=2,
    max_percent=200
)

# Set up autoscaling
deployer.setup_autoscaling(
    service_name="vireo-api",
    min_capacity=2,
    max_capacity=10,
    cpu_target=70,
    memory_target=80
)

# Deploy to EKS
deployer.deploy_eks(
    cluster_name="vireo-eks",
    deployment_file="kubernetes/deployment.yaml"
)
GCP Deployment
python
# deploy/gcp.py
from vireo.deploy import GCPDeployer

deployer = GCPDeployer(
    project_id="vireo-project",
    region="us-central1"
)

# Deploy to Cloud Run
deployer.deploy_cloudrun(
    image="gcr.io/vireo-project/vireo-api:latest",
    service_name="vireo-api",
    memory="1Gi",
    cpu=1,
    max_instances=10
)

# Deploy to GKE
deployer.deploy_gke(
    cluster_name="vireo-cluster",
    deployment_file="kubernetes/deployment.yaml"
)
Azure Deployment
python
# deploy/azure.py
from vireo.deploy import AzureDeployer

deployer = AzureDeployer(
    subscription_id="xxx",
    resource_group="vireo-rg",
    location="eastus"
)

# Deploy to ACI
deployer.deploy_aci(
    container_name="vireo-api",
    image="vireo-api:latest",
    cpu_cores=1,
    memory_gb=2
)

# Deploy to AKS
deployer.deploy_aks(
    cluster_name="vireo-aks",
    deployment_file="kubernetes/deployment.yaml"
)
Edge Deployment
Raspberry Pi
bash
# Install on Raspberry Pi
sudo apt-get update
sudo apt-get install python3-pip python3-dev

# Install Vireo
pip3 install vireo-ai

# Install dependencies
pip3 install tensorflow-lite-runtime

# Run agent
python3 -m vireo.agent --config config/edge.json

# Run as service
sudo cp vireo-agent.service /etc/systemd/system/
sudo systemctl enable vireo-agent
sudo systemctl start vireo-agent
Mobile Deployment
python
# mobile/agent.py
from vireo import Agent
from vireo.edge import Quantize

# Quantize model for mobile
quantizer = Quantize(
    precision="int8",
    calibration_data=data
)

# Quantize model
quantized_model = quantizer.quantize(model)

# Create mobile agent
agent = Agent(
    name="MobileAgent",
    model=quantized_model,
    config={
        "memory_limit": "256MB",
        "battery_optimized": True,
        "offline_mode": True
    }
)
ARM64 Deployment
bash
# Build for ARM64
docker build -f docker/Dockerfile.python --platform linux/arm64 -t vireo-api:arm64 .

# Deploy to ARM64
docker run -d --platform linux/arm64 -p 8000:8000 vireo-api:arm64
Monitoring
Prometheus Metrics
python
# monitoring/metrics.py
from prometheus_client import Counter, Histogram, Gauge

# Define metrics
messages_total = Counter(
    'vireo_messages_total',
    'Total messages processed',
    ['type', 'agent']
)

message_duration = Histogram(
    'vireo_message_duration_seconds',
    'Message processing duration',
    ['type']
)

active_agents = Gauge(
    'vireo_active_agents',
    'Number of active agents'
)

active_connections = Gauge(
    'vireo_active_connections',
    'Number of active connections'
)

# Record metrics
async def process_message(message):
    start = time.time()
    
    try:
        result = await handle_message(message)
        messages_total.labels(
            type=message.type,
            agent=message.sender
        ).inc()
        return result
    finally:
        message_duration.labels(
            type=message.type
        ).observe(time.time() - start)
Grafana Dashboard
json
{
  "dashboard": {
    "title": "Vireo Monitoring",
    "panels": [
      {
        "title": "Message Rate",
        "type": "graph",
        "targets": [
          {
            "expr": "rate(vireo_messages_total[5m])",
            "legendFormat": "{{type}} - {{agent}}"
          }
        ]
      },
      {
        "title": "Agent Status",
        "type": "stat",
        "targets": [
          {
            "expr": "vireo_active_agents",
            "format": "time_series"
          }
        ]
      },
      {
        "title": "Message Duration",
        "type": "heatmap",
        "targets": [
          {
            "expr": "histogram_quantile(0.95, vireo_message_duration_seconds_bucket)"
          }
        ]
      },
      {
        "title": "Error Rate",
        "type": "graph",
        "targets": [
          {
            "expr": "rate(vireo_errors_total[5m])",
            "legendFormat": "{{type}}"
          }
        ]
      }
    ]
  }
}
Logging Configuration
yaml
# config/logging.yaml
version: 1
formatters:
  json:
    format: '{"timestamp":"%(asctime)s","level":"%(levelname)s","agent":"%(agent)s","message":"%(message)s","extras":%(extras)s}'
  console:
    format: '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
handlers:
  console:
    class: logging.StreamHandler
    level: INFO
    formatter: console
  file:
    class: logging.handlers.RotatingFileHandler
    filename: /var/log/vireo/app.log
    maxBytes: 10485760
    backupCount: 10
    formatter: json
  elk:
    class: vireo.logging.ELKHandler
    host: elasticsearch:9200
    index: vireo-logs
loggers:
  vireo:
    level: INFO
    handlers: [console, file, elk]
Scaling
Horizontal Scaling
python
# scaling/horizontal.py
class HorizontalScaler:
    def __init__(self):
        self.metrics = {
            "cpu": 0,
            "memory": 0,
            "messages_per_second": 0,
            "queue_length": 0
        }
    
    def should_scale(self) -> bool:
        if self.metrics["messages_per_second"] > 1000:
            return True
        if self.metrics["queue_length"] > 500:
            return True
        if self.metrics["cpu"] > 80:
            return True
        return False
    
    def scale_up(self):
        # Add more agents
        agent_id = create_new_agent()
        register_agent(agent_id)
        return agent_id
    
    def scale_down(self):
        # Remove idle agents
        idle_agents = find_idle_agents()
        for agent_id in idle_agents:
            deregister_agent(agent_id)
Load Balancing
python
# scaling/load_balancer.py
class LoadBalancer:
    def __init__(self):
        self.agents = []
        self.strategy = "round_robin"
        self.current = 0
    
    def add_agent(self, agent):
        self.agents.append(agent)
    
    def route_message(self, message):
        if self.strategy == "round_robin":
            return self.round_robin(message)
        elif self.strategy == "least_loaded":
            return self.least_loaded(message)
        elif self.strategy == "consistent_hash":
            return self.consistent_hash(message)
    
    def round_robin(self, message):
        agent = self.agents[self.current % len(self.agents)]
        self.current += 1
        return agent
    
    def least_loaded(self, message):
        return min(self.agents, key=lambda a: a.load)
    
    def consistent_hash(self, message):
        hash_value = hash(message.id)
        index = hash_value % len(self.agents)
        return self.agents[index]
Troubleshooting
Common Issues
bash
# 1. Connection refused
# Check if service is running
docker ps
kubectl get pods

# Check logs
docker logs vireo-api
kubectl logs vireo-api-xxx

# 2. Out of memory
# Increase memory limits
docker update --memory 2g vireo-api

# 3. Slow performance
# Profile the application
python -m cProfile -o profile.stats api/server.py

# Analyze profile
python -c "import pstats; pstats.Stats('profile.stats').sort_stats('cumtime').print_stats(20)"

# 4. SSL certificate expired
# Renew certificates
kubectl delete secret vireo-tls
kubectl apply -f kubernetes/ingress.yaml
Health Checks
python
# api/health.py
from fastapi import FastAPI
from vireo import get_status

app = FastAPI()

@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "version": "3.0.0",
        "timestamp": time.time()
    }

@app.get("/ready")
async def readiness_check():
    # Check dependencies
    redis_ok = check_redis()
    db_ok = check_database()
    
    return {
        "status": "ready" if redis_ok and db_ok else "not_ready",
        "redis": redis_ok,
        "database": db_ok
    }

@app.get("/metrics")
async def metrics():
    return {
        "agents": get_active_agents(),
        "messages": get_message_count(),
        "connections": get_active_connections()
    }
🔗 Next Steps
GPU Guide

WASM Guide

Security Guide

API Reference