# Disaster Recovery Plan

## Overview

This document outlines the disaster recovery (DR) strategy for the multi-region high-availability platform designed to achieve **99.9999%** availability with **< 60 second RTO** (Recovery Time Objective).

## Recovery Objectives

### Service Level Objectives (SLOs)
- **Availability**: 99.9999% (less than 31.5 seconds downtime per year)
- **Recovery Time Objective (RTO)**: < 60 seconds for application failover
- **Recovery Point Objective (RPO)**: < 5 minutes for data loss

### Component-Specific RTOs
| Component | RTO Target | Actual Implementation |
|-----------|------------|----------------------|
| DNS Failover | 60 seconds | Route53 health checks (30s interval) + TTL (60s) |
| Database Failover | 1 second | Aurora Global Database automated failover |
| Application Failover | 30 seconds | EKS pod redistribution + ALB health checks |
| Static Content | 5 seconds | CloudFront multi-origin failover |
| Message Queue | 10 seconds | MSK cross-AZ replication |

## Disaster Recovery Architecture

### Multi-Region Setup

```mermaid
graph TB
    subgraph "Primary Region (us-east-1)"
        USRoute53[Route53 Health Check]
        USGW[Global Accelerator Endpoint]
        USALB[Application Load Balancer]
        USEKS[EKS Cluster Primary]
        USAurora[Aurora Primary Cluster]
        USMSK[MSK Primary Cluster]
    end

    subgraph "Secondary Region (eu-west-1)"
        EURoute53[Route53 Health Check]
        EUGW[Global Accelerator Endpoint]
        EUALB[Application Load Balancer]
        EUEKS[EKS Cluster Secondary]
        EUAurora[Aurora Secondary Cluster]
        EUMSK[MSK Secondary Cluster]
    end

    GlobalDNS[Route53 Global DNS]
    Users[Users]

    Users --> GlobalDNS
    GlobalDNS -->|Primary| USRoute53
    GlobalDNS -->|Failover| EURoute53

    USRoute53 --> USGW --> USALB --> USEKS
    EURoute53 --> EUGW --> EUALB --> EUEKS

    USEKS -.-> USMSK
    EUEKS -.-> EUMSK

    USAurora <==>|Global Database<br/>< 1s replication| EUAurora

    USMSK -.->|Data Replication<br/>Application Level| EUMSK
```

## Failure Scenarios & Response

### Scenario 1: Primary Region Complete Outage

**Impact**: Complete loss of primary region (us-east-1)

**Detection**:
- Route53 health checks fail (within 30 seconds)
- Global Accelerator health checks fail
- CloudWatch alarms trigger
- Application monitoring alerts

**Automated Response**:
1. **DNS Failover** (30-60 seconds):
   ```bash
   # Route53 automatically updates DNS records
   # TTL: 60 seconds ensures fast propagation
   ```

2. **Database Failover** (< 1 second):
   ```bash
   # Aurora Global Database automatic failover
   # Secondary region becomes primary
   ```

3. **Global Accelerator** (< 30 seconds):
   ```bash
   # Traffic automatically routed to healthy endpoints
   # EU region starts receiving traffic
   ```

**Manual Response** (if needed):
```bash
# Promote EU Aurora cluster to primary
aws rds failover-global-cluster \
  --global-cluster-identifier aurora-global-prod \
  --target-db-cluster-identifier aurora-eu-west-1-prod

# Scale up EU region capacity if needed
kubectl scale deployment app-deployment --replicas=10 -n applications

# Update application configuration for increased load
kubectl patch configmap app-config -p '{"data":{"replica_count":"10"}}'
```

### Scenario 2: Availability Zone Outage

**Impact**: Single AZ failure within a region

**Detection**:
- EKS node health checks fail
- ALB health checks detect unhealthy targets
- Aurora instance health checks

**Automated Response**:
1. **EKS Pods Redistribution**:
   ```bash
   # Kubernetes automatically reschedules pods to healthy AZs
   # Pod Disruption Budgets ensure minimum replicas maintained
   ```

2. **Database Failover**:
   ```bash
   # Aurora automatically fails over to replica in different AZ
   # RTO: < 30 seconds
   ```

3. **Load Balancer**:
   ```bash
   # ALB automatically removes unhealthy targets
   # Traffic redistributed to healthy AZs
   ```

### Scenario 3: Database Corruption/Data Loss

**Impact**: Database corruption or accidental data deletion

**Detection**:
- Application errors
- Data integrity checks fail
- Monitoring alerts on data anomalies

**Response**:
1. **Point-in-Time Recovery**:
   ```bash
   # Restore from automated backup
   aws rds restore-db-cluster-to-point-in-time \
     --source-db-cluster-identifier aurora-prod-cluster \
     --db-cluster-identifier aurora-restored-$(date +%s) \
     --restore-to-time $(date -u -d '1 hour ago' +%Y-%m-%dT%H:%M:%S)
   ```

2. **Validate Data Integrity**:
   ```bash
   # Run data validation scripts
   kubectl apply -f data-validation-job.yaml
   ```

3. **Switch Application**:
   ```bash
   # Update application connection strings
   kubectl patch secret db-connection \
     -p '{"data":{"host":"'$(echo "new-host" | base64 -w 0)'"}}'
   ```

### Scenario 4: Application Deployment Failure

**Impact**: Bad deployment causes application instability

**Detection**:
- Application health checks fail
- Increased error rates
- Performance degradation

**Response**:
1. **Automatic Rollback**:
   ```bash
   # Kubernetes deployment rollback
   kubectl rollout undo deployment/app-deployment -n applications
   ```

2. **Circuit Breaker**:
   ```bash
   # Application-level circuit breaker trips
   # Traffic routed to healthy instances
   ```

3. **Manual Intervention**:
   ```bash
   # If automatic rollback fails
   kubectl rollout history deployment/app-deployment -n applications
   kubectl rollout undo deployment/app-deployment --to-revision=2 -n applications
   ```

## Monitoring & Alerting

### Health Check Configuration

**Route53 Health Checks**:
```python
# From global_frontdoor.py
health_check = aws.route53.HealthCheck(
    f"health-check-{region}",
    type="HTTPS",
    fqdn=endpoint,
    port=443,
    resource_path="/health",
    failure_threshold=3,
    request_interval="30",  # 30-second intervals
    cloudwatch_alarm_region=region
)
```

**Application Health Endpoints**:
```yaml
# Kubernetes deployment health check
livenessProbe:
  httpGet:
    path: /health
    port: 8080
  initialDelaySeconds: 30
  periodSeconds: 10
  failureThreshold: 3

readinessProbe:
  httpGet:
    path: /ready
    port: 8080
  initialDelaySeconds: 5
  periodSeconds: 5
  failureThreshold: 3
```

### Critical Alerts

**High Priority Alerts** (Immediate Response):
- Primary region health check failures
- Aurora cluster failover events
- EKS cluster unreachable
- Application error rate > 1%
- Response time > 5 seconds

**Medium Priority Alerts** (Response within 15 minutes):
- High CPU/memory utilization (>85%)
- Database connection pool exhaustion
- Disk space warnings (>80%)
- Certificate expiration warnings (< 30 days)

**Alert Escalation**:
```mermaid
graph TD
    Alert[Alert Triggered]
    PD[PagerDuty Notification]
    OnCall[On-Call Engineer]
    Escalate[Escalate to Team Lead]
    Manager[Escalate to Manager]

    Alert --> PD
    PD --> OnCall
    OnCall -->|No Response 5min| Escalate
    Escalate -->|No Response 10min| Manager
```

## Backup & Recovery Procedures

### Database Backups

**Aurora Automated Backups**:
- Continuous backup to S3
- Point-in-time recovery up to 35 days
- Cross-region backup replication

**Manual Backup Process**:
```bash
#!/bin/bash
# Manual Aurora snapshot

CLUSTER_ID="aurora-prod-cluster"
SNAPSHOT_ID="manual-snapshot-$(date +%Y%m%d-%H%M%S)"

aws rds create-db-cluster-snapshot \
  --db-cluster-identifier $CLUSTER_ID \
  --db-cluster-snapshot-identifier $SNAPSHOT_ID

# Copy to secondary region
aws rds copy-db-cluster-snapshot \
  --source-db-cluster-snapshot-identifier $SNAPSHOT_ID \
  --target-db-cluster-snapshot-identifier $SNAPSHOT_ID-eu \
  --source-region us-east-1 \
  --target-region eu-west-1
```

### Application State Backup

**Persistent Volume Snapshots**:
```bash
# Create EBS snapshots for persistent volumes
kubectl get pv -o jsonpath='{.items[*].spec.awsElasticBlockStore.volumeID}' | \
xargs -I {} aws ec2 create-snapshot --volume-id {}
```

**Configuration Backup**:
```bash
# Backup Kubernetes configurations
kubectl get configmaps -o yaml > configmaps-backup.yaml
kubectl get secrets -o yaml > secrets-backup.yaml
kubectl get persistentvolumes -o yaml > pv-backup.yaml
```

### Infrastructure as Code Backup

**Pulumi State Backup**:
```bash
# Export Pulumi state
pulumi stack export --file stack-backup-$(date +%Y%m%d).json

# Store in S3 with versioning
aws s3 cp stack-backup-$(date +%Y%m%d).json s3://backup-bucket/pulumi-state/
```

## Testing & Validation

### Automated DR Testing

**Monthly DR Drills**:
```bash
#!/bin/bash
# Automated disaster recovery test

# 1. Create test failover scenario
echo "Starting DR test at $(date)"

# 2. Trigger controlled failover
aws route53 change-resource-record-sets \
  --hosted-zone-id $ZONE_ID \
  --change-batch file://failover-test.json

# 3. Validate secondary region handling traffic
curl -f https://api.example.com/health || exit 1

# 4. Restore primary
aws route53 change-resource-record-sets \
  --hosted-zone-id $ZONE_ID \
  --change-batch file://restore-primary.json

echo "DR test completed at $(date)"
```

**Chaos Engineering**:
```bash
# Use chaos engineering tools to test resilience
kubectl apply -f chaos-monkey-deployment.yaml

# Random pod deletion
kubectl delete pod -l app=backend --random=1

# Network partition simulation
kubectl apply -f network-partition-chaos.yaml
```

### Manual Testing Procedures

**Quarterly Full DR Test**:
1. **Pre-test Checklist**:
   - [ ] Notify stakeholders of planned test
   - [ ] Verify backup systems are current
   - [ ] Confirm monitoring is active
   - [ ] Prepare rollback procedures

2. **Test Execution**:
   ```bash
   # Simulate primary region failure
   aws ec2 terminate-instances --instance-ids $(aws ec2 describe-instances \
     --filters "Name=tag:Environment,Values=prod" \
     --query "Reservations[*].Instances[*].InstanceId" --output text)
   ```

3. **Validation**:
   - [ ] Application accessible via secondary region
   - [ ] Database reads/writes functioning
   - [ ] Authentication working
   - [ ] Monitoring showing healthy status

4. **Recovery**:
   - [ ] Restore primary region
   - [ ] Validate failback
   - [ ] Document lessons learned

## Communication Plan

### Incident Response Team

**Roles & Responsibilities**:
- **Incident Commander**: Overall incident coordination
- **Technical Lead**: Technical problem resolution
- **Communications Lead**: Stakeholder communication
- **Subject Matter Experts**: Component-specific expertise

**Communication Channels**:
- **Internal**: Slack #incidents channel
- **External**: Status page updates
- **Escalation**: Executive team notification for severity 1 incidents

**Incident Severity Levels**:
- **Severity 1**: Complete service outage
- **Severity 2**: Partial service degradation
- **Severity 3**: Minor issues with workaround available
- **Severity 4**: Informational/maintenance

### Status Page Template

```markdown
# Incident Update: [TIMESTAMP]

**Status**: [Investigating/Identified/Monitoring/Resolved]
**Impact**: [Description of user impact]
**Components Affected**: [List of affected services]

## Summary
[Brief description of the issue]

## Timeline
- [HH:MM] Issue detected via monitoring alerts
- [HH:MM] Incident response team activated
- [HH:MM] Root cause identified
- [HH:MM] Mitigation applied
- [HH:MM] Service restored

## Next Steps
[What actions are being taken to prevent recurrence]

## Updates
We will provide updates every 30 minutes until resolved.
```

## Recovery Procedures

### Primary Region Recovery

**When primary region comes back online**:

1. **Assess Infrastructure**:
   ```bash
   # Check all services are healthy
   aws eks describe-cluster --name eks-us-east-1-prod
   aws rds describe-db-clusters
   aws elbv2 describe-load-balancers
   ```

2. **Database Sync**:
   ```bash
   # If needed, sync data from secondary to primary
   # Aurora Global Database handles this automatically
   ```

3. **Gradual Traffic Shift**:
   ```bash
   # Gradually move traffic back to primary
   # Update Route53 weighted routing
   aws route53 change-resource-record-sets \
     --hosted-zone-id $ZONE_ID \
     --change-batch file://gradual-failback.json
   ```

4. **Monitor and Validate**:
   - Monitor error rates during failback
   - Validate all systems functioning normally
   - Complete post-incident review

### Data Recovery Procedures

**Point-in-Time Recovery**:
```bash
# Detailed recovery procedure
RECOVERY_TIME="2024-01-15T14:30:00.000Z"
SOURCE_CLUSTER="aurora-prod-cluster"
NEW_CLUSTER="aurora-recovered-$(date +%s)"

# 1. Create new cluster from point-in-time
aws rds restore-db-cluster-to-point-in-time \
  --source-db-cluster-identifier $SOURCE_CLUSTER \
  --db-cluster-identifier $NEW_CLUSTER \
  --restore-to-time $RECOVERY_TIME

# 2. Wait for cluster to be available
aws rds wait db-cluster-available --db-cluster-identifier $NEW_CLUSTER

# 3. Create reader instances
for i in {1..2}; do
  aws rds create-db-instance \
    --db-instance-identifier $NEW_CLUSTER-reader-$i \
    --db-instance-class db.r6g.large \
    --engine aurora-mysql \
    --db-cluster-identifier $NEW_CLUSTER
done

# 4. Update application connection strings
kubectl patch secret db-connection \
  -p '{"data":{"host":"'$(echo "$NEW_CLUSTER.cluster-xxx.region.rds.amazonaws.com" | base64 -w 0)'"}}'

# 5. Restart application pods to pick up new connection
kubectl rollout restart deployment/app-deployment -n applications
```

## Post-Incident Procedures

### Incident Review Process

1. **Immediate Actions** (within 24 hours):
   - Document timeline of events
   - Identify immediate fixes needed
   - Implement temporary monitoring

2. **Post-Incident Review** (within 1 week):
   - Root cause analysis
   - Identify contributing factors
   - Document lessons learned
   - Create action items for improvements

3. **Follow-up** (within 1 month):
   - Implement identified improvements
   - Update runbooks and procedures
   - Conduct training based on lessons learned

### Continuous Improvement

**Monthly Reviews**:
- Analyze availability metrics
- Review alert effectiveness
- Update recovery procedures
- Test backup restoration

**Quarterly Assessments**:
- Full DR testing
- Infrastructure capacity review
- Security posture evaluation
- Cost optimization review

This disaster recovery plan ensures that the platform can maintain its 99.9999% availability target through comprehensive preparation, automated responses, and well-defined recovery procedures.