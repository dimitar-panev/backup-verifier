# Automated Backup Verifier

> **Project Context:** This repository is part of a 3-month **SAP Mentorship Program** (mentored by **I.CH.**). It is actively developed week by week with regular architectural reviews, iterative improvements, and production-grade DevOps practices.

An untested backup is not a backup. **Backup Verifier** is an automated, Kubernetes-native verification tool that goes beyond checking whether a backup file exists—it verifies freshness (RPO), checks cryptographic integrity, restores snapshots into an isolated ephemeral sandbox, validates actual file/database contents (catching silent failures like 0-byte dumps), and measures recovery speed (RTO).

---

## Architecture Overview

The system is intentionally decoupled into **three isolated environments**. The Production Server and the Verifier never communicate directly; they only meet at the Storage Vault:

1. **Production Server (The Creator):** Runs `restic` on a schedule to encrypt and push snapshots to the Storage Vault. It has no knowledge of the verifier.
2. **Storage Vault (NAS / S3):** Passive, decoupled storage holding encrypted snapshots (NFS for local/demo setups; S3 over HTTPS with Read-Only IAM roles and Object Lock in enterprise production).
3. **Kubernetes Cluster (The Verifier):** Runs a nightly `CronJob` that pulls the latest snapshot into an ephemeral `emptyDir` sandbox, executes the verification pipeline, reports metrics, and immediately wipes the sandbox upon completion.

### Built Across Three Layers
* **The Tool:** A Python 3.12 CLI (`backup-verifier`) built with Typer, Pydantic, and Loguru that runs the 7-step verification pipeline locally or inside a container.
* **The Automation:** Containerized with Docker, linted/tested/built via GitHub Actions CI/CD, packaged as a hardened Kubernetes `CronJob` Helm Chart (`charts/backup-verifier`), and synced via ArgoCD GitOps + Sealed Secrets (`gitops/`).
* **The Eyes (Observability):** Exports verification status, RPO, and RTO metrics to Prometheus & Grafana, with failure alerts routed through Alertmanager and email (Postfix/SMTP).

---

## The 7-Step Verification Pipeline

Every night (default `02:00`), Backup Verifier runs the following checks for each target defined in `targets.yaml`:

1. **Discover Snapshot:** Queries the repository for the newest backup (`restic` snapshot or PostgreSQL dump).
2. **Check Freshness (RPO):** Calculates the age of the latest snapshot in UTC and fails if it exceeds `max_rpo_hours`.
3. **Verify Integrity:** Runs `restic check` to validate cryptographic hashes and detect bit-rot or corrupted chunks in the Storage Vault.
4. **Restore to Sandbox:** Extracts the latest snapshot into an isolated, temporary `emptyDir` sandbox directory.
5. **Validate Real Data:** Confirms the expected file exists, is non-empty (> 0 bytes), and contains valid data (or queries a temporary PostgreSQL instance to verify table rows).
6. **Measure Recovery Speed (RTO):** Times the end-to-end restore process in seconds.
7. **Report & Cleanup:** Logs the final `OK` / `FAILED` status, exits with the appropriate status code (`0` or `1`), exports metrics, and lets Kubernetes destroy the ephemeral sandbox.

---

## Key Metrics Tracked

* **RPO (Recovery Point Objective):** How much data could be lost in a disaster, measured by the age of the newest verified backup.
* **RTO (Recovery Time Objective):** How long it takes to recover, measured by the total duration of the sandbox restore.

---

## Security & Resilience Design

* **Read-Only Container Root & Vault Mount:** The Kubernetes `CronJob` enforces `readOnlyRootFilesystem: true`, `allowPrivilegeEscalation: false`, `capabilities.drop: ["ALL"]`, `seccompProfile: RuntimeDefault`, mounts the backup storage volume `readOnly: true`, and runs `restic` with `--no-lock` so the verifier can never mutate production backups.
* **Ephemeral Storage Lifecycle:** Restores happen inside a Pod-scoped `emptyDir` volume (`/tmp/sandbox`), preventing long-term disk bloat on worker nodes.
* **Outbound-Only Model:** The verifier requires zero inbound ports; it only initiates outbound reads against the Storage Vault.
* **Secret Isolation:** Repository passwords are injected at runtime via environment variables backed by Kubernetes Secrets (never hardcoded in `targets.yaml`).

---

## Configuration (`targets.yaml`)

Targets are defined declaratively and validated at startup using Pydantic:

```yaml
version: "1.0"
targets:
  - name: "prod_customer_portal"
    type: "restic"
    repo_path: "/mnt/nfs_backups/customer_portal_prod"
    password_env: "RESTIC_PASSWORD_PORTAL"
    max_rpo_hours: 24
    expected_file: "app-data/system-state/verification-key.txt"

  - name: "prod_orders_db"
    type: "postgres"
    backup_path: "/mnt/nfs_backups/orders_postgres"
    password_env: "PG_SANDBOX_PASSWORD"
    max_rpo_hours: 24
    pg_host: "127.0.0.1"
    pg_port: 5432
    pg_user: "postgres"
    expected_tables:
      - table: "public.orders"
        min_rows: 10
      - table: "customers"
        min_rows: 1
```

---

## Quick Start

### Prerequisites
* Python 3.12+
* `restic` installed locally (`brew install restic` on macOS, `winget install restic.restic` on Windows)
* Docker & Kubernetes (e.g., via Rancher Desktop or OrbStack + `k3d`) and `helm` for containerized/cluster runs

### 1. Run Locally (Demo Mode)
```bash
# Create and activate a virtual environment
python3.12 -m venv .venv
source .venv/bin/activate

# Install package with dev dependencies
pip install -e ".[dev]"

# Initialize a temporary demo restic repository
export RESTIC_PASSWORD_DEMO="demo123"
export RESTIC_PASSWORD="$RESTIC_PASSWORD_DEMO"
restic -r /tmp/bv-demo-repo init
mkdir -p app-data/system-state
echo "valid-backup-data" > app-data/system-state/verification-key.txt
restic -r /tmp/bv-demo-repo backup app-data/system-state/verification-key.txt

# Run the verifier
backup-verifier --config demo-targets.yaml --sandbox /tmp/bv-sandbox
```

### 2. Run Linting & Tests
```bash
ruff check .
pytest
```

### 3. Run with Docker (Read-Only Simulation)
```bash
docker build -t backup-verifier:local .

docker run --rm \
  --read-only \
  --tmpfs /tmp/sandbox \
  -e HOME=/tmp \
  -e RESTIC_CACHE_DIR=/tmp/sandbox/.cache \
  -e RESTIC_PASSWORD_DEMO="demo123" \
  -v "$(pwd)/demo-targets.yaml:/app/targets.yaml:ro" \
  -v "/tmp/bv-demo-repo:/tmp/bv-demo-repo:ro" \
  backup-verifier:local --config /app/targets.yaml --sandbox /tmp/sandbox
```

### 4. Deploy to Kubernetes with Helm
```bash
# Lint and preview rendered Kubernetes manifests
helm lint charts/backup-verifier
helm template backup-verifier charts/backup-verifier

# Create the credentials secret (or manage via Sealed Secrets in GitOps)
kubectl create namespace backup-system
kubectl -n backup-system create secret generic restic-credentials \
  --from-literal=password="YOUR_RESTIC_PASSWORD"

# Install or upgrade the CronJob + ConfigMap
helm upgrade --install backup-verifier charts/backup-verifier \
  --namespace backup-system

# Trigger a manual test run immediately and stream its logs
kubectl create job --from=cronjob/backup-verifier-job manual-test -n backup-system
kubectl logs job/manual-test -n backup-system -f
```

### 5. GitOps Deployment with ArgoCD & Sealed Secrets
ArgoCD `Application` manifests and encrypted `SealedSecret` manifests live under `gitops/`:

```bash
# Install Sealed Secrets controller (kube-system) and ArgoCD (argocd)
helm repo add sealed-secrets https://bitnami.github.io/sealed-secrets
helm repo add argo https://argoproj.github.io/argo-helm
helm repo update

helm upgrade --install sealed-secrets sealed-secrets/sealed-secrets \
  -n kube-system --set fullnameOverride=sealed-secrets-controller --wait

helm upgrade --install argocd argo/argo-cd \
  -n argocd --create-namespace --set configs.params."server\.insecure"=true --wait

# Encrypt a secret safely for Git (requires `brew install kubeseal`)
kubectl create secret generic restic-secrets -n backup-verifier \
  --from-literal=RESTIC_PASSWORD_DEMO="demo123" --dry-run=client -o yaml | \
  kubeseal --controller-name=sealed-secrets-controller \
    --controller-namespace=kube-system \
    --format yaml > gitops/envs/local/restic-sealed-secret.yaml

# Register the ArgoCD Application (syncs charts/backup-verifier + gitops/envs/local)
kubectl apply -f gitops/apps/backup-verifier-local.yaml

# Access the ArgoCD UI (username: admin)
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath="{.data.password}" | base64 -d; echo
kubectl port-forward svc/argocd-server -n argocd 8080:80
```

### 6. Observability (Pushgateway, Prometheus, Grafana & Alertmanager)
```bash
# Install Pushgateway + kube-prometheus-stack into the monitoring namespace
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update

helm upgrade --install prometheus-pushgateway prometheus-community/prometheus-pushgateway \
  -n monitoring --create-namespace

helm upgrade --install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
  -n monitoring -f monitoring/kube-prometheus-stack-values.yaml

# Enable Pushgateway export, PrometheusRule alerts, and Grafana dashboard in the backup-verifier chart
helm upgrade --install backup-verifier charts/backup-verifier \
  -n backup-system \
  --set monitoring.pushgatewayUrl="http://prometheus-pushgateway.monitoring.svc.cluster.local:9091" \
  --set monitoring.prometheusRule.enabled=true \
  --set monitoring.grafanaDashboard.enabled=true
```

---

## Tech Stack

| Category | Tools & Technologies |
| :--- | :--- |
| **Workspace** | Git, GitHub, VS Code |
| **Core Application** | Python 3.12, Typer, Pydantic, PyYAML, Loguru, `psycopg`, `prometheus-client` |
| **Backup Targets** | `restic`, PostgreSQL |
| **Testing & Quality** | `pytest`, `ruff`, Intentionally Broken Backup Scenarios |
| **Containers** | Docker (via OrbStack), Docker Hub (`dpanev/backup-verifier`) |
| **CI/CD & Security** | GitHub Actions, Gitleaks, Trivy, Syft (SBOM) |
| **Kubernetes** | Kubernetes (`k3d`), `kubectl`, `k9s` |
| **Deployment & GitOps** | Helm, ArgoCD, Sealed Secrets, Terraform (optional) |
| **Monitoring & Alerting** | Pushgateway, Prometheus, Grafana, Alertmanager, Postfix (Email) |
| **Documentation** | Markdown, Mermaid, MkDocs (GitHub Pages) |

---

## Project Progress

- [x] Core Python CLI (`typer`, `pydantic`, `loguru`) with RPO, integrity, restore, non-empty content, and RTO checks
- [x] Unit tests (`pytest`) and linting (`ruff`)
- [x] Containerization (`Dockerfile`) and GitHub Actions CI/CD pipeline to Docker Hub
- [x] Hardened Kubernetes `CronJob` manifest
- [x] Package manifests into a Helm Chart (`charts/backup-verifier`)
- [x] GitOps deployment with ArgoCD & Sealed Secrets (`gitops/`)
- [x] PostgreSQL restore & row-count validation target
- [x] Prometheus Pushgateway metrics, Grafana dashboard, and Alertmanager notifications