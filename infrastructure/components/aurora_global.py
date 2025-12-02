"""
Aurora Global Database Component

Creates Aurora Global Database clusters with:
- Global cluster spanning multiple regions
- Regional clusters with read replicas
- Automated backups and point-in-time recovery
- Enhanced monitoring and performance insights
- Secrets Manager integration for credentials
"""

import pulumi
import pulumi_aws as aws
from typing import Dict, List, Optional
from pulumi import ComponentResource, ResourceOptions
import json


class AuroraGlobalCluster(ComponentResource):
    """
    Aurora Global Database component providing:
    - Global cluster with < 1 second RTO for database failover
    - Regional clusters with automatic failover
    - Enhanced security with encryption and secrets management
    - Performance monitoring and insights
    - Automated backups with point-in-time recovery
    """

    def __init__(
        self,
        name: str,
        environment: str,
        engine: str = "aurora-mysql",
        engine_version: str = "8.0.mysql_aurora.3.05.2",
        instance_class: str = "db.r6g.large",
        database_name: str = "appdb",
        master_username: str = "admin",
        backup_retention_period: int = 30,
        preferred_backup_window: str = "03:00-04:00",
        preferred_maintenance_window: str = "sun:04:00-sun:05:00",
        enable_performance_insights: bool = True,
        performance_insights_retention_period: int = 7,
        opts: Optional[ResourceOptions] = None
    ):
        """
        Initialize Aurora Global Database

        Args:
            name: Resource name prefix
            environment: Environment name
            engine: Database engine (aurora-mysql or aurora-postgresql)
            engine_version: Engine version
            instance_class: DB instance class
            database_name: Initial database name
            master_username: Master username
            backup_retention_period: Backup retention in days
            preferred_backup_window: Backup window in UTC
            preferred_maintenance_window: Maintenance window in UTC
            enable_performance_insights: Enable Performance Insights
            performance_insights_retention_period: Performance Insights retention in days
            opts: Pulumi resource options
        """
        super().__init__("custom:aurora:GlobalCluster", name, None, opts)

        self.name = name
        self.environment = environment
        self.engine = engine
        self.engine_version = engine_version
        self.instance_class = instance_class
        self.database_name = database_name
        self.master_username = master_username
        self.backup_retention_period = backup_retention_period
        self.preferred_backup_window = preferred_backup_window
        self.preferred_maintenance_window = preferred_maintenance_window
        self.enable_performance_insights = enable_performance_insights
        self.performance_insights_retention_period = performance_insights_retention_period

        # Create KMS keys for encryption
        self.kms_key = self._create_kms_key()

        # Create subnet groups (requires subnet IDs to be passed in)
        self.db_subnet_groups = {}

        # Create parameter groups
        self.parameter_groups = self._create_parameter_groups()

        # Create master credentials in Secrets Manager
        self.master_secret = self._create_master_secret()

        # Create global cluster
        self.global_cluster = self._create_global_cluster()

        # Initialize regional clusters dictionary
        self.regional_clusters = {}
        self.cluster_instances = {}

        # Export important attributes
        self.register_outputs({
            "global_cluster_id": self.global_cluster.id,
            "global_cluster_arn": self.global_cluster.arn,
            "master_secret_arn": self.master_secret.arn,
            "kms_key_id": self.kms_key.key_id,
            "engine": self.engine,
            "engine_version": self.engine_version
        })

    def create_regional_cluster(
        self,
        region: str,
        vpc_id: str,
        subnet_ids: List[str],
        security_group_ids: List[str],
        is_primary: bool = False,
        instance_count: int = 2
    ) -> Dict[str, pulumi.Output]:
        """
        Create a regional Aurora cluster

        Args:
            region: AWS region
            vpc_id: VPC ID for the region
            subnet_ids: Subnet IDs for the DB subnet group
            security_group_ids: Security group IDs
            is_primary: Whether this is the primary cluster
            instance_count: Number of DB instances

        Returns:
            Dictionary with cluster information
        """
        # Create DB subnet group for this region
        subnet_group = aws.rds.SubnetGroup(
            f"{self.name}-subnet-group-{region}",
            name=f"{self.name}-subnet-group-{region}",
            subnet_ids=subnet_ids,
            tags={
                "Name": f"{self.name}-subnet-group-{region}",
                "Environment": self.environment,
                "Region": region,
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )

        self.db_subnet_groups[region] = subnet_group

        # Create regional cluster
        cluster_identifier = f"{self.name}-{region}"

        if is_primary:
            # Primary cluster
            cluster = aws.rds.Cluster(
                cluster_identifier,
                cluster_identifier=cluster_identifier,
                global_cluster_identifier=self.global_cluster.id,
                engine=self.engine,
                engine_version=self.engine_version,
                database_name=self.database_name,
                master_username=self.master_username,
                manage_master_user_password=True,
                master_user_secret_kms_key_id=self.kms_key.key_id,

                # High availability settings
                backup_retention_period=self.backup_retention_period,
                preferred_backup_window=self.preferred_backup_window,
                preferred_maintenance_window=self.preferred_maintenance_window,
                copy_tags_to_snapshot=True,

                # Security settings
                storage_encrypted=True,
                kms_key_id=self.kms_key.arn,
                vpc_security_group_ids=security_group_ids,
                db_subnet_group_name=subnet_group.name,

                # Cluster parameter group
                db_cluster_parameter_group_name=self.parameter_groups["cluster"].name,

                # Deletion protection
                deletion_protection=True if self.environment == "prod" else False,
                skip_final_snapshot=False if self.environment == "prod" else True,
                final_snapshot_identifier=f"{cluster_identifier}-final-snapshot" if self.environment == "prod" else None,

                # Enable logging
                enabled_cloudwatch_logs_exports=[
                    "audit", "error", "general", "slowquery"
                ] if self.engine.startswith("aurora-mysql") else [
                    "postgresql"
                ],

                tags={
                    "Name": cluster_identifier,
                    "Environment": self.environment,
                    "Region": region,
                    "Type": "Primary",
                    "ManagedBy": "Pulumi"
                },

                opts=ResourceOptions(
                    parent=self,
                    depends_on=[subnet_group, self.global_cluster]
                )
            )
        else:
            # Secondary cluster
            cluster = aws.rds.Cluster(
                cluster_identifier,
                cluster_identifier=cluster_identifier,
                global_cluster_identifier=self.global_cluster.id,
                engine=self.engine,
                engine_version=self.engine_version,

                # Security settings
                storage_encrypted=True,
                kms_key_id=self.kms_key.arn,
                vpc_security_group_ids=security_group_ids,
                db_subnet_group_name=subnet_group.name,

                # Cluster parameter group
                db_cluster_parameter_group_name=self.parameter_groups["cluster"].name,

                # Deletion protection
                deletion_protection=True if self.environment == "prod" else False,
                skip_final_snapshot=False if self.environment == "prod" else True,
                final_snapshot_identifier=f"{cluster_identifier}-final-snapshot" if self.environment == "prod" else None,

                tags={
                    "Name": cluster_identifier,
                    "Environment": self.environment,
                    "Region": region,
                    "Type": "Secondary",
                    "ManagedBy": "Pulumi"
                },

                opts=ResourceOptions(
                    parent=self,
                    depends_on=[subnet_group, self.global_cluster]
                )
            )

        self.regional_clusters[region] = cluster

        # Create cluster instances
        instances = []
        for i in range(instance_count):
            instance_identifier = f"{cluster_identifier}-{i}"

            instance = aws.rds.ClusterInstance(
                instance_identifier,
                identifier=instance_identifier,
                cluster_identifier=cluster.id,
                instance_class=self.instance_class,
                engine=self.engine,
                engine_version=self.engine_version,

                # Performance monitoring
                performance_insights_enabled=self.enable_performance_insights,
                performance_insights_kms_key_id=self.kms_key.arn if self.enable_performance_insights else None,
                performance_insights_retention_period=self.performance_insights_retention_period if self.enable_performance_insights else None,
                monitoring_interval=60,
                monitoring_role_arn=self._get_enhanced_monitoring_role().arn,

                # Parameter group
                db_parameter_group_name=self.parameter_groups["instance"].name,

                # Auto minor version upgrade
                auto_minor_version_upgrade=True,

                tags={
                    "Name": instance_identifier,
                    "Environment": self.environment,
                    "Region": region,
                    "InstanceNumber": str(i),
                    "ManagedBy": "Pulumi"
                },

                opts=ResourceOptions(parent=self, depends_on=[cluster])
            )

            instances.append(instance)

        self.cluster_instances[region] = instances

        return {
            "cluster_id": cluster.id,
            "cluster_arn": cluster.arn,
            "cluster_endpoint": cluster.endpoint,
            "cluster_reader_endpoint": cluster.reader_endpoint,
            "cluster_port": cluster.port,
            "instance_endpoints": [instance.endpoint for instance in instances],
            "instance_ids": [instance.id for instance in instances]
        }

    def _create_kms_key(self) -> aws.kms.Key:
        """Create KMS key for Aurora encryption"""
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
                    "Sid": "Allow RDS Service",
                    "Effect": "Allow",
                    "Principal": {"Service": "rds.amazonaws.com"},
                    "Action": [
                        "kms:Decrypt",
                        "kms:GenerateDataKey*",
                        "kms:DescribeKey"
                    ],
                    "Resource": "*"
                }
            ]
        }

        key = aws.kms.Key(
            f"{self.name}-aurora-key",
            description=f"Aurora encryption key for {self.environment}",
            policy=pulumi.Output.json_dumps(key_policy),
            tags={
                "Name": f"{self.name}-aurora-key",
                "Environment": self.environment,
                "Service": "Aurora",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )

        aws.kms.Alias(
            f"{self.name}-aurora-key-alias",
            name=f"alias/aurora-{self.environment}",
            target_key_id=key.key_id,
            opts=ResourceOptions(parent=self)
        )

        return key

    def _create_parameter_groups(self) -> Dict[str, aws.rds.ParameterGroup]:
        """Create DB cluster and instance parameter groups"""
        parameter_groups = {}

        # Cluster parameter group
        if self.engine.startswith("aurora-mysql"):
            cluster_family = "aurora-mysql8.0"
            cluster_parameters = [
                aws.rds.ParameterGroupParameterArgs(
                    name="innodb_buffer_pool_size",
                    value="{DBInstanceClassMemory*3/4}",
                    apply_method="pending-reboot"
                ),
                aws.rds.ParameterGroupParameterArgs(
                    name="innodb_log_buffer_size",
                    value="67108864",
                    apply_method="pending-reboot"
                ),
                aws.rds.ParameterGroupParameterArgs(
                    name="max_connections",
                    value="1000",
                    apply_method="immediate"
                )
            ]
            instance_family = "aurora-mysql8.0"
            instance_parameters = []
        else:  # PostgreSQL
            cluster_family = "aurora-postgresql15"
            cluster_parameters = [
                aws.rds.ParameterGroupParameterArgs(
                    name="shared_preload_libraries",
                    value="pg_stat_statements",
                    apply_method="pending-reboot"
                ),
                aws.rds.ParameterGroupParameterArgs(
                    name="log_statement",
                    value="all",
                    apply_method="immediate"
                )
            ]
            instance_family = "aurora-postgresql15"
            instance_parameters = []

        cluster_pg = aws.rds.ClusterParameterGroup(
            f"{self.name}-cluster-pg",
            name=f"{self.name}-cluster-pg",
            family=cluster_family,
            description=f"Cluster parameter group for {self.environment}",
            parameters=cluster_parameters,
            tags={
                "Name": f"{self.name}-cluster-pg",
                "Environment": self.environment,
                "Type": "Cluster",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )

        instance_pg = aws.rds.ParameterGroup(
            f"{self.name}-instance-pg",
            name=f"{self.name}-instance-pg",
            family=instance_family,
            description=f"Instance parameter group for {self.environment}",
            parameters=instance_parameters,
            tags={
                "Name": f"{self.name}-instance-pg",
                "Environment": self.environment,
                "Type": "Instance",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )

        parameter_groups["cluster"] = cluster_pg
        parameter_groups["instance"] = instance_pg

        return parameter_groups

    def _create_master_secret(self) -> aws.secretsmanager.Secret:
        """Create master credentials secret"""
        secret = aws.secretsmanager.Secret(
            f"{self.name}-master-secret",
            name=f"{self.name}/master-credentials",
            description=f"Master credentials for Aurora cluster {self.environment}",
            kms_key_id=self.kms_key.arn,
            tags={
                "Name": f"{self.name}-master-secret",
                "Environment": self.environment,
                "Service": "Aurora",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )

        return secret

    def _create_global_cluster(self) -> aws.rds.GlobalCluster:
        """Create Aurora Global Database cluster"""
        global_cluster = aws.rds.GlobalCluster(
            f"{self.name}-global",
            global_cluster_identifier=f"{self.name}-global-{self.environment}",
            engine=self.engine,
            engine_version=self.engine_version,
            database_name=self.database_name,
            storage_encrypted=True,
            deletion_protection=True if self.environment == "prod" else False,
            opts=ResourceOptions(parent=self)
        )

        return global_cluster

    def _get_enhanced_monitoring_role(self) -> aws.iam.Role:
        """Get or create enhanced monitoring role for RDS"""
        # Check if the role already exists
        try:
            existing_role = aws.iam.get_role(name="rds-monitoring-role")
            return existing_role
        except:
            # Create the role if it doesn't exist
            assume_role_policy = {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {"Service": "monitoring.rds.amazonaws.com"},
                        "Action": "sts:AssumeRole"
                    }
                ]
            }

            role = aws.iam.Role(
                f"{self.name}-monitoring-role",
                name=f"{self.name}-rds-monitoring-role",
                assume_role_policy=pulumi.Output.json_dumps(assume_role_policy),
                tags={
                    "Name": f"{self.name}-rds-monitoring-role",
                    "Environment": self.environment,
                    "Service": "RDS-Monitoring",
                    "ManagedBy": "Pulumi"
                },
                opts=ResourceOptions(parent=self)
            )

            aws.iam.RolePolicyAttachment(
                f"{self.name}-monitoring-policy",
                role=role.name,
                policy_arn="arn:aws:iam::aws:policy/service-role/AmazonRDSEnhancedMonitoringRole",
                opts=ResourceOptions(parent=self)
            )

            return role

    def create_read_replica(
        self,
        replica_region: str,
        source_cluster_region: str,
        vpc_id: str,
        subnet_ids: List[str],
        security_group_ids: List[str],
        instance_count: int = 1
    ) -> Dict[str, pulumi.Output]:
        """
        Create cross-region read replica

        Args:
            replica_region: Region for the read replica
            source_cluster_region: Source cluster region
            vpc_id: VPC ID for the replica region
            subnet_ids: Subnet IDs for the replica
            security_group_ids: Security group IDs
            instance_count: Number of replica instances

        Returns:
            Dictionary with replica information
        """
        if source_cluster_region not in self.regional_clusters:
            raise ValueError(f"Source cluster in region {source_cluster_region} not found")

        source_cluster = self.regional_clusters[source_cluster_region]

        # Create DB subnet group for replica region
        replica_subnet_group = aws.rds.SubnetGroup(
            f"{self.name}-replica-subnet-group-{replica_region}",
            name=f"{self.name}-replica-subnet-group-{replica_region}",
            subnet_ids=subnet_ids,
            tags={
                "Name": f"{self.name}-replica-subnet-group-{replica_region}",
                "Environment": self.environment,
                "Region": replica_region,
                "Type": "Replica",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )

        # Create read replica cluster
        replica_identifier = f"{self.name}-replica-{replica_region}"

        replica_cluster = aws.rds.Cluster(
            replica_identifier,
            cluster_identifier=replica_identifier,
            source_region=source_cluster_region,
            replication_source_identifier=source_cluster.arn,

            # Security settings
            storage_encrypted=True,
            kms_key_id=self.kms_key.arn,
            vpc_security_group_ids=security_group_ids,
            db_subnet_group_name=replica_subnet_group.name,

            # Skip final snapshot for replicas
            skip_final_snapshot=True,

            tags={
                "Name": replica_identifier,
                "Environment": self.environment,
                "Region": replica_region,
                "Type": "ReadReplica",
                "SourceRegion": source_cluster_region,
                "ManagedBy": "Pulumi"
            },

            opts=ResourceOptions(
                parent=self,
                depends_on=[replica_subnet_group, source_cluster]
            )
        )

        # Create replica instances
        replica_instances = []
        for i in range(instance_count):
            instance_identifier = f"{replica_identifier}-{i}"

            replica_instance = aws.rds.ClusterInstance(
                instance_identifier,
                identifier=instance_identifier,
                cluster_identifier=replica_cluster.id,
                instance_class=self.instance_class,
                engine=self.engine,

                # Performance monitoring
                performance_insights_enabled=self.enable_performance_insights,
                performance_insights_kms_key_id=self.kms_key.arn if self.enable_performance_insights else None,
                performance_insights_retention_period=self.performance_insights_retention_period if self.enable_performance_insights else None,
                monitoring_interval=60,
                monitoring_role_arn=self._get_enhanced_monitoring_role().arn,

                tags={
                    "Name": instance_identifier,
                    "Environment": self.environment,
                    "Region": replica_region,
                    "Type": "ReadReplica",
                    "InstanceNumber": str(i),
                    "ManagedBy": "Pulumi"
                },

                opts=ResourceOptions(parent=self, depends_on=[replica_cluster])
            )

            replica_instances.append(replica_instance)

        return {
            "cluster_id": replica_cluster.id,
            "cluster_arn": replica_cluster.arn,
            "cluster_endpoint": replica_cluster.endpoint,
            "cluster_reader_endpoint": replica_cluster.reader_endpoint,
            "instance_endpoints": [instance.endpoint for instance in replica_instances],
            "instance_ids": [instance.id for instance in replica_instances]
        }