# Cloud Deployment Profiles — Agentic Deep Research FV-16

## Overview

The `cloud` profile family provides AWS and Azure deployment templates for the Agentic Deep Research application. These are EXAMPLE templates only (marked `EXAMPLE, NOT APPLIED`) and require manual adaptation to your cloud environment. They are **not** production-ready without manual configuration and security review.

## AWS Deployment Template

### File: `deploy/aws/template.yaml`

```yaml
# EXAMPLE, NOT APPLIED
# AWS ECS/Fargate Deployment Template for Agentic Deep Research
# -------------------------------------------------------------
# P7-01: Use AWS-managed services (ECS, RDS, ALB) with IAM roles
# P7-02: Deploy as containerized service behind Application Load Balancer
# P7-03: Use AWS Secrets Manager for secrets, not .env files
# P7-04: Enable VPC isolation with private subnets
# P7-05: Enable CloudWatch logging and CloudTrail auditing
# P7-06: Enable RDS Performance Insights and Enhanced Monitoring

version: "3.8"
services:
  postgres:
    image: ${AWS_RDS_IMAGE:-postgres:16}
    environment:
      POSTGRES_DB: ${AWS_RDS_DB}
      POSTGRES_USER: ${AWS_RDS_USER}
      POSTGRES_PASSWORD: ${AWS_RDS_PASSWORD}
    networks:
      - backend
    volumes:
      - ${AWS_EBS_VOLUME:~/data/pgdata}:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${AWS_RDS_USER} -d ${AWS_RDS_DB}"]
      interval: 30s
      timeout: 5s
      retries: 5
    restart: unless-stopped

  api:
    build: .
    environment:
      ADR_DATABASE_URL: postgresql+psycopg://${AWS_RDS_USER}:${AWS_RDS_PASSWORD}@${AWS_RDS_ENDPOINT}:5432/${AWS_RDS_DB}
      DEEP_RESEARCH_RESEARCH_MODE: ${AWS_RESEARCH_MODE:-offline}
      DEEP_RESEARCH_CONTROL_TOKEN: ${AWS_CONTROL_TOKEN}
    networks:
      - backend
    ports:
      - "8080:8000"  # ALB listens on 443, forwards to 8080
    security_groups:
      - ${AWS_API_SG}
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/health"]
      interval: 30s
      timeout: 5s
      retries: 3
    restart: unless-stopped

networks:
  backend:
    driver: bridge
```

### Required AWS Configuration

- **RDS PostgreSQL**: Create RDS PostgreSQL instance with `pgvector` extension enabled
- **Security Groups**: 
  - `AWS_RDS_SG`: allow inbound from `AWS_API_SG` on 5432
  - `AWS_API_SG`: allow inbound from `AWS_LB_SG` on 8080, outbound to `AWS_RDS_SG` on 5432
- **Secrets**: Store `ADR_CONTROL_TOKEN`, `ADR_PG_PASSWORD`, `ADR_APP_PASSWORD` in AWS Secrets Manager
- **Network**: Deploy in private subnets with NAT Gateway; ALB in public subnet

## Azure Deployment Template

### File: `deploy/azure/template.yaml`

```yaml
# EXAMPLE, NOT APPLIED
# Azure Kubernetes Service (AKS) Deployment Template for Agentic Deep Research
# -------------------------------------------------------------
# P7-01: Use Azure Container Registry (ACR) for image storage
# P7-02: Deploy as AKS service with Azure Load Balancer
# P7-03: Use Azure Key Vault for secrets
# P7-04: Deploy with Azure Disk Storage for PostgreSQL
# P7-05: Enable Azure Monitor and Log Analytics
# P7-06: Enable Azure Disk Encryption

apiVersion: v1
kind: Service
metadata:
  name: adr-fv16-api
  labels:
    app: agentic-deep-research
spec:
  type: LoadBalancer
  ports:
    - protocol: TCP
      port: 8011
      targetPort: 8000
  selector:
    app: agentic-deep-research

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
          image: ${AZURE_ACR_IMAGE}:${AZURE_TAG}
          ports:
            - containerPort: 8000
          env:
            - name: ADR_DATABASE_URL
              value: postgresql+psycopg://${AZURE_RDS_USER}:${AZURE_RDS_PASSWORD}@${AZURE_RDS_ENDPOINT}:5432/${AZURE_RDS_DB}
            - name: DEEP_RESEARCH_RESEARCH_MODE
              value: ${AZURE_RESEARCH_MODE:-offline}
            - name: DEEP_RESEARCH_CONTROL_TOKEN
              value: ${AZURE_CONTROL_TOKEN}
          securityContext:
            runAsNonRoot: true
            runAsUser: 10001
          envFrom:
            - secretRef:
                name: adr-secrets
          resources:
            requests:
              memory: "512Mi"
              cpu: "250m"
            limits:
              memory: "1Gi"
              cpu: "500m"
          securityContext:
            runAsNonRoot: true
            runAsUser: 10001
          livenessProbe:
            httpGet:
              path: /health
              port: 8000
            initialDelaySeconds: 30
            periodSeconds: 30
          readinessProbe:
            httpGet:
              path: /health
              port: 8000
            initialDelaySeconds: 10
            periodSeconds: 10
          resources:
            limits:
              memory: "1Gi"
              cpu: "500m"
            requests:
              memory: "256Mi"
              cpu: "250m"
          securityContext:
            runAsNonRoot: true
            runAsUser: 10001

apiVersion: v1
kind: Secret
metadata:
  name: adr-secrets
type: Opaque
data:
  ADR_CONTROL_TOKEN: <base64-encoded-token>
  ADR_PG_PASSWORD: <base64-encoded-password>
  ADR_APP_PASSWORD: <base64-encoded-password>
</data>

apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: adr-fv16-pg-pvc
spec:
  accessModes:
    - ReadWriteOnce
  resources:
    requests:
      storage: 10Gi
  storageClassName: azure-disk
```

## Security & Compliance

- **Secrets**: Use AWS Secrets Manager or Azure Key Vault; never store in code or .env files
- **Network**: Deploy in private subnets with NAT gateway; ALB/Load Balancer only
- **IAM**: Restrict service accounts to least privilege; use IAM roles for tasks
- **Monitoring**: Enable CloudWatch/Log Analytics for API and database metrics
- **Compliance**: Enable encryption at rest and in transit; enable audit logging
- **Scaling**: Configure auto-scaling groups for API and PostgreSQL; use read replicas for PostgreSQL

## Disclaimer

These templates are examples only. They require manual configuration to match your cloud provider's security standards and operational requirements. Do not deploy without reviewing and adapting to your environment's security policies.