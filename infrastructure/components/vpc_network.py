"""
VPC Network Component

Creates a multi-AZ VPC with public and private subnets, NAT gateways,
VPC endpoints, and security groups following AWS best practices.
"""

import pulumi
import pulumi_aws as aws
from typing import Dict, List, Optional
from pulumi import ComponentResource, ResourceOptions


class VPCNetwork(ComponentResource):
    """
    VPC Network component providing:
    - Multi-AZ VPC with public and private subnets
    - NAT gateways for each AZ (high availability)
    - VPC endpoints for AWS services
    - Security groups for different tiers
    - Network ACLs for additional security
    """

    def __init__(
        self,
        name: str,
        cidr_block: str,
        availability_zones: List[str],
        environment: str,
        enable_dns_hostnames: bool = True,
        enable_dns_support: bool = True,
        opts: Optional[ResourceOptions] = None
    ):
        """
        Initialize VPC Network

        Args:
            name: Resource name prefix
            cidr_block: VPC CIDR block (e.g., "10.0.0.0/16")
            availability_zones: List of AZs to use (minimum 3 for EKS)
            environment: Environment name
            enable_dns_hostnames: Enable DNS hostnames
            enable_dns_support: Enable DNS support
            opts: Pulumi resource options
        """
        super().__init__("custom:network:VPC", name, None, opts)

        self.name = name
        self.cidr_block = cidr_block
        self.availability_zones = availability_zones
        self.environment = environment

        # Create VPC
        self.vpc = self._create_vpc(enable_dns_hostnames, enable_dns_support)

        # Create Internet Gateway
        self.internet_gateway = self._create_internet_gateway()

        # Create subnets
        self.public_subnets = self._create_public_subnets()
        self.private_subnets = self._create_private_subnets()
        self.database_subnets = self._create_database_subnets()

        # Create NAT gateways
        self.nat_gateways = self._create_nat_gateways()

        # Create route tables
        self.public_route_table = self._create_public_route_table()
        self.private_route_tables = self._create_private_route_tables()

        # Create VPC endpoints
        self.vpc_endpoints = self._create_vpc_endpoints()

        # Create security groups
        self.security_groups = self._create_security_groups()

        # Create Network ACLs
        self.network_acls = self._create_network_acls()

        # Export important attributes
        self.register_outputs({
            "vpc_id": self.vpc.id,
            "vpc_cidr_block": self.vpc.cidr_block,
            "public_subnet_ids": [subnet.id for subnet in self.public_subnets],
            "private_subnet_ids": [subnet.id for subnet in self.private_subnets],
            "database_subnet_ids": [subnet.id for subnet in self.database_subnets],
            "nat_gateway_ids": [nat.id for nat in self.nat_gateways],
            "security_group_ids": {k: sg.id for k, sg in self.security_groups.items()},
            "vpc_endpoint_ids": {k: ep.id for k, ep in self.vpc_endpoints.items()},
            "internet_gateway_id": self.internet_gateway.id
        })

    def _create_vpc(self, enable_dns_hostnames: bool, enable_dns_support: bool) -> aws.ec2.Vpc:
        """Create the main VPC"""
        return aws.ec2.Vpc(
            f"{self.name}-vpc",
            cidr_block=self.cidr_block,
            enable_dns_hostnames=enable_dns_hostnames,
            enable_dns_support=enable_dns_support,
            tags={
                "Name": f"{self.name}-vpc",
                "Environment": self.environment,
                "Type": "Main VPC",
                "ManagedBy": "Pulumi",
                # EKS requires these tags for subnet discovery
                f"kubernetes.io/cluster/eks-{self.environment}": "shared"
            },
            opts=ResourceOptions(parent=self)
        )

    def _create_internet_gateway(self) -> aws.ec2.InternetGateway:
        """Create Internet Gateway"""
        igw = aws.ec2.InternetGateway(
            f"{self.name}-igw",
            vpc_id=self.vpc.id,
            tags={
                "Name": f"{self.name}-igw",
                "Environment": self.environment,
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )
        return igw

    def _create_public_subnets(self) -> List[aws.ec2.Subnet]:
        """Create public subnets in each AZ"""
        subnets = []

        for i, az in enumerate(self.availability_zones):
            # Calculate subnet CIDR (e.g., 10.0.1.0/24, 10.0.2.0/24, etc.)
            subnet_cidr = self._calculate_subnet_cidr(i, "public")

            subnet = aws.ec2.Subnet(
                f"{self.name}-public-{az}",
                vpc_id=self.vpc.id,
                cidr_block=subnet_cidr,
                availability_zone=az,
                map_public_ip_on_launch=True,
                tags={
                    "Name": f"{self.name}-public-{az}",
                    "Environment": self.environment,
                    "Type": "Public",
                    "Tier": "Web",
                    "ManagedBy": "Pulumi",
                    # EKS tags for subnet discovery
                    f"kubernetes.io/cluster/eks-{self.environment}": "shared",
                    "kubernetes.io/role/elb": "1"
                },
                opts=ResourceOptions(parent=self)
            )
            subnets.append(subnet)

        return subnets

    def _create_private_subnets(self) -> List[aws.ec2.Subnet]:
        """Create private subnets in each AZ"""
        subnets = []

        for i, az in enumerate(self.availability_zones):
            # Calculate subnet CIDR (e.g., 10.0.11.0/24, 10.0.12.0/24, etc.)
            subnet_cidr = self._calculate_subnet_cidr(i + 10, "private")

            subnet = aws.ec2.Subnet(
                f"{self.name}-private-{az}",
                vpc_id=self.vpc.id,
                cidr_block=subnet_cidr,
                availability_zone=az,
                map_public_ip_on_launch=False,
                tags={
                    "Name": f"{self.name}-private-{az}",
                    "Environment": self.environment,
                    "Type": "Private",
                    "Tier": "Application",
                    "ManagedBy": "Pulumi",
                    # EKS tags for subnet discovery
                    f"kubernetes.io/cluster/eks-{self.environment}": "shared",
                    "kubernetes.io/role/internal-elb": "1"
                },
                opts=ResourceOptions(parent=self)
            )
            subnets.append(subnet)

        return subnets

    def _create_database_subnets(self) -> List[aws.ec2.Subnet]:
        """Create database subnets in each AZ"""
        subnets = []

        for i, az in enumerate(self.availability_zones):
            # Calculate subnet CIDR (e.g., 10.0.21.0/24, 10.0.22.0/24, etc.)
            subnet_cidr = self._calculate_subnet_cidr(i + 20, "database")

            subnet = aws.ec2.Subnet(
                f"{self.name}-database-{az}",
                vpc_id=self.vpc.id,
                cidr_block=subnet_cidr,
                availability_zone=az,
                map_public_ip_on_launch=False,
                tags={
                    "Name": f"{self.name}-database-{az}",
                    "Environment": self.environment,
                    "Type": "Private",
                    "Tier": "Database",
                    "ManagedBy": "Pulumi"
                },
                opts=ResourceOptions(parent=self)
            )
            subnets.append(subnet)

        return subnets

    def _calculate_subnet_cidr(self, subnet_num: int, tier: str) -> str:
        """Calculate subnet CIDR based on VPC CIDR and subnet number"""
        # Extract the base IP and prefix from VPC CIDR
        # Assumes /16 VPC CIDR, creates /24 subnets
        base_ip = self.cidr_block.split('/')[0]
        octets = base_ip.split('.')

        # For /16 VPC, create /24 subnets
        return f"{octets[0]}.{octets[1]}.{subnet_num}.0/24"

    def _create_nat_gateways(self) -> List[aws.ec2.NatGateway]:
        """Create NAT gateways in each public subnet for HA"""
        nat_gateways = []

        for i, (az, subnet) in enumerate(zip(self.availability_zones, self.public_subnets)):
            # Allocate Elastic IP
            eip = aws.ec2.Eip(
                f"{self.name}-nat-eip-{az}",
                domain="vpc",
                tags={
                    "Name": f"{self.name}-nat-eip-{az}",
                    "Environment": self.environment,
                    "ManagedBy": "Pulumi"
                },
                opts=ResourceOptions(parent=self)
            )

            # Create NAT Gateway
            nat = aws.ec2.NatGateway(
                f"{self.name}-nat-{az}",
                subnet_id=subnet.id,
                allocation_id=eip.id,
                tags={
                    "Name": f"{self.name}-nat-{az}",
                    "Environment": self.environment,
                    "AvailabilityZone": az,
                    "ManagedBy": "Pulumi"
                },
                opts=ResourceOptions(parent=self, depends_on=[self.internet_gateway])
            )
            nat_gateways.append(nat)

        return nat_gateways

    def _create_public_route_table(self) -> aws.ec2.RouteTable:
        """Create public route table with Internet Gateway route"""
        rt = aws.ec2.RouteTable(
            f"{self.name}-public-rt",
            vpc_id=self.vpc.id,
            tags={
                "Name": f"{self.name}-public-rt",
                "Environment": self.environment,
                "Type": "Public",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )

        # Route to Internet Gateway
        aws.ec2.Route(
            f"{self.name}-public-route",
            route_table_id=rt.id,
            destination_cidr_block="0.0.0.0/0",
            gateway_id=self.internet_gateway.id,
            opts=ResourceOptions(parent=self)
        )

        # Associate with public subnets
        for i, subnet in enumerate(self.public_subnets):
            aws.ec2.RouteTableAssociation(
                f"{self.name}-public-rta-{i}",
                subnet_id=subnet.id,
                route_table_id=rt.id,
                opts=ResourceOptions(parent=self)
            )

        return rt

    def _create_private_route_tables(self) -> List[aws.ec2.RouteTable]:
        """Create private route tables with NAT Gateway routes"""
        route_tables = []

        for i, (az, subnet, nat) in enumerate(zip(
            self.availability_zones,
            self.private_subnets,
            self.nat_gateways
        )):
            rt = aws.ec2.RouteTable(
                f"{self.name}-private-rt-{az}",
                vpc_id=self.vpc.id,
                tags={
                    "Name": f"{self.name}-private-rt-{az}",
                    "Environment": self.environment,
                    "Type": "Private",
                    "AvailabilityZone": az,
                    "ManagedBy": "Pulumi"
                },
                opts=ResourceOptions(parent=self)
            )

            # Route to NAT Gateway
            aws.ec2.Route(
                f"{self.name}-private-route-{az}",
                route_table_id=rt.id,
                destination_cidr_block="0.0.0.0/0",
                nat_gateway_id=nat.id,
                opts=ResourceOptions(parent=self)
            )

            # Associate with private subnet
            aws.ec2.RouteTableAssociation(
                f"{self.name}-private-rta-{az}",
                subnet_id=subnet.id,
                route_table_id=rt.id,
                opts=ResourceOptions(parent=self)
            )

            # Associate with corresponding database subnet
            aws.ec2.RouteTableAssociation(
                f"{self.name}-database-rta-{az}",
                subnet_id=self.database_subnets[i].id,
                route_table_id=rt.id,
                opts=ResourceOptions(parent=self)
            )

            route_tables.append(rt)

        return route_tables

    def _create_vpc_endpoints(self) -> Dict[str, aws.ec2.VpcEndpoint]:
        """Create VPC endpoints for AWS services"""
        endpoints = {}

        # Gateway endpoints (free)
        s3_endpoint = aws.ec2.VpcEndpoint(
            f"{self.name}-s3-endpoint",
            vpc_id=self.vpc.id,
            service_name=f"com.amazonaws.{aws.get_region().name}.s3",
            vpc_endpoint_type="Gateway",
            route_table_ids=[rt.id for rt in self.private_route_tables] + [self.public_route_table.id],
            tags={
                "Name": f"{self.name}-s3-endpoint",
                "Environment": self.environment,
                "Service": "S3",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )
        endpoints["s3"] = s3_endpoint

        dynamodb_endpoint = aws.ec2.VpcEndpoint(
            f"{self.name}-dynamodb-endpoint",
            vpc_id=self.vpc.id,
            service_name=f"com.amazonaws.{aws.get_region().name}.dynamodb",
            vpc_endpoint_type="Gateway",
            route_table_ids=[rt.id for rt in self.private_route_tables] + [self.public_route_table.id],
            tags={
                "Name": f"{self.name}-dynamodb-endpoint",
                "Environment": self.environment,
                "Service": "DynamoDB",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )
        endpoints["dynamodb"] = dynamodb_endpoint

        # Interface endpoints (for high-traffic services in production)
        if self.environment == "prod":
            interface_services = [
                "ec2", "ecr.dkr", "ecr.api", "logs", "monitoring",
                "secretsmanager", "kms", "ssm"
            ]

            for service in interface_services:
                endpoint = aws.ec2.VpcEndpoint(
                    f"{self.name}-{service.replace('.', '-')}-endpoint",
                    vpc_id=self.vpc.id,
                    service_name=f"com.amazonaws.{aws.get_region().name}.{service}",
                    vpc_endpoint_type="Interface",
                    subnet_ids=[subnet.id for subnet in self.private_subnets],
                    security_group_ids=[self.security_groups["vpc_endpoint"].id],
                    private_dns_enabled=True,
                    tags={
                        "Name": f"{self.name}-{service}-endpoint",
                        "Environment": self.environment,
                        "Service": service,
                        "ManagedBy": "Pulumi"
                    },
                    opts=ResourceOptions(parent=self)
                )
                endpoints[service] = endpoint

        return endpoints

    def _create_security_groups(self) -> Dict[str, aws.ec2.SecurityGroup]:
        """Create security groups for different tiers"""
        security_groups = {}

        # Web tier security group (ALB/NLB)
        web_sg = aws.ec2.SecurityGroup(
            f"{self.name}-web-sg",
            description="Security group for web tier (load balancers)",
            vpc_id=self.vpc.id,
            ingress=[
                aws.ec2.SecurityGroupIngressArgs(
                    description="HTTP",
                    from_port=80,
                    to_port=80,
                    protocol="tcp",
                    cidr_blocks=["0.0.0.0/0"]
                ),
                aws.ec2.SecurityGroupIngressArgs(
                    description="HTTPS",
                    from_port=443,
                    to_port=443,
                    protocol="tcp",
                    cidr_blocks=["0.0.0.0/0"]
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
                "Name": f"{self.name}-web-sg",
                "Environment": self.environment,
                "Tier": "Web",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )
        security_groups["web"] = web_sg

        # Application tier security group
        app_sg = aws.ec2.SecurityGroup(
            f"{self.name}-app-sg",
            description="Security group for application tier",
            vpc_id=self.vpc.id,
            ingress=[
                aws.ec2.SecurityGroupIngressArgs(
                    description="HTTP from web tier",
                    from_port=80,
                    to_port=80,
                    protocol="tcp",
                    security_groups=[web_sg.id]
                ),
                aws.ec2.SecurityGroupIngressArgs(
                    description="HTTPS from web tier",
                    from_port=443,
                    to_port=443,
                    protocol="tcp",
                    security_groups=[web_sg.id]
                ),
                aws.ec2.SecurityGroupIngressArgs(
                    description="Custom app ports from web tier",
                    from_port=8080,
                    to_port=8090,
                    protocol="tcp",
                    security_groups=[web_sg.id]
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
                "Name": f"{self.name}-app-sg",
                "Environment": self.environment,
                "Tier": "Application",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )
        security_groups["app"] = app_sg

        # Database tier security group
        db_sg = aws.ec2.SecurityGroup(
            f"{self.name}-db-sg",
            description="Security group for database tier",
            vpc_id=self.vpc.id,
            ingress=[
                aws.ec2.SecurityGroupIngressArgs(
                    description="MySQL/Aurora from app tier",
                    from_port=3306,
                    to_port=3306,
                    protocol="tcp",
                    security_groups=[app_sg.id]
                ),
                aws.ec2.SecurityGroupIngressArgs(
                    description="PostgreSQL from app tier",
                    from_port=5432,
                    to_port=5432,
                    protocol="tcp",
                    security_groups=[app_sg.id]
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
                "Name": f"{self.name}-db-sg",
                "Environment": self.environment,
                "Tier": "Database",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )
        security_groups["database"] = db_sg

        # MSK security group
        msk_sg = aws.ec2.SecurityGroup(
            f"{self.name}-msk-sg",
            description="Security group for MSK cluster",
            vpc_id=self.vpc.id,
            ingress=[
                aws.ec2.SecurityGroupIngressArgs(
                    description="Kafka from app tier",
                    from_port=9092,
                    to_port=9098,
                    protocol="tcp",
                    security_groups=[app_sg.id]
                ),
                aws.ec2.SecurityGroupIngressArgs(
                    description="Zookeeper from app tier",
                    from_port=2181,
                    to_port=2181,
                    protocol="tcp",
                    security_groups=[app_sg.id]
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
                "Name": f"{self.name}-msk-sg",
                "Environment": self.environment,
                "Service": "MSK",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )
        security_groups["msk"] = msk_sg

        # VPC Endpoint security group
        vpc_endpoint_sg = aws.ec2.SecurityGroup(
            f"{self.name}-vpc-endpoint-sg",
            description="Security group for VPC endpoints",
            vpc_id=self.vpc.id,
            ingress=[
                aws.ec2.SecurityGroupIngressArgs(
                    description="HTTPS from VPC",
                    from_port=443,
                    to_port=443,
                    protocol="tcp",
                    cidr_blocks=[self.vpc.cidr_block]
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
                "Name": f"{self.name}-vpc-endpoint-sg",
                "Environment": self.environment,
                "Service": "VPCEndpoints",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )
        security_groups["vpc_endpoint"] = vpc_endpoint_sg

        return security_groups

    def _create_network_acls(self) -> Dict[str, aws.ec2.NetworkAcl]:
        """Create Network ACLs for additional security"""
        acls = {}

        # Public subnet NACL
        public_nacl = aws.ec2.NetworkAcl(
            f"{self.name}-public-nacl",
            vpc_id=self.vpc.id,
            tags={
                "Name": f"{self.name}-public-nacl",
                "Environment": self.environment,
                "Tier": "Public",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )

        # Public NACL rules
        aws.ec2.NetworkAclRule(
            f"{self.name}-public-nacl-ingress-http",
            network_acl_id=public_nacl.id,
            rule_number=100,
            protocol="tcp",
            rule_action="allow",
            from_port=80,
            to_port=80,
            cidr_block="0.0.0.0/0",
            opts=ResourceOptions(parent=self)
        )

        aws.ec2.NetworkAclRule(
            f"{self.name}-public-nacl-ingress-https",
            network_acl_id=public_nacl.id,
            rule_number=110,
            protocol="tcp",
            rule_action="allow",
            from_port=443,
            to_port=443,
            cidr_block="0.0.0.0/0",
            opts=ResourceOptions(parent=self)
        )

        aws.ec2.NetworkAclRule(
            f"{self.name}-public-nacl-egress-all",
            network_acl_id=public_nacl.id,
            rule_number=100,
            protocol="-1",
            rule_action="allow",
            cidr_block="0.0.0.0/0",
            egress=True,
            opts=ResourceOptions(parent=self)
        )

        # Associate with public subnets
        for i, subnet in enumerate(self.public_subnets):
            aws.ec2.NetworkAclAssociation(
                f"{self.name}-public-nacl-assoc-{i}",
                network_acl_id=public_nacl.id,
                subnet_id=subnet.id,
                opts=ResourceOptions(parent=self)
            )

        acls["public"] = public_nacl

        return acls