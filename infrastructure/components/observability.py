"""
Observability Component

Implements comprehensive monitoring and alerting:
- CloudWatch alarms and dashboards
- Prometheus and Grafana on EKS
- OpenTelemetry collectors
- SNS notifications for alerts
- Custom metrics for application monitoring
"""

import pulumi
import pulumi_aws as aws
import pulumi_kubernetes as k8s
from typing import Dict, List, Optional
from pulumi import ComponentResource, ResourceOptions
import json


class Observability(ComponentResource):
    """
    Observability component providing:
    - CloudWatch monitoring and dashboards
    - Prometheus/Grafana deployment on EKS
    - OpenTelemetry collection and tracing
    - Alert management and notifications
    - SLA/SLO monitoring for 99.9999% availability
    """

    def __init__(
        self,
        name: str,
        environment: str,
        eks_cluster_name: str,
        vpc_id: str,
        sns_topic_arns: Dict[str, str],
        enable_prometheus: bool = True,
        retention_days: int = 30,
        opts: Optional[ResourceOptions] = None
    ):
        """
        Initialize Observability stack

        Args:
            name: Resource name prefix
            environment: Environment name
            eks_cluster_name: EKS cluster name for Kubernetes monitoring
            vpc_id: VPC ID for CloudWatch dashboards
            sns_topic_arns: SNS topic ARNs for notifications
            enable_prometheus: Enable Prometheus/Grafana stack
            retention_days: CloudWatch log retention days
            opts: Pulumi resource options
        """
        super().__init__("custom:observability:Stack", name, None, opts)

        self.name = name
        self.environment = environment
        self.eks_cluster_name = eks_cluster_name
        self.vpc_id = vpc_id
        self.sns_topic_arns = sns_topic_arns
        self.enable_prometheus = enable_prometheus
        self.retention_days = retention_days

        # Create CloudWatch alarms
        self.cloudwatch_alarms = self._create_cloudwatch_alarms()

        # Create CloudWatch dashboards
        self.dashboards = self._create_cloudwatch_dashboards()

        # Create custom metrics
        self.custom_metrics = self._create_custom_metrics()

        # Deploy Prometheus/Grafana if enabled
        if enable_prometheus:
            self.k8s_monitoring = self._deploy_kubernetes_monitoring()

        # Create OpenTelemetry configuration
        self.otel_config = self._create_otel_configuration()

        # Export outputs
        self.register_outputs({
            "cloudwatch_dashboard_urls": {name: dash.dashboard_arn for name, dash in self.dashboards.items()},
            "alarm_names": [alarm.name for alarm in self.cloudwatch_alarms],
            "prometheus_enabled": enable_prometheus,
            "grafana_url": self.k8s_monitoring.get("grafana_url") if enable_prometheus else None
        })

    def _create_cloudwatch_alarms(self) -> List[aws.cloudwatch.MetricAlarm]:
        """Create CloudWatch alarms for critical metrics"""
        alarms = []

        # High-level availability alarm (for 99.9999% SLA)
        availability_alarm = aws.cloudwatch.MetricAlarm(
            f"{self.name}-availability-alarm",
            alarm_name=f"{self.environment}-availability-alarm",
            alarm_description="Alert when system availability drops below 99.999%",
            metric_name="Availability",
            namespace="Custom/Application",
            statistic="Average",
            period=300,  # 5 minutes
            evaluation_periods=3,
            threshold=99.999,
            comparison_operator="LessThanThreshold",
            alarm_actions=[self.sns_topic_arns["alerts"]],
            ok_actions=[self.sns_topic_arns["alerts"]],
            tags={
                "Environment": self.environment,
                "Severity": "Critical",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )
        alarms.append(availability_alarm)

        # EKS cluster health alarms
        eks_alarms_config = [
            {
                "name": "eks-node-cpu-high",
                "metric": "CPUUtilization",
                "namespace": "AWS/EKS",
                "threshold": 80,
                "comparison": "GreaterThanThreshold",
                "description": "EKS node CPU utilization high"
            },
            {
                "name": "eks-node-memory-high",
                "metric": "MemoryUtilization",
                "namespace": "AWS/EKS",
                "threshold": 85,
                "comparison": "GreaterThanThreshold",
                "description": "EKS node memory utilization high"
            },
            {
                "name": "eks-pod-restart-rate",
                "metric": "PodRestarts",
                "namespace": "AWS/EKS",
                "threshold": 10,
                "comparison": "GreaterThanThreshold",
                "description": "High pod restart rate detected"
            }
        ]

        for alarm_config in eks_alarms_config:
            alarm = aws.cloudwatch.MetricAlarm(
                f"{self.name}-{alarm_config['name']}",
                alarm_name=f"{self.environment}-{alarm_config['name']}",
                alarm_description=alarm_config["description"],
                metric_name=alarm_config["metric"],
                namespace=alarm_config["namespace"],
                statistic="Average",
                period=300,
                evaluation_periods=2,
                threshold=alarm_config["threshold"],
                comparison_operator=alarm_config["comparison"],
                dimensions={"ClusterName": self.eks_cluster_name},
                alarm_actions=[self.sns_topic_arns["alerts"]],
                tags={
                    "Environment": self.environment,
                    "Service": "EKS",
                    "ManagedBy": "Pulumi"
                },
                opts=ResourceOptions(parent=self)
            )
            alarms.append(alarm)

        # RDS Aurora alarms
        rds_alarms_config = [
            {
                "name": "aurora-cpu-high",
                "metric": "CPUUtilization",
                "namespace": "AWS/RDS",
                "threshold": 75,
                "description": "Aurora CPU utilization high"
            },
            {
                "name": "aurora-connections-high",
                "metric": "DatabaseConnections",
                "namespace": "AWS/RDS",
                "threshold": 800,
                "description": "Aurora connection count high"
            },
            {
                "name": "aurora-replica-lag",
                "metric": "AuroraReplicaLag",
                "namespace": "AWS/RDS",
                "threshold": 1000,  # 1 second
                "description": "Aurora replica lag high"
            }
        ]

        for alarm_config in rds_alarms_config:
            alarm = aws.cloudwatch.MetricAlarm(
                f"{self.name}-{alarm_config['name']}",
                alarm_name=f"{self.environment}-{alarm_config['name']}",
                alarm_description=alarm_config["description"],
                metric_name=alarm_config["metric"],
                namespace=alarm_config["namespace"],
                statistic="Average",
                period=300,
                evaluation_periods=2,
                threshold=alarm_config["threshold"],
                comparison_operator="GreaterThanThreshold",
                alarm_actions=[self.sns_topic_arns["alerts"]],
                tags={
                    "Environment": self.environment,
                    "Service": "Aurora",
                    "ManagedBy": "Pulumi"
                },
                opts=ResourceOptions(parent=self)
            )
            alarms.append(alarm)

        return alarms

    def _create_cloudwatch_dashboards(self) -> Dict[str, aws.cloudwatch.Dashboard]:
        """Create CloudWatch dashboards for monitoring"""
        dashboards = {}

        # Main application dashboard
        main_dashboard_body = {
            "widgets": [
                {
                    "type": "metric",
                    "x": 0,
                    "y": 0,
                    "width": 12,
                    "height": 6,
                    "properties": {
                        "metrics": [
                            ["Custom/Application", "Availability"],
                            ["Custom/Application", "ResponseTime"],
                            ["Custom/Application", "ErrorRate"]
                        ],
                        "view": "timeSeries",
                        "stacked": False,
                        "region": aws.get_region().name,
                        "period": 300,
                        "title": "Application Health Overview"
                    }
                },
                {
                    "type": "metric",
                    "x": 12,
                    "y": 0,
                    "width": 12,
                    "height": 6,
                    "properties": {
                        "metrics": [
                            ["AWS/EKS", "CPUUtilization", "ClusterName", self.eks_cluster_name],
                            ["AWS/EKS", "MemoryUtilization", "ClusterName", self.eks_cluster_name]
                        ],
                        "view": "timeSeries",
                        "stacked": False,
                        "region": aws.get_region().name,
                        "period": 300,
                        "title": "EKS Cluster Resources"
                    }
                },
                {
                    "type": "metric",
                    "x": 0,
                    "y": 6,
                    "width": 24,
                    "height": 6,
                    "properties": {
                        "metrics": [
                            ["AWS/RDS", "CPUUtilization", "DBClusterIdentifier", f"aurora-{self.environment}"],
                            ["AWS/RDS", "DatabaseConnections", "DBClusterIdentifier", f"aurora-{self.environment}"],
                            ["AWS/RDS", "AuroraReplicaLag", "DBClusterIdentifier", f"aurora-{self.environment}"]
                        ],
                        "view": "timeSeries",
                        "stacked": False,
                        "region": aws.get_region().name,
                        "period": 300,
                        "title": "Aurora Database Metrics"
                    }
                }
            ]
        }

        main_dashboard = aws.cloudwatch.Dashboard(
            f"{self.name}-main-dashboard",
            dashboard_name=f"{self.environment}-main-dashboard",
            dashboard_body=pulumi.Output.json_dumps(main_dashboard_body),
            opts=ResourceOptions(parent=self)
        )
        dashboards["main"] = main_dashboard

        # Infrastructure dashboard
        infra_dashboard_body = {
            "widgets": [
                {
                    "type": "log",
                    "x": 0,
                    "y": 0,
                    "width": 24,
                    "height": 6,
                    "properties": {
                        "query": f"SOURCE '/aws/eks/{self.eks_cluster_name}' | fields @timestamp, @message | sort @timestamp desc | limit 100",
                        "region": aws.get_region().name,
                        "title": "Recent EKS Logs",
                        "view": "table"
                    }
                }
            ]
        }

        infra_dashboard = aws.cloudwatch.Dashboard(
            f"{self.name}-infra-dashboard",
            dashboard_name=f"{self.environment}-infrastructure-dashboard",
            dashboard_body=pulumi.Output.json_dumps(infra_dashboard_body),
            opts=ResourceOptions(parent=self)
        )
        dashboards["infrastructure"] = infra_dashboard

        return dashboards

    def _create_custom_metrics(self) -> Dict[str, aws.cloudwatch.LogMetricFilter]:
        """Create custom metric filters for application logs"""
        metrics = {}

        # Error rate metric from application logs
        error_metric = aws.cloudwatch.LogMetricFilter(
            f"{self.name}-error-rate-metric",
            name=f"{self.environment}-error-rate",
            log_group_name=f"/application/backend/{self.environment}",
            filter_pattern='[timestamp, request_id, level="ERROR", ...]',
            metric_transformation=aws.cloudwatch.LogMetricFilterMetricTransformationArgs(
                name="ErrorRate",
                namespace="Custom/Application",
                value="1",
                default_value=0,
                unit="Count"
            ),
            opts=ResourceOptions(parent=self)
        )
        metrics["error_rate"] = error_metric

        # Response time metric
        response_time_metric = aws.cloudwatch.LogMetricFilter(
            f"{self.name}-response-time-metric",
            name=f"{self.environment}-response-time",
            log_group_name=f"/application/backend/{self.environment}",
            filter_pattern='[timestamp, request_id, level, message, response_time]',
            metric_transformation=aws.cloudwatch.LogMetricFilterMetricTransformationArgs(
                name="ResponseTime",
                namespace="Custom/Application",
                value="$response_time",
                default_value=0,
                unit="Milliseconds"
            ),
            opts=ResourceOptions(parent=self)
        )
        metrics["response_time"] = response_time_metric

        return metrics

    def _deploy_kubernetes_monitoring(self) -> Dict[str, pulumi.Output]:
        """Deploy Prometheus and Grafana on EKS"""
        # Note: This is a simplified version. In production, you'd use Helm charts
        monitoring = {}

        # Prometheus namespace
        monitoring_namespace = k8s.core.v1.Namespace(
            f"{self.name}-monitoring-namespace",
            metadata=k8s.meta.v1.ObjectMetaArgs(
                name="monitoring"
            ),
            opts=ResourceOptions(parent=self)
        )

        # Prometheus ConfigMap
        prometheus_config = k8s.core.v1.ConfigMap(
            f"{self.name}-prometheus-config",
            metadata=k8s.meta.v1.ObjectMetaArgs(
                name="prometheus-config",
                namespace=monitoring_namespace.metadata.name
            ),
            data={
                "prometheus.yml": """
global:
  scrape_interval: 15s
  evaluation_interval: 15s

rule_files:
  - "/etc/prometheus/alert-rules.yml"

alerting:
  alertmanagers:
    - static_configs:
        - targets:
          - alertmanager:9093

scrape_configs:
  - job_name: 'kubernetes-apiservers'
    kubernetes_sd_configs:
    - role: endpoints
    scheme: https
    tls_config:
      ca_file: /var/run/secrets/kubernetes.io/serviceaccount/ca.crt
    bearer_token_file: /var/run/secrets/kubernetes.io/serviceaccount/token
    relabel_configs:
    - source_labels: [__meta_kubernetes_namespace, __meta_kubernetes_service_name, __meta_kubernetes_endpoint_port_name]
      action: keep
      regex: default;kubernetes;https

  - job_name: 'kubernetes-nodes'
    kubernetes_sd_configs:
    - role: node
    scheme: https
    tls_config:
      ca_file: /var/run/secrets/kubernetes.io/serviceaccount/ca.crt
    bearer_token_file: /var/run/secrets/kubernetes.io/serviceaccount/token

  - job_name: 'kubernetes-cadvisor'
    kubernetes_sd_configs:
    - role: node
    scheme: https
    metrics_path: /metrics/cadvisor
    tls_config:
      ca_file: /var/run/secrets/kubernetes.io/serviceaccount/ca.crt
    bearer_token_file: /var/run/secrets/kubernetes.io/serviceaccount/token

  - job_name: 'kubernetes-pods'
    kubernetes_sd_configs:
    - role: pod
    relabel_configs:
    - source_labels: [__meta_kubernetes_pod_annotation_prometheus_io_scrape]
      action: keep
      regex: true
"""
            },
            opts=ResourceOptions(parent=self)
        )

        # Grafana Service (LoadBalancer for external access)
        grafana_service = k8s.core.v1.Service(
            f"{self.name}-grafana-service",
            metadata=k8s.meta.v1.ObjectMetaArgs(
                name="grafana",
                namespace=monitoring_namespace.metadata.name
            ),
            spec=k8s.core.v1.ServiceSpecArgs(
                type="LoadBalancer",
                ports=[
                    k8s.core.v1.ServicePortArgs(
                        port=3000,
                        target_port=3000
                    )
                ],
                selector={
                    "app": "grafana"
                }
            ),
            opts=ResourceOptions(parent=self)
        )

        monitoring["grafana_url"] = grafana_service.status.load_balancer.ingress[0].hostname

        return monitoring

    def _create_otel_configuration(self) -> Dict[str, k8s.core.v1.ConfigMap]:
        """Create OpenTelemetry collector configuration"""
        otel_config = {}

        # OpenTelemetry Collector ConfigMap
        otel_collector_config = k8s.core.v1.ConfigMap(
            f"{self.name}-otel-config",
            metadata=k8s.meta.v1.ObjectMetaArgs(
                name="otel-collector-config",
                namespace="kube-system"
            ),
            data={
                "config.yaml": """
receivers:
  otlp:
    protocols:
      grpc:
        endpoint: 0.0.0.0:4317
      http:
        endpoint: 0.0.0.0:4318

  k8s_cluster:
    collection_interval: 10s

  kubeletstats:
    collection_interval: 20s
    auth_type: "serviceAccount"
    endpoint: "https://${K8S_NODE_NAME}:10250"

processors:
  batch:

  k8sattributes:
    auth_type: "serviceAccount"
    passthrough: false
    filter:
      node_from_env_var: K8S_NODE_NAME
    extract:
      metadata:
        - k8s.pod.name
        - k8s.pod.uid
        - k8s.deployment.name
        - k8s.namespace.name
        - k8s.node.name
        - k8s.pod.start_time

exporters:
  awsxray:
    region: """ + aws.get_region().name + """

  awscloudwatchmetrics:
    region: """ + aws.get_region().name + """
    namespace: EKS/Cluster
    dimension_rollup_option: NoDimensionRollup
    metric_declarations:
      - dimensions: [ClusterName, Namespace, PodName]
        metric_name_selectors:
          - pod_cpu_utilization
          - pod_memory_utilization

service:
  pipelines:
    traces:
      receivers: [otlp]
      processors: [k8sattributes, batch]
      exporters: [awsxray]

    metrics:
      receivers: [otlp, k8s_cluster, kubeletstats]
      processors: [k8sattributes, batch]
      exporters: [awscloudwatchmetrics]
"""
            },
            opts=ResourceOptions(parent=self)
        )

        otel_config["collector"] = otel_collector_config

        return otel_config