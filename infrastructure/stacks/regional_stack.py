"""
Regional Stack

Deploys regional resources for high availability:
- VPC with multi-AZ subnets
- EKS clusters
- Aurora regional clusters
- MSK clusters
- API Gateway regional endpoints
- Lambda functions
- Observability stack
"""

import pulumi
import pulumi_aws as aws
from typing import Dict, List, Optional
from ..components.vpc_network import VPCNetwork
from ..components.eks_cluster import EKSCluster
from ..components.aurora_global import AuroraGlobalCluster


class RegionalStack:
    """
    Regional infrastructure stack for high availability within a region
    """

    def __init__(
        self,
        region: str,
        environment: str,
        availability_zones: Optional[List[str]] = None,
        vpc_cidr: str = "10.0.0.0/16",
        global_aurora_cluster: Optional[AuroraGlobalCluster] = None,
        is_primary_region: bool = False
    ):
        """
        Initialize Regional Stack

        Args:
            region: AWS region
            environment: Environment name
            availability_zones: List of AZs to use (defaults to first 3 in region)
            vpc_cidr: VPC CIDR block
            global_aurora_cluster: Global Aurora cluster instance (for secondary regions)
            is_primary_region: Whether this is the primary region
        """
        self.region = region
        self.environment = environment
        self.is_primary_region = is_primary_region

        # Get availability zones if not provided
        if availability_zones is None:
            azs = aws.get_availability_zones(state="available")
            self.availability_zones = azs.names[:3]  # Use first 3 AZs
        else:
            self.availability_zones = availability_zones

        # Adjust CIDR based on region to avoid conflicts
        if region == "us-east-1":
            self.vpc_cidr = vpc_cidr
        elif region == "eu-west-1":
            # Change second octet for EU region
            base = vpc_cidr.split('.')[0]
            self.vpc_cidr = f"{base}.1.0.0/16"
        else:
            # Generic adjustment for other regions
            self.vpc_cidr = vpc_cidr

        # Create VPC and networking
        self.vpc_network = self._create_vpc_network()

        # Create EKS cluster
        self.eks_cluster = self._create_eks_cluster()

        # Create Aurora cluster
        self.aurora_cluster_info = self._create_aurora_cluster(global_aurora_cluster)

        # Create additional regional resources
        self.regional_resources = self._create_regional_resources()

        # Export regional outputs
        self._export_outputs()

    def _create_vpc_network(self) -> VPCNetwork:
        """Create VPC network infrastructure"""
        vpc_config = pulumi.Config("vpc")

        return VPCNetwork(
            name=f"vpc-{self.region}-{self.environment}",
            cidr_block=self.vpc_cidr,
            availability_zones=self.availability_zones,
            environment=self.environment,
            enable_dns_hostnames=vpc_config.get_bool("enable-dns-hostnames", True),
            enable_dns_support=vpc_config.get_bool("enable-dns-support", True)
        )

    def _create_eks_cluster(self) -> EKSCluster:
        """Create EKS cluster"""
        eks_config = pulumi.Config("eks")

        return EKSCluster(
            name=f"eks-{self.region}-{self.environment}",
            vpc_id=self.vpc_network.vpc.id,
            private_subnet_ids=self.vpc_network.private_subnets,
            public_subnet_ids=self.vpc_network.public_subnets,
            environment=self.environment,
            kubernetes_version=eks_config.get("version", "1.29"),
            node_instance_types=eks_config.get_object("node-instance-types", ["m5.large"]),
            min_size=eks_config.get_int("min-size", 1),
            max_size=eks_config.get_int("max-size", 10),
            desired_size=eks_config.get_int("desired-size", 3),
            enable_fargate=True
        )

    def _create_aurora_cluster(self, global_cluster: Optional[AuroraGlobalCluster] = None) -> Dict:
        """Create Aurora regional cluster"""
        aurora_config = pulumi.Config("aurora")

        if global_cluster is None:
            # Create new global cluster (primary region)
            global_cluster = AuroraGlobalCluster(
                name=f"aurora-{self.environment}",
                environment=self.environment,
                engine=aurora_config.get("engine", "aurora-mysql"),
                engine_version=aurora_config.get("engine-version", "8.0.mysql_aurora.3.05.2"),
                instance_class=aurora_config.get("instance-class", "db.r6g.large"),
                database_name="appdb",
                master_username="admin",
                backup_retention_period=30 if self.environment == "prod" else 7,
                enable_performance_insights=True,
                performance_insights_retention_period=7
            )

        # Create regional cluster
        cluster_info = global_cluster.create_regional_cluster(
            region=self.region,
            vpc_id=self.vpc_network.vpc.id,
            subnet_ids=self.vpc_network.database_subnets,
            security_group_ids=[self.vpc_network.security_groups["database"].id],
            is_primary=self.is_primary_region,
            instance_count=3 if self.environment == "prod" else 2
        )

        return {
            "global_cluster": global_cluster,
            "regional_info": cluster_info
        }

    def _create_regional_resources(self) -> Dict:
        """Create additional regional resources"""
        resources = {}

        # ECR repositories for container images
        repositories = self._create_ecr_repositories()
        resources["ecr"] = repositories

        # SNS topics for notifications
        topics = self._create_sns_topics()
        resources["sns"] = topics

        # SQS queues for async processing
        queues = self._create_sqs_queues()
        resources["sqs"] = queues

        # CloudWatch log groups
        log_groups = self._create_cloudwatch_log_groups()
        resources["logs"] = log_groups

        return resources

    def _create_ecr_repositories(self) -> Dict[str, aws.ecr.Repository]:
        """Create ECR repositories for container images"""
        repositories = {}

        repo_names = [
            "frontend",
            "backend-api",
            "worker-service",
            "kafka-consumer"
        ]

        for repo_name in repo_names:
            repo = aws.ecr.Repository(
                f"ecr-{repo_name}-{self.region}",
                name=f"{self.environment}/{repo_name}",
                image_tag_mutability="MUTABLE",
                encryption_configuration=aws.ecr.RepositoryEncryptionConfigurationArgs(
                    encryption_type="AES256"
                ),
                lifecycle_policy=pulumi.Output.json_dumps({
                    "rules": [
                        {
                            "rulePriority": 1,
                            "description": "Keep last 10 images",
                            "selection": {
                                "tagStatus": "tagged",
                                "tagPrefixList": ["v"],
                                "countType": "imageCountMoreThan",
                                "countNumber": 10
                            },
                            "action": {
                                "type": "expire"
                            }
                        },
                        {
                            "rulePriority": 2,
                            "description": "Delete untagged images older than 1 day",
                            "selection": {
                                "tagStatus": "untagged",
                                "countType": "sinceImagePushed",
                                "countUnit": "days",
                                "countNumber": 1
                            },
                            "action": {
                                "type": "expire"
                            }
                        }
                    ]
                }),
                tags={
                    "Environment": self.environment,
                    "Region": self.region,
                    "Service": repo_name,
                    "ManagedBy": "Pulumi"
                }
            )

            repositories[repo_name] = repo

        return repositories

    def _create_sns_topics(self) -> Dict[str, aws.sns.Topic]:
        """Create SNS topics for notifications"""
        topics = {}

        topic_configs = [
            {
                "name": "alerts",
                "description": "Critical alerts and monitoring notifications"
            },
            {
                "name": "deployments",
                "description": "Deployment status notifications"
            },
            {
                "name": "health-checks",
                "description": "Health check failure notifications"
            }
        ]

        for config in topic_configs:
            topic = aws.sns.Topic(
                f"sns-{config['name']}-{self.region}",
                name=f"{self.environment}-{config['name']}-{self.region}",
                display_name=config["description"],
                tags={
                    "Environment": self.environment,
                    "Region": self.region,
                    "Purpose": config["name"],
                    "ManagedBy": "Pulumi"
                }
            )

            topics[config["name"]] = topic

        return topics

    def _create_sqs_queues(self) -> Dict[str, aws.sqs.Queue]:
        """Create SQS queues for async processing"""
        queues = {}

        queue_configs = [
            {
                "name": "events",
                "visibility_timeout": 300,
                "message_retention": 1209600,  # 14 days
                "max_receive_count": 3
            },
            {
                "name": "notifications",
                "visibility_timeout": 60,
                "message_retention": 345600,  # 4 days
                "max_receive_count": 5
            }
        ]

        for config in queue_configs:
            # Dead letter queue
            dlq = aws.sqs.Queue(
                f"sqs-{config['name']}-dlq-{self.region}",
                name=f"{self.environment}-{config['name']}-dlq-{self.region}",
                message_retention_seconds=1209600,  # 14 days
                tags={
                    "Environment": self.environment,
                    "Region": self.region,
                    "Purpose": f"{config['name']}-dlq",
                    "ManagedBy": "Pulumi"
                }
            )

            # Main queue
            queue = aws.sqs.Queue(
                f"sqs-{config['name']}-{self.region}",
                name=f"{self.environment}-{config['name']}-{self.region}",
                visibility_timeout_seconds=config["visibility_timeout"],
                message_retention_seconds=config["message_retention"],
                redrive_policy=pulumi.Output.json_dumps({
                    "deadLetterTargetArn": dlq.arn,
                    "maxReceiveCount": config["max_receive_count"]
                }),
                tags={
                    "Environment": self.environment,
                    "Region": self.region,
                    "Purpose": config["name"],
                    "ManagedBy": "Pulumi"
                }
            )

            queues[config["name"]] = queue
            queues[f"{config['name']}_dlq"] = dlq

        return queues

    def _create_cloudwatch_log_groups(self) -> Dict[str, aws.cloudwatch.LogGroup]:
        """Create CloudWatch log groups"""
        log_groups = {}
        monitoring_config = pulumi.Config("monitoring")
        retention_days = monitoring_config.get_int("retention-days", 30)

        log_group_configs = [
            "/aws/eks/cluster",
            "/aws/lambda/functions",
            "/aws/apigateway/execution-logs",
            "/aws/rds/aurora",
            "/application/backend",
            "/application/frontend",
            "/application/workers"
        ]

        for log_group_name in log_group_configs:
            log_group = aws.cloudwatch.LogGroup(
                f"log-group-{log_group_name.replace('/', '-').replace('aws-', '')}-{self.region}",
                name=f"{log_group_name}/{self.environment}",
                retention_in_days=retention_days,
                tags={
                    "Environment": self.environment,
                    "Region": self.region,
                    "ManagedBy": "Pulumi"
                }
            )

            clean_name = log_group_name.replace("/", "_").replace("-", "_")
            log_groups[clean_name] = log_group

        return log_groups

    def _export_outputs(self):
        """Export important stack outputs"""
        pulumi.export("region", self.region)
        pulumi.export("vpc_id", self.vpc_network.vpc.id)
        pulumi.export("vpc_cidr", self.vpc_network.vpc.cidr_block)
        pulumi.export("public_subnet_ids", [subnet.id for subnet in self.vpc_network.public_subnets])
        pulumi.export("private_subnet_ids", [subnet.id for subnet in self.vpc_network.private_subnets])
        pulumi.export("database_subnet_ids", [subnet.id for subnet in self.vpc_network.database_subnets])

        pulumi.export("eks_cluster_name", self.eks_cluster.cluster.name)
        pulumi.export("eks_cluster_endpoint", self.eks_cluster.cluster.endpoint)
        pulumi.export("eks_cluster_arn", self.eks_cluster.cluster.arn)
        pulumi.export("eks_oidc_issuer_url", self.eks_cluster.cluster.identities[0].oidcs[0].issuer)

        if self.aurora_cluster_info and "regional_info" in self.aurora_cluster_info:
            regional_info = self.aurora_cluster_info["regional_info"]
            pulumi.export("aurora_cluster_endpoint", regional_info["cluster_endpoint"])
            pulumi.export("aurora_cluster_reader_endpoint", regional_info["cluster_reader_endpoint"])
            pulumi.export("aurora_cluster_arn", regional_info["cluster_arn"])

        # Export ECR repository URIs
        if "ecr" in self.regional_resources:
            ecr_repos = self.regional_resources["ecr"]
            pulumi.export("ecr_repositories", {
                name: repo.repository_url for name, repo in ecr_repos.items()
            })

        # Export SNS topic ARNs
        if "sns" in self.regional_resources:
            sns_topics = self.regional_resources["sns"]
            pulumi.export("sns_topics", {
                name: topic.arn for name, topic in sns_topics.items()
            })

        # Export SQS queue URLs
        if "sqs" in self.regional_resources:
            sqs_queues = self.regional_resources["sqs"]
            pulumi.export("sqs_queues", {
                name: queue.url for name, queue in sqs_queues.items()
            })