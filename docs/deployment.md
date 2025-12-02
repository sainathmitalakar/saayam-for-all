# Deployment Guide

This guide provides step-by-step instructions for deploying the multi-region high-availability infrastructure.

## Prerequisites

### Required Tools

```bash
# Install Pulumi CLI
curl -fsSL https://get.pulumi.com | sh

# Install Python 3.11+
python3 --version  # Should be 3.11 or higher

# Install AWS CLI v2
aws --version  # Should be 2.x

# Install kubectl
kubectl version --client

# Install Helm (optional, for additional tools)
helm version
```

### AWS Setup

1. **AWS Account Configuration**:
   ```bash
   # Configure AWS CLI with your credentials
   aws configure
   # Or use environment variables
   export AWS_ACCESS_KEY_ID="your-access-key"
   export AWS_SECRET_ACCESS_KEY="your-secret-key"
   export AWS_DEFAULT_REGION="us-east-1"
   ```

2. **Required AWS Permissions**:
   Your AWS user/role needs the following permissions:
   - EC2 Full Access (VPC, Security Groups, etc.)
   - EKS Full Access
   - RDS Full Access
   - Route53 Full Access
   - IAM Full Access
   - CloudWatch Full Access
   - S3 Full Access
   - Global Accelerator Full Access
   - CloudFront Full Access

3. **Domain Setup** (Required):
   - Own a domain name and configure it to use Route53 name servers
   - Update `domain_name` in `main.py` with your actual domain

### Pulumi Setup

1. **Create Pulumi Account**:
   - Sign up at [https://app.pulumi.com](https://app.pulumi.com)
   - Create an access token

2. **Login to Pulumi**:
   ```bash
   export PULUMI_ACCESS_TOKEN="your-token"
   pulumi login
   ```

## Project Setup

1. **Clone and Setup**:
   ```bash
   git clone <your-repo-url>
   cd multi-region-ha-infrastructure

   # Install Python dependencies
   pip install -r requirements.txt
   ```

2. **Configure Domain**:
   ```bash
   # Edit main.py and update the domain_name variable
   # Replace "example.com" with your actual domain
   ```

## Deployment Process

### Step 1: Deploy Global Resources

Global resources include Route53, CloudFront, and other cross-region services.

```bash
# Create and select global stack
pulumi stack init global-prod
pulumi stack select global-prod

# Set basic configuration
pulumi config set app:name ha-platform
pulumi config set app:environment prod
pulumi config set aws:region us-east-1

# Deploy global resources
pulumi up
```

**Expected Output**:
- Route53 hosted zone created
- Name servers displayed (update your domain registrar)
- CloudFront distribution created
- Global S3 buckets created

**Important**: Copy the Route53 name servers from the output and update your domain registrar to use them.

### Step 2: Deploy Primary Region (US East 1)

```bash
# Create and select primary region stack
pulumi stack init us-east-1-prod
pulumi stack select us-east-1-prod

# Configure primary region
pulumi config set app:name ha-platform
pulumi config set app:environment prod
pulumi config set aws:region us-east-1

# VPC configuration
pulumi config set vpc:cidr 10.0.0.0/16
pulumi config set vpc:enable-dns-hostnames true
pulumi config set vpc:enable-dns-support true

# EKS configuration
pulumi config set eks:version "1.29"
pulumi config set eks:node-instance-types '["m5.large", "m5.xlarge"]'
pulumi config set eks:min-size 3
pulumi config set eks:max-size 20
pulumi config set eks:desired-size 6

# Aurora configuration
pulumi config set aurora:engine aurora-mysql
pulumi config set aurora:engine-version "8.0.mysql_aurora.3.05.2"
pulumi config set aurora:instance-class db.r6g.xlarge

# MSK configuration
pulumi config set msk:kafka-version "3.6.0"
pulumi config set msk:instance-type kafka.m5.xlarge

# Monitoring configuration
pulumi config set monitoring:enable-prometheus true
pulumi config set monitoring:retention-days 90

# Security configuration
pulumi config set security:enable-waf true

# Deploy primary region
pulumi up
```

**Expected Deployment Time**: 45-60 minutes

**Expected Output**:
- VPC with multi-AZ subnets created
- EKS cluster with managed node groups
- Aurora Global Database cluster (primary)
- MSK cluster
- All supporting infrastructure

### Step 3: Deploy Secondary Region (EU West 1)

```bash
# Create and select secondary region stack
pulumi stack init eu-west-1-prod
pulumi stack select eu-west-1-prod

# Configure secondary region
pulumi config set app:name ha-platform
pulumi config set app:environment prod
pulumi config set aws:region eu-west-1

# VPC configuration (different CIDR to avoid conflicts)
pulumi config set vpc:cidr 10.1.0.0/16
pulumi config set vpc:enable-dns-hostnames true
pulumi config set vpc:enable-dns-support true

# EKS configuration (same as primary)
pulumi config set eks:version "1.29"
pulumi config set eks:node-instance-types '["m5.large", "m5.xlarge"]'
pulumi config set eks:min-size 3
pulumi config set eks:max-size 20
pulumi config set eks:desired-size 6

# Aurora configuration (will join global cluster)
pulumi config set aurora:engine aurora-mysql
pulumi config set aurora:engine-version "8.0.mysql_aurora.3.05.2"
pulumi config set aurora:instance-class db.r6g.xlarge

# MSK configuration
pulumi config set msk:kafka-version "3.6.0"
pulumi config set msk:instance-type kafka.m5.xlarge

# Monitoring configuration
pulumi config set monitoring:enable-prometheus true
pulumi config set monitoring:retention-days 90

# Security configuration
pulumi config set security:enable-waf true

# Deploy secondary region
pulumi up
```

**Expected Deployment Time**: 45-60 minutes

## Post-Deployment Configuration

### 1. Verify EKS Cluster Access

```bash
# US East 1
aws eks update-kubeconfig --region us-east-1 --name $(pulumi stack output eks_cluster_name --stack us-east-1-prod)
kubectl get nodes

# EU West 1
aws eks update-kubeconfig --region eu-west-1 --name $(pulumi stack output eks_cluster_name --stack eu-west-1-prod)
kubectl get nodes
```

### 2. Install Essential Kubernetes Tools

```bash
# Install AWS Load Balancer Controller
helm repo add eks https://aws.github.io/eks-charts
helm repo update

# For each region
for region in us-east-1 eu-west-1; do
  aws eks update-kubeconfig --region $region --name eks-$region-prod

  helm install aws-load-balancer-controller eks/aws-load-balancer-controller \
    -n kube-system \
    --set clusterName=eks-$region-prod \
    --set serviceAccount.create=false \
    --set serviceAccount.name=aws-load-balancer-controller
done
```

### 3. Configure DNS Updates

After both regions are deployed, you need to update the global stack with actual regional endpoints:

```bash
# Get regional API Gateway endpoints
US_ENDPOINT=$(pulumi stack output api_gateway_url --stack us-east-1-prod)
EU_ENDPOINT=$(pulumi stack output api_gateway_url --stack eu-west-1-prod)

# Update main.py with actual endpoints
# Then redeploy global stack
pulumi stack select global-prod
pulumi up
```

### 4. Verify Health Checks

```bash
# Check Route53 health checks
aws route53 list-health-checks

# Check Global Accelerator
aws globalaccelerator list-accelerators

# Test DNS resolution
dig api.yourdomain.com
```

## Environment-Specific Deployments

### Development Environment

```bash
# Deploy development environment (single region, smaller resources)
pulumi stack init dev
pulumi stack select dev

# Use development configuration
cp Pulumi.dev.yaml Pulumi.dev.yaml

# Deploy with reduced resources
pulumi up
```

### Staging Environment

```bash
# Deploy staging environment
pulumi stack init staging
pulumi stack select staging

# Use staging configuration
cp Pulumi.staging.yaml Pulumi.staging.yaml

# Deploy staging environment
pulumi up
```

## Monitoring Setup

### 1. Access CloudWatch Dashboards

```bash
# Get dashboard URLs
pulumi stack output cloudwatch_dashboard_urls --stack us-east-1-prod
```

### 2. Access Grafana (if Prometheus enabled)

```bash
# Get Grafana URL
pulumi stack output grafana_url --stack us-east-1-prod

# Get admin password (check Kubernetes secret)
kubectl get secret -n monitoring grafana-admin-secret -o jsonpath="{.data.password}" | base64 --decode
```

### 3. Configure Alerts

```bash
# List SNS topics for notifications
pulumi stack output sns_topics --stack us-east-1-prod

# Subscribe to alerts (replace with your email)
aws sns subscribe \
  --topic-arn $(pulumi stack output sns_topics --stack us-east-1-prod | jq -r '.alerts') \
  --protocol email \
  --notification-endpoint your-email@example.com
```

## Troubleshooting

### Common Issues

1. **Domain Not Working**:
   - Verify Route53 name servers are configured at your domain registrar
   - Check DNS propagation: `dig yourdomain.com NS`

2. **EKS Nodes Not Ready**:
   ```bash
   # Check node status
   kubectl get nodes
   kubectl describe nodes

   # Check if IAM roles are properly attached
   aws iam list-attached-role-policies --role-name eksctl-cluster-name-nodegroup-NodeInstanceRole
   ```

3. **Aurora Connection Issues**:
   ```bash
   # Verify security groups allow connections
   pulumi stack output aurora_cluster_endpoint --stack us-east-1-prod

   # Test connection from EKS pod
   kubectl run mysql-client --rm -ti --restart=Never --image=mysql:8.0 -- bash
   ```

4. **Global Accelerator Not Working**:
   ```bash
   # Verify endpoints are healthy
   aws globalaccelerator describe-accelerator --accelerator-arn <arn>
   aws globalaccelerator list-listeners --accelerator-arn <arn>
   ```

### Getting Help

1. **Check Pulumi Logs**:
   ```bash
   pulumi logs --follow
   ```

2. **AWS CloudFormation Events** (Pulumi uses CloudFormation):
   ```bash
   aws cloudformation describe-stack-events --stack-name <stack-name>
   ```

3. **Kubernetes Events**:
   ```bash
   kubectl get events --sort-by=.metadata.creationTimestamp
   ```

## Cleanup

### Destroying Infrastructure

**Warning**: This will delete all resources and data. Ensure you have backups.

```bash
# Destroy in reverse order

# 1. Destroy secondary region
pulumi stack select eu-west-1-prod
pulumi destroy

# 2. Destroy primary region
pulumi stack select us-east-1-prod
pulumi destroy

# 3. Destroy global resources
pulumi stack select global-prod
pulumi destroy
```

### Partial Cleanup

To delete specific resources:

```bash
# Delete specific resource
pulumi state delete <resource-name>

# Or remove from code and run
pulumi up
```

## Cost Optimization

### Estimated Monthly Costs (Production)

- **EKS Clusters**: $146/month (2 regions × $73/cluster)
- **Aurora Global Database**: $2,000-3,000/month (depending on instance sizes)
- **NAT Gateways**: $270/month (6 gateways × $45/month)
- **Application Load Balancers**: $50/month
- **Global Accelerator**: $20/month
- **CloudFront**: $50-200/month (depending on traffic)
- **Data Transfer**: $100-500/month (depending on traffic)

**Total Estimated**: $2,636-4,236/month

### Cost Reduction Tips

1. **Use Spot Instances** for non-critical workloads
2. **Right-size instances** based on actual usage
3. **Enable Aurora auto-scaling** to reduce idle capacity
4. **Use S3 Intelligent Tiering** for long-term storage
5. **Set up billing alerts** to monitor costs

### Development/Staging Cost Optimization

- Use smaller instance types
- Single region deployment
- Shorter backup retention periods
- Auto-shutdown during non-business hours