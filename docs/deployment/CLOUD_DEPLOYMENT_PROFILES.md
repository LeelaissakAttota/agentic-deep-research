# Cloud Deployment Profiles — Agentic Deep Research FV-16

## Overview

AWS and Azure are **templates/docs only**. The files `deploy/aws/template.md` and
`deploy/azure/template.md` are marked `EXAMPLE, NOT APPLIED` and must be adapted by the
operator. This project is installable self-hosted software (Windows/Linux, PostgreSQL,
Docker option, local dashboard/API), not SaaS. No cloud connection, cloud credential,
or cloud account is used by this repository or its validation.

For a real deployment today, use `docker-compose.selfhost.yml` with project `-p adr-fv16`
and `--env-file .env.selfhost` (see `INSTALLATION_GUIDE.md`).

## AWS template (`deploy/aws/template.md`)

Illustrative ECS/RDS shape only — never applied. Keys shown here are placeholders.

```yaml
# EXAMPLE, NOT APPLIED
# Replace all <...> placeholders; use IAM roles and Secrets Manager, never .env files.
service:
  image: <your-registry>/agentic-deep-research:<tag>
  environment:
    ADR_DATABASE_URL: postgresql+psycopg://<rds-user>:<secret>@<rds-endpoint>:5432/<db>
    DEEP_RESEARCH_RESEARCH_MODE: offline
    DEEP_RESEARCH_CONTROL_TOKEN: <secret-from-secrets-manager>
    ADR_DB_REQUIRE_RESTRICTED_ROLE: "1"
  secrets:
    - ADR_DATABASE_URL
    - DEEP_RESEARCH_CONTROL_TOKEN
  networkMode: <private-subnet>
  # ALB terminates TLS on 443 and forwards to the task on 8000.
  portMappings:
    - containerPort: 8000
  healthCheck:
    command: ["CMD", "python", "-c", "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=4)"]
  user: "10001"
```

Operator responsibilities: RDS PostgreSQL + pgvector in private subnets, security groups
that allow only the task → RDS on 5432 and ALB → task on 8000, AWS Secrets Manager for
all secrets, CloudWatch logging, least-privilege IAM roles. Never publish PostgreSQL.

## Azure template (`deploy/azure/template.md`)

Illustrative AKS shape only — never applied. Values are placeholders.

```yaml
# EXAMPLE, NOT APPLIED
apiVersion: apps/v1
kind: Deployment
metadata:
  name: adr-fv16-api
spec:
  replicas: 1
  selector:
    matchLabels:
      app: agentic-deep-research
  template:
    metadata:
      labels:
        app: agentic-deep-research
    spec:
      containers:
        - name: api
          image: <your-acr>/agentic-deep-research:<tag>
          ports:
            - containerPort: 8000
          securityContext:
            runAsNonRoot: true
            runAsUser: 10001
            allowPrivilegeEscalation: false
          env:
            - name: DEEP_RESEARCH_RESEARCH_MODE
              value: offline
            - name: ADR_DB_REQUIRE_RESTRICTED_ROLE
              value: "1"
          envFrom:
            - secretRef:
                name: adr-secrets      # Azure Key Vault secrets via CSI driver
          livenessProbe:
            httpGet: { path: /health, port: 8000 }
            initialDelaySeconds: 30
            periodSeconds: 30
          readinessProbe:
            httpGet: { path: /health, port: 8000 }
            initialDelaySeconds: 10
            periodSeconds: 10
          resources:
            requests: { memory: "512Mi", cpu: "250m" }
            limits: { memory: "1Gi", cpu: "500m" }
---
apiVersion: v1
kind: Service
metadata:
  name: adr-fv16-api
spec:
  type: ClusterIP
  ports:
    - { port: 8011, targetPort: 8000 }
  selector:
    app: agentic-deep-research
```

Operator responsibilities: Azure Database for PostgreSQL with pgvector, private AKS
network, Key Vault for secrets, Azure Disk for data, encryption at rest/in transit, and
monitoring. Expose the API only through an ingress/TLS gateway; never expose PostgreSQL.

## Security and disclaimer

- Secrets: AWS Secrets Manager / Azure Key Vault; never in git or `.env` files.
- Network: private subnets, TLS ingress, no public database endpoint.
- Identity: least-privilege IAM / managed identities; non-root containers (uid 10001).
- Observability: CloudWatch / Log Analytics without logging secret values.

These templates are examples only and are **not applied** by any script or test in this
repository.
