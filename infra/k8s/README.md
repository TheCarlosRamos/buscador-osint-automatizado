# Buscador OSINT — manifestos Kubernetes (kind)

Manifestos Kustomize para subir todo o stack (frontend + backend + workers + infra) num cluster kind local com HA dentro do que dá pra simular em laptop (3 worker nodes).

## Estrutura

```
infra/k8s/
├── config.yaml                 # cluster kind (1 cp + 3 worker, port 80/443)
├── base/                       # manifestos canônicos
│   ├── namespace.yaml
│   ├── kustomization.yaml      # agrega todos os recursos do base/
│   ├── config/                 # ConfigMap + Secret (placeholders dev)
│   ├── networkpolicies/        # default-deny + allow-list (equiv scraper-net)
│   ├── infra/                  # redis, postgres, seaweedfs, vault, kafka
│   ├── backend/                # Deployment + Svc + PDB + HPA + Ingress
│   ├── workers/                # workers + workers-headed + KEDA ScaledObject
│   └── frontend/               # Deployment + Svc
└── overlays/
    └── kind/                   # imagePullPolicy=Never pras imagens locais
```

## Pré-requisitos

- [kind](https://kind.sigs.k8s.io/) ≥ 0.23
- kubectl ≥ 1.30 (com suporte a Kustomize built-in)
- Helm ≥ 3.14 (pra KEDA)
- Docker daemon rodando

## Bootstrap

```bash
# 1) cluster (kindnet desabilitado — Cilium entra a seguir)
kind create cluster --config infra/k8s/config.yaml --name osint

# 2) Cilium (CNI que enforce NetworkPolicy — sem ele o default-deny vira
#    decoração). Versão pinada pra reproduzibilidade.
helm repo add cilium https://helm.cilium.io/ && helm repo update
helm install cilium cilium/cilium --version 1.16.5 \
  --namespace kube-system \
  --set image.pullPolicy=IfNotPresent \
  --set ipam.mode=kubernetes
kubectl -n kube-system rollout status ds/cilium --timeout=300s
kubectl wait --for=condition=Ready node --all --timeout=180s

# 3) ingress-nginx (kind-flavored)
kubectl apply -f https://raw.githubusercontent.com/kubernetes/ingress-nginx/main/deploy/static/provider/kind/deploy.yaml
kubectl wait --namespace ingress-nginx \
  --for=condition=ready pod -l app.kubernetes.io/component=controller \
  --timeout=180s

# 4) KEDA (autoscale por LLEN da fila)
helm repo add kedacore https://kedacore.github.io/charts && helm repo update
helm install keda kedacore/keda --namespace keda --create-namespace --wait

# 5) build das imagens (do root do repo)
docker build -t osint/backend:dev        -f backend/Dockerfile .
docker build -t osint/workers:dev        -f workers/Dockerfile .
docker build -t osint/workers-headed:dev -f workers/Dockerfile.headed .
docker build -t osint/frontend:dev       frontend

# 6) carrega no containerd do kind
kind load docker-image \
  osint/backend:dev osint/workers:dev osint/workers-headed:dev osint/frontend:dev \
  --name osint

# 7) aplica os manifestos (configMapGenerator lê arquivos fora da base/,
#    então precisa do --load-restrictor=LoadRestrictionsNone)
kustomize build --load-restrictor=LoadRestrictionsNone infra/k8s/overlays/kind \
  | kubectl apply -f -

# 8) hosts (uma vez só)
echo "127.0.0.1 osint.local" | sudo tee -a /etc/hosts
```

> **Sanity check do enforcement:** depois de subir, tente alcançar postgres
> de um worker — deve dar timeout (workers não têm egress pra postgres).
> ```bash
> kubectl -n osint exec deploy/workers -- \
>   sh -c 'timeout 3 bash -c "</dev/tcp/postgres/5432" && echo OPEN || echo BLOCKED'
> # esperado: BLOCKED
> ```

> O kind expõe o ingress em **8080/8443** no host (8080→80, 8443→443) pra
> não conflitar com nginx local ou outros stacks Docker. Por isso o acesso é
> http://osint.local:8080 e não :80.

## Smoke test

```bash
# Tudo healthy?
kubectl -n osint get pods,svc,pdb,hpa,scaledobject

# Backend respondendo?
curl http://osint.local:8080/health

# Dispara busca (mesmo fluxo do compose, agora via Ingress)
TOKEN=$(curl -s -X POST http://osint.local:8080/api/auth/login -d '...' | jq -r .access_token)
curl -X POST http://osint.local:8080/api/searches \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query":"...","search_type":"EMAIL"}'

# Logs dos workers em tempo real
kubectl -n osint logs -f -l app=workers --tail=50

# Status do KEDA — deve mostrar minReplicaCount aumentando quando enfileira
kubectl -n osint get scaledobject workers -o yaml | grep -A5 status
```

## HA — o que está coberto

| Vetor de falha | Como cobrimos |
|---|---|
| Pod crashloop | Replicas + readinessProbe + maxUnavailable=0 |
| Node down | `topologySpreadConstraints` por hostname (3 worker nodes no kind) |
| Eviction (drain) | PodDisruptionBudget minAvailable=1 em tudo |
| Pico de fila | KEDA ScaledObject (Redis Lists scaler), CPU HPA no backend |
| Worker travado em scrape | livenessProbe via `celery inspect ping` reinicia o pod |
| Rede comprometida | NetworkPolicy default-deny + allow-list (scraper-net) |
| Shutdown ungraceful | terminationGracePeriodSeconds 60s/120s + Celery warm shutdown |

## Limitações conhecidas (kind / dev)

- **Redis/Postgres/Kafka single-replica** — em prod use Sentinel/Cluster, replicação física, brokers redundantes.
- **Vault em dev-mode** — sem unseal/Raft. Em prod: StatefulSet 3 réplicas + auto-unseal.
- **SeaweedFS single-node** — em prod: master + N volume + N filer separados.
- **Wazuh SIEM** não está incluído (pesado pra kind). Aplicar via overlay opcional `overlays/kind-with-siem/` (futuro).

## Comandos úteis no dia-a-dia

```bash
# Forçar reload de uma imagem após rebuild
docker build -t osint/workers:dev -f workers/Dockerfile .
kind load docker-image osint/workers:dev --name osint
kubectl -n osint rollout restart deployment/workers

# Escalar manualmente (KEDA volta a comandar depois)
kubectl -n osint scale deployment/workers --replicas=5

# Ver fila do Celery
kubectl -n osint exec -it redis-0 -- redis-cli LLEN scrapers

# Tear down
kind delete cluster --name osint
```
