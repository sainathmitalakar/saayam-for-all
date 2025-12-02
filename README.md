# Multi-Region High Availability Infrastructure

## Overview

This repository contains production-grade Pulumi Python infrastructure code for a 99.9999% (six nines) availability multi-region application platform.

## Architecture

- **Target Availability**: 99.9999% (six nines)
- **Regions**: us-east-1 (primary) + eu-west-1 (secondary) - Active/Active
- **Environments**: dev, staging, qa, testing, production
- **Recovery Time Objective (RTO)**: < 60 seconds
- **Recovery Point Objective (RPO)**: < 5 minutes

## Infrastructure Components

### Global Services
- Route53 DNS with health checks and failover
- AWS Global Accelerator for traffic distribution
- CloudFront with multi-origin failover

### Regional Services (per region)
- VPC with 3 AZs, public/private subnets
- EKS clusters with Fargate and managed node groups
- Aurora Global Database clusters
- MSK (Managed Kafka) clusters
- API Gateway with WAF protection
- Lambda functions for event processing
- S3 buckets with cross-region replication

### Observability
- CloudWatch metrics and alarms
- Prometheus and Grafana on EKS
- OpenTelemetry collectors
- Distributed tracing

## Project Structure

```
.
├── README.md
├── requirements.txt
├── .gitignore
├── infrastructure/
│   ├── __init__.py
│   ├── components/
│   │   ├── __init__.py
│   │   ├── global_frontdoor.py      # Route53, Global Accelerator, CloudFront
│   │   ├── vpc_network.py           # VPC, Subnets, NAT, Endpoints
│   │   ├── eks_cluster.py           # EKS with addons and scaling
│   │   ├── aurora_global.py         # Aurora Global Database
│   │   ├── msk_cluster.py          # Managed Kafka cluster
│   │   ├── api_gateway.py          # API Gateway with WAF
│   │   ├── lambda_producer.py      # Lambda event producers
│   │   ├── s3_storage.py           # S3 with replication
│   │   ├── observability.py        # Monitoring and alerting
│   │   └── security.py             # IAM, secrets, security groups
│   └── stacks/
│       ├── __init__.py
│       ├── global_stack.py         # Global resources (Route53, etc.)
│       ├── regional_stack.py       # Regional resources per region
│       └── environment_stack.py    # Environment-specific configs
├── pulumi/
│   ├── Pulumi.yaml
│   ├── Pulumi.dev.yaml
│   ├── Pulumi.staging.yaml
│   ├── Pulumi.qa.yaml
│   ├── Pulumi.testing.yaml
│   └── Pulumi.prod.yaml
├── scripts/
│   ├── deploy.py
│   ├── validate.py
│   └── failover-test.py
├── .github/
│   └── workflows/
│       ├── ci-cd-dev.yml
│       ├── ci-cd-staging.yml
│       ├── ci-cd-qa.yml
│       ├── ci-cd-testing.yml
│       └── ci-cd-prod.yml
└── docs/
    ├── architecture.md
    ├── deployment.md
    ├── disaster-recovery.md
    └── monitoring.md
```

## Stack Organization

### Global Stack
- Deployed once globally
- Route53 hosted zones and health checks
- Global Accelerator
- CloudFront distributions
- ACM certificates (global)

### Regional Stacks
- Deployed per region (us-east-1, eu-west-1)
- VPC and networking
- EKS clusters
- Aurora clusters
- MSK clusters
- API Gateways
- Lambda functions
- Regional S3 buckets

### Environment Configuration
Each environment (dev, staging, qa, testing, prod) has:
- Separate Pulumi stacks
- Environment-specific scaling parameters
- Isolated security boundaries
- Dedicated Aurora clusters (except dev uses single-region)

## Deployment

### Prerequisites
```bash
# Install Pulumi
curl -fsSL https://get.pulumi.com | sh

# Install dependencies
pip install -r requirements.txt

# Configure AWS CLI with appropriate credentials
aws configure

# Login to Pulumi
pulumi login
```

### Deploy Global Resources
```bash
pulumi stack select global-prod
pulumi up
```

### Deploy Regional Resources
```bash
# Deploy to us-east-1
pulumi stack select us-east-1-prod
pulumi up

# Deploy to eu-west-1
pulumi stack select eu-west-1-prod
pulumi up
```

## Monitoring and Alerting

The infrastructure includes comprehensive monitoring:

- **Health Checks**: Route53 health checks for automatic failover
- **Metrics**: CloudWatch custom metrics for application KPIs
- **Alerting**: SNS topics with PagerDuty integration
- **Dashboards**: Grafana dashboards for operational visibility
- **Tracing**: OpenTelemetry for distributed tracing

## Security

- IAM roles with least privilege principles
- VPC endpoints for secure AWS service access
- WAF rules for API protection
- Secrets Manager for credential rotation
- KMS encryption for data at rest and in transit
- Private subnets for compute resources

## Business Continuity

### Automated Failover
- Route53 health checks trigger DNS failover
- Global Accelerator provides instant traffic shift
- Aurora Global Database provides < 1 second RTO for database

### Manual Procedures
- Runbook for complete region failover
- Database backup and restore procedures
- Application deployment rollback procedures

## Cost Optimization

- Spot instances for non-critical workloads
- Auto-scaling for dynamic capacity
- S3 Intelligent Tiering
- Reserved instances for steady-state workloads
- CloudWatch cost allocation tags