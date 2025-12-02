"""
EKS Cluster Component

Creates a production-ready EKS cluster with:
- Multi-AZ deployment across 3 availability zones
- Managed node groups with auto-scaling
- Fargate profiles for serverless workloads
- Essential add-ons (CoreDNS, kube-proxy, VPC CNI)
- OIDC provider for service account authentication
- Security best practices
"""

import pulumi
import pulumi_aws as aws
import pulumi_eks as eks
from typing import Dict, List, Optional, Any
from pulumi import ComponentResource, ResourceOptions


class EKSCluster(ComponentResource):
    """
    EKS Cluster component providing:
    - Production-ready EKS cluster configuration
    - Managed node groups with auto-scaling
    - Fargate profiles for serverless workloads
    - Essential EKS add-ons
    - OIDC provider for service accounts
    - Security groups and IAM roles
    """

    def __init__(
        self,
        name: str,
        vpc_id: str,
        private_subnet_ids: List[str],
        public_subnet_ids: List[str],
        environment: str,
        kubernetes_version: str = "1.29",
        node_instance_types: List[str] = ["m5.large"],
        min_size: int = 1,
        max_size: int = 10,
        desired_size: int = 3,
        enable_fargate: bool = True,
        opts: Optional[ResourceOptions] = None
    ):
        """
        Initialize EKS Cluster

        Args:
            name: Resource name prefix
            vpc_id: VPC ID where cluster will be created
            private_subnet_ids: Private subnet IDs for worker nodes
            public_subnet_ids: Public subnet IDs for load balancers
            environment: Environment name
            kubernetes_version: Kubernetes version
            node_instance_types: Instance types for worker nodes
            min_size: Minimum number of worker nodes
            max_size: Maximum number of worker nodes
            desired_size: Desired number of worker nodes
            enable_fargate: Enable Fargate profiles
            opts: Pulumi resource options
        """
        super().__init__("custom:eks:Cluster", name, None, opts)

        self.name = name
        self.vpc_id = vpc_id
        self.private_subnet_ids = private_subnet_ids
        self.public_subnet_ids = public_subnet_ids
        self.environment = environment
        self.kubernetes_version = kubernetes_version
        self.enable_fargate = enable_fargate

        # Create cluster security group
        self.cluster_security_group = self._create_cluster_security_group()

        # Create node security group
        self.node_security_group = self._create_node_security_group()

        # Create IAM roles
        self.cluster_role = self._create_cluster_role()
        self.node_role = self._create_node_role()
        self.fargate_role = self._create_fargate_role() if enable_fargate else None

        # Create the EKS cluster
        self.cluster = self._create_eks_cluster()

        # Create OIDC provider
        self.oidc_provider = self._create_oidc_provider()

        # Create managed node groups
        self.node_groups = self._create_managed_node_groups(
            node_instance_types, min_size, max_size, desired_size
        )

        # Create Fargate profiles
        self.fargate_profiles = self._create_fargate_profiles() if enable_fargate else []

        # Install essential add-ons
        self.addons = self._create_addons()

        # Create additional IAM roles for common services
        self.service_roles = self._create_service_roles()

        # Export important attributes
        self.register_outputs({
            "cluster_name": self.cluster.name,
            "cluster_endpoint": self.cluster.endpoint,
            "cluster_arn": self.cluster.arn,
            "cluster_version": self.cluster.version,
            "cluster_security_group_id": self.cluster_security_group.id,
            "node_security_group_id": self.node_security_group.id,
            "cluster_oidc_issuer_url": self.cluster.identities[0].oidcs[0].issuer,
            "oidc_provider_arn": self.oidc_provider.arn,
            "kubeconfig": self._generate_kubeconfig(),
            "node_group_names": [ng.name for ng in self.node_groups],
            "fargate_profile_names": [fp.name for fp in self.fargate_profiles] if self.fargate_profiles else []
        })

    def _create_cluster_security_group(self) -> aws.ec2.SecurityGroup:
        """Create security group for EKS cluster"""
        sg = aws.ec2.SecurityGroup(
            f"{self.name}-cluster-sg",
            description=f"EKS cluster security group for {self.environment}",
            vpc_id=self.vpc_id,
            ingress=[
                # Allow worker nodes to communicate with cluster API server
                aws.ec2.SecurityGroupIngressArgs(
                    description="HTTPS from worker nodes",
                    from_port=443,
                    to_port=443,
                    protocol="tcp",
                    self=True
                )
            ],
            egress=[
                aws.ec2.SecurityGroupEgressArgs(
                    description="All outbound traffic",
                    from_port=0,
                    to_port=0,
                    protocol="-1",
                    cidr_blocks=["0.0.0.0/0"]
                )
            ],
            tags={
                "Name": f"{self.name}-cluster-sg",
                "Environment": self.environment,
                "Service": "EKS-Cluster",
                "ManagedBy": "Pulumi",
                f"kubernetes.io/cluster/eks-{self.environment}": "owned"
            },
            opts=ResourceOptions(parent=self)
        )

        return sg

    def _create_node_security_group(self) -> aws.ec2.SecurityGroup:
        """Create security group for EKS worker nodes"""
        sg = aws.ec2.SecurityGroup(
            f"{self.name}-node-sg",
            description=f"EKS worker node security group for {self.environment}",
            vpc_id=self.vpc_id,
            ingress=[
                # Allow nodes to communicate with each other
                aws.ec2.SecurityGroupIngressArgs(
                    description="All traffic from self",
                    from_port=0,
                    to_port=0,
                    protocol="-1",
                    self=True
                ),
                # Allow pods to communicate with cluster API server
                aws.ec2.SecurityGroupIngressArgs(
                    description="HTTPS to cluster",
                    from_port=443,
                    to_port=443,
                    protocol="tcp",
                    security_groups=[self.cluster_security_group.id]
                ),
                # Allow ingress from load balancers
                aws.ec2.SecurityGroupIngressArgs(
                    description="HTTP from ALB",
                    from_port=80,
                    to_port=80,
                    protocol="tcp",
                    cidr_blocks=["10.0.0.0/8"]
                ),
                aws.ec2.SecurityGroupIngressArgs(
                    description="HTTPS from ALB",
                    from_port=443,
                    to_port=443,
                    protocol="tcp",
                    cidr_blocks=["10.0.0.0/8"]
                ),
                # NodePort range
                aws.ec2.SecurityGroupIngressArgs(
                    description="NodePort range",
                    from_port=30000,
                    to_port=32767,
                    protocol="tcp",
                    cidr_blocks=["10.0.0.0/8"]
                )
            ],
            egress=[
                aws.ec2.SecurityGroupEgressArgs(
                    description="All outbound traffic",
                    from_port=0,
                    to_port=0,
                    protocol="-1",
                    cidr_blocks=["0.0.0.0/0"]
                )
            ],
            tags={
                "Name": f"{self.name}-node-sg",
                "Environment": self.environment,
                "Service": "EKS-Nodes",
                "ManagedBy": "Pulumi",
                f"kubernetes.io/cluster/eks-{self.environment}": "owned"
            },
            opts=ResourceOptions(parent=self)
        )

        return sg

    def _create_cluster_role(self) -> aws.iam.Role:
        """Create IAM role for EKS cluster"""
        assume_role_policy = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"Service": "eks.amazonaws.com"},
                    "Action": "sts:AssumeRole"
                }
            ]
        }

        role = aws.iam.Role(
            f"{self.name}-cluster-role",
            assume_role_policy=pulumi.Output.json_dumps(assume_role_policy),
            tags={
                "Name": f"{self.name}-cluster-role",
                "Environment": self.environment,
                "Service": "EKS-Cluster",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )

        # Attach required policies
        policies = [
            "arn:aws:iam::aws:policy/AmazonEKSClusterPolicy"
        ]

        for i, policy in enumerate(policies):
            aws.iam.RolePolicyAttachment(
                f"{self.name}-cluster-policy-{i}",
                role=role.name,
                policy_arn=policy,
                opts=ResourceOptions(parent=self)
            )

        return role

    def _create_node_role(self) -> aws.iam.Role:
        """Create IAM role for EKS worker nodes"""
        assume_role_policy = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"Service": "ec2.amazonaws.com"},
                    "Action": "sts:AssumeRole"
                }
            ]
        }

        role = aws.iam.Role(
            f"{self.name}-node-role",
            assume_role_policy=pulumi.Output.json_dumps(assume_role_policy),
            tags={
                "Name": f"{self.name}-node-role",
                "Environment": self.environment,
                "Service": "EKS-Nodes",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )

        # Attach required policies
        policies = [
            "arn:aws:iam::aws:policy/AmazonEKSWorkerNodePolicy",
            "arn:aws:iam::aws:policy/AmazonEKS_CNI_Policy",
            "arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryReadOnly",
            "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"  # For session manager access
        ]

        for i, policy in enumerate(policies):
            aws.iam.RolePolicyAttachment(
                f"{self.name}-node-policy-{i}",
                role=role.name,
                policy_arn=policy,
                opts=ResourceOptions(parent=self)
            )

        return role

    def _create_fargate_role(self) -> aws.iam.Role:
        """Create IAM role for Fargate profiles"""
        assume_role_policy = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"Service": "eks-fargate-pods.amazonaws.com"},
                    "Action": "sts:AssumeRole"
                }
            ]
        }

        role = aws.iam.Role(
            f"{self.name}-fargate-role",
            assume_role_policy=pulumi.Output.json_dumps(assume_role_policy),
            tags={
                "Name": f"{self.name}-fargate-role",
                "Environment": self.environment,
                "Service": "EKS-Fargate",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )

        # Attach required policy
        aws.iam.RolePolicyAttachment(
            f"{self.name}-fargate-policy",
            role=role.name,
            policy_arn="arn:aws:iam::aws:policy/AmazonEKSFargatePodExecutionRolePolicy",
            opts=ResourceOptions(parent=self)
        )

        return role

    def _create_eks_cluster(self) -> aws.eks.Cluster:
        """Create the EKS cluster"""
        cluster = aws.eks.Cluster(
            f"eks-{self.environment}",
            version=self.kubernetes_version,
            role_arn=self.cluster_role.arn,

            vpc_config=aws.eks.ClusterVpcConfigArgs(
                subnet_ids=self.private_subnet_ids + self.public_subnet_ids,
                security_group_ids=[self.cluster_security_group.id],
                endpoint_private_access=True,
                endpoint_public_access=True,
                public_access_cidrs=["0.0.0.0/0"]  # Restrict in production
            ),

            # Enable logging
            enabled_cluster_log_types=[
                "api", "audit", "authenticator", "controllerManager", "scheduler"
            ],

            # Encryption at rest
            encryption_config=aws.eks.ClusterEncryptionConfigArgs(
                provider=aws.eks.ClusterEncryptionConfigProviderArgs(
                    key_arn=self._create_kms_key().arn
                ),
                resources=["secrets"]
            ),

            tags={
                "Name": f"eks-{self.environment}",
                "Environment": self.environment,
                "Service": "EKS",
                "ManagedBy": "Pulumi",
                "kubernetes.io/cluster/eks-{environment}": "owned"
            },

            opts=ResourceOptions(
                parent=self,
                depends_on=[self.cluster_role]
            )
        )

        return cluster

    def _create_kms_key(self) -> aws.kms.Key:
        """Create KMS key for EKS encryption"""
        key_policy = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Sid": "Enable IAM User Permissions",
                    "Effect": "Allow",
                    "Principal": {"AWS": f"arn:aws:iam::{aws.get_caller_identity().account_id}:root"},
                    "Action": "kms:*",
                    "Resource": "*"
                },
                {
                    "Sid": "Allow EKS Service",
                    "Effect": "Allow",
                    "Principal": {"Service": "eks.amazonaws.com"},
                    "Action": [
                        "kms:Decrypt",
                        "kms:DescribeKey"
                    ],
                    "Resource": "*"
                }
            ]
        }

        key = aws.kms.Key(
            f"{self.name}-eks-key",
            description=f"EKS encryption key for {self.environment}",
            policy=pulumi.Output.json_dumps(key_policy),
            tags={
                "Name": f"{self.name}-eks-key",
                "Environment": self.environment,
                "Service": "EKS",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )

        aws.kms.Alias(
            f"{self.name}-eks-key-alias",
            name=f"alias/eks-{self.environment}",
            target_key_id=key.key_id,
            opts=ResourceOptions(parent=self)
        )

        return key

    def _create_oidc_provider(self) -> aws.iam.OpenIdConnectProvider:
        """Create OIDC identity provider for service account authentication"""
        oidc_thumbprint = "9e99a48a9960b14926bb7f3b02e22da2b0ab7280"  # EKS OIDC root CA thumbprint

        provider = aws.iam.OpenIdConnectProvider(
            f"{self.name}-oidc",
            client_id_lists=["sts.amazonaws.com"],
            thumbprint_lists=[oidc_thumbprint],
            url=self.cluster.identities[0].oidcs[0].issuer,
            tags={
                "Name": f"{self.name}-oidc",
                "Environment": self.environment,
                "Service": "EKS",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self, depends_on=[self.cluster])
        )

        return provider

    def _create_managed_node_groups(
        self,
        instance_types: List[str],
        min_size: int,
        max_size: int,
        desired_size: int
    ) -> List[aws.eks.NodeGroup]:
        """Create managed node groups"""
        node_groups = []

        # Create node groups for different workload types
        node_group_configs = [
            {
                "name": "general",
                "instance_types": instance_types,
                "capacity_type": "ON_DEMAND",
                "min_size": min_size,
                "max_size": max_size,
                "desired_size": desired_size,
                "taints": []
            }
        ]

        # Add spot instance group for non-critical workloads in prod
        if self.environment == "prod":
            node_group_configs.append({
                "name": "spot",
                "instance_types": instance_types,
                "capacity_type": "SPOT",
                "min_size": 0,
                "max_size": max_size * 2,
                "desired_size": 0,  # Start with 0, scale up as needed
                "taints": [
                    aws.eks.NodeGroupTaintArgs(
                        key="spot-instance",
                        value="true",
                        effect="NO_SCHEDULE"
                    )
                ]
            })

        for config in node_group_configs:
            node_group = aws.eks.NodeGroup(
                f"{self.name}-ng-{config['name']}",
                cluster_name=self.cluster.name,
                node_group_name=f"{self.name}-ng-{config['name']}",
                node_role_arn=self.node_role.arn,
                subnet_ids=self.private_subnet_ids,

                instance_types=config["instance_types"],
                capacity_type=config["capacity_type"],

                scaling_config=aws.eks.NodeGroupScalingConfigArgs(
                    min_size=config["min_size"],
                    max_size=config["max_size"],
                    desired_size=config["desired_size"]
                ),

                update_config=aws.eks.NodeGroupUpdateConfigArgs(
                    max_unavailable_percentage=25
                ),

                # Launch template for advanced configuration
                launch_template=aws.eks.NodeGroupLaunchTemplateArgs(
                    id=self._create_launch_template(config["name"]).id,
                    version="$Latest"
                ),

                # Taints for workload isolation
                taints=config["taints"],

                tags={
                    "Name": f"{self.name}-ng-{config['name']}",
                    "Environment": self.environment,
                    "Service": "EKS",
                    "NodeGroup": config["name"],
                    "ManagedBy": "Pulumi",
                    f"kubernetes.io/cluster/eks-{self.environment}": "owned"
                },

                opts=ResourceOptions(
                    parent=self,
                    depends_on=[self.cluster, self.node_role]
                )
            )

            node_groups.append(node_group)

        return node_groups

    def _create_launch_template(self, node_group_name: str) -> aws.ec2.LaunchTemplate:
        """Create launch template for node groups"""
        user_data = """#!/bin/bash
/etc/eks/bootstrap.sh ${cluster_name}
# Install CloudWatch agent
yum install -y amazon-cloudwatch-agent
# Install Systems Manager agent
yum install -y amazon-ssm-agent
systemctl enable amazon-ssm-agent
systemctl start amazon-ssm-agent
"""

        template = aws.ec2.LaunchTemplate(
            f"{self.name}-lt-{node_group_name}",
            name=f"{self.name}-lt-{node_group_name}",

            vpc_security_group_ids=[self.node_security_group.id],

            user_data=pulumi.Output.all(self.cluster.name).apply(
                lambda args: pulumi.Output.secret(
                    user_data.replace("${cluster_name}", args[0])
                ).apply(lambda x: x)
            ),

            # Instance metadata service settings
            metadata_options=aws.ec2.LaunchTemplateMetadataOptionsArgs(
                http_endpoint="enabled",
                http_tokens="required",  # Require IMDSv2
                http_put_response_hop_limit=2,
                instance_metadata_tags="enabled"
            ),

            # Block device mapping for optimized storage
            block_device_mappings=[
                aws.ec2.LaunchTemplateBlockDeviceMappingArgs(
                    device_name="/dev/xvda",
                    ebs=aws.ec2.LaunchTemplateBlockDeviceMappingEbsArgs(
                        volume_size=50,  # GB
                        volume_type="gp3",
                        encrypted=True,
                        delete_on_termination=True
                    )
                )
            ],

            tags={
                "Name": f"{self.name}-lt-{node_group_name}",
                "Environment": self.environment,
                "Service": "EKS",
                "ManagedBy": "Pulumi"
            },

            opts=ResourceOptions(parent=self)
        )

        return template

    def _create_fargate_profiles(self) -> List[aws.eks.FargateProfile]:
        """Create Fargate profiles for serverless workloads"""
        if not self.enable_fargate or not self.fargate_role:
            return []

        profiles = []

        # Profile for kube-system namespace
        kube_system_profile = aws.eks.FargateProfile(
            f"{self.name}-fargate-kube-system",
            cluster_name=self.cluster.name,
            fargate_profile_name=f"{self.name}-fargate-kube-system",
            pod_execution_role_arn=self.fargate_role.arn,
            subnet_ids=self.private_subnet_ids,

            selectors=[
                aws.eks.FargateProfileSelectorArgs(
                    namespace="kube-system"
                )
            ],

            tags={
                "Name": f"{self.name}-fargate-kube-system",
                "Environment": self.environment,
                "Service": "EKS-Fargate",
                "Namespace": "kube-system",
                "ManagedBy": "Pulumi"
            },

            opts=ResourceOptions(parent=self, depends_on=[self.cluster, self.fargate_role])
        )
        profiles.append(kube_system_profile)

        # Profile for application workloads
        app_profile = aws.eks.FargateProfile(
            f"{self.name}-fargate-apps",
            cluster_name=self.cluster.name,
            fargate_profile_name=f"{self.name}-fargate-apps",
            pod_execution_role_arn=self.fargate_role.arn,
            subnet_ids=self.private_subnet_ids,

            selectors=[
                aws.eks.FargateProfileSelectorArgs(
                    namespace="default"
                ),
                aws.eks.FargateProfileSelectorArgs(
                    namespace="applications"
                )
            ],

            tags={
                "Name": f"{self.name}-fargate-apps",
                "Environment": self.environment,
                "Service": "EKS-Fargate",
                "Namespace": "applications",
                "ManagedBy": "Pulumi"
            },

            opts=ResourceOptions(parent=self, depends_on=[self.cluster, self.fargate_role])
        )
        profiles.append(app_profile)

        return profiles

    def _create_addons(self) -> List[aws.eks.Addon]:
        """Create essential EKS add-ons"""
        addons = []

        addon_configs = [
            {
                "name": "vpc-cni",
                "version": None,  # Use default version
                "config": {
                    "env": {
                        "ENABLE_POD_ENI": "true",
                        "ENABLE_PREFIX_DELEGATION": "true"
                    }
                }
            },
            {
                "name": "coredns",
                "version": None,
                "config": {}
            },
            {
                "name": "kube-proxy",
                "version": None,
                "config": {}
            },
            {
                "name": "aws-ebs-csi-driver",
                "version": None,
                "config": {}
            }
        ]

        for addon_config in addon_configs:
            addon = aws.eks.Addon(
                f"{self.name}-addon-{addon_config['name']}",
                cluster_name=self.cluster.name,
                addon_name=addon_config["name"],
                addon_version=addon_config["version"],
                configuration_values=pulumi.Output.json_dumps(addon_config["config"]) if addon_config["config"] else None,
                resolve_conflicts="OVERWRITE",
                tags={
                    "Name": f"{self.name}-addon-{addon_config['name']}",
                    "Environment": self.environment,
                    "Service": "EKS-Addon",
                    "ManagedBy": "Pulumi"
                },
                opts=ResourceOptions(parent=self, depends_on=[self.cluster])
            )
            addons.append(addon)

        return addons

    def _create_service_roles(self) -> Dict[str, aws.iam.Role]:
        """Create IAM roles for common Kubernetes services"""
        roles = {}

        # AWS Load Balancer Controller role
        alb_assume_role_policy = self.cluster.identities[0].oidcs[0].issuer.apply(
            lambda issuer: {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {
                            "Federated": self.oidc_provider.arn
                        },
                        "Action": "sts:AssumeRoleWithWebIdentity",
                        "Condition": {
                            "StringEquals": {
                                f"{issuer.replace('https://', '')}:sub": "system:serviceaccount:kube-system:aws-load-balancer-controller",
                                f"{issuer.replace('https://', '')}:aud": "sts.amazonaws.com"
                            }
                        }
                    }
                ]
            }
        )

        alb_role = aws.iam.Role(
            f"{self.name}-alb-controller-role",
            assume_role_policy=alb_assume_role_policy.apply(pulumi.Output.json_dumps),
            tags={
                "Name": f"{self.name}-alb-controller-role",
                "Environment": self.environment,
                "Service": "AWS-LB-Controller",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )

        # Attach ALB controller policy
        aws.iam.RolePolicyAttachment(
            f"{self.name}-alb-controller-policy",
            role=alb_role.name,
            policy_arn="arn:aws:iam::aws:policy/ElasticLoadBalancingFullAccess",
            opts=ResourceOptions(parent=self)
        )

        roles["alb_controller"] = alb_role

        return roles

    def _generate_kubeconfig(self) -> pulumi.Output[Dict[str, Any]]:
        """Generate kubeconfig for cluster access"""
        return pulumi.Output.all(
            self.cluster.name,
            self.cluster.endpoint,
            self.cluster.certificate_authority
        ).apply(lambda args: {
            "apiVersion": "v1",
            "kind": "Config",
            "clusters": [{
                "name": args[0],
                "cluster": {
                    "certificate-authority-data": args[2]["data"],
                    "server": args[1]
                }
            }],
            "contexts": [{
                "name": args[0],
                "context": {
                    "cluster": args[0],
                    "user": args[0]
                }
            }],
            "current-context": args[0],
            "users": [{
                "name": args[0],
                "user": {
                    "exec": {
                        "apiVersion": "client.authentication.k8s.io/v1beta1",
                        "command": "aws",
                        "args": [
                            "eks",
                            "get-token",
                            "--cluster-name",
                            args[0]
                        ]
                    }
                }
            }]
        })