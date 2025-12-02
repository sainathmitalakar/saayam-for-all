"""
Global Stack

Deploys global resources that span multiple regions:
- Route53 hosted zones and health checks
- AWS Global Accelerator
- CloudFront distributions
- ACM certificates
- S3 buckets for global content
"""

import pulumi
import pulumi_aws as aws
from typing import Dict, List
from ..components.global_frontdoor import GlobalFrontDoor


class GlobalStack:
    """
    Global infrastructure stack for resources that span multiple regions
    """

    def __init__(
        self,
        domain_name: str,
        regional_endpoints: Dict[str, str],
        environment: str
    ):
        """
        Initialize Global Stack

        Args:
            domain_name: Primary domain name
            regional_endpoints: Dict of region -> API endpoint mappings
            environment: Environment name
        """
        self.domain_name = domain_name
        self.regional_endpoints = regional_endpoints
        self.environment = environment

        # Create global front door
        self.global_frontdoor = GlobalFrontDoor(
            name=f"global-{environment}",
            domain_name=domain_name,
            regional_endpoints=regional_endpoints,
            environment=environment
        )

        # Create global S3 buckets
        self.global_buckets = self._create_global_buckets()

        # Create global IAM roles
        self.global_iam_roles = self._create_global_iam_roles()

        # Export outputs
        pulumi.export("hosted_zone_id", self.global_frontdoor.hosted_zone.zone_id)
        pulumi.export("hosted_zone_name_servers", self.global_frontdoor.hosted_zone.name_servers)
        pulumi.export("global_accelerator_dns", self.global_frontdoor.global_accelerator.dns_name)
        pulumi.export("cloudfront_distribution_id", self.global_frontdoor.cloudfront_distribution.id)
        pulumi.export("primary_domain", f"api.{domain_name}")
        pulumi.export("static_domain", f"static.{domain_name}")
        pulumi.export("global_bucket_names", {k: v.bucket for k, v in self.global_buckets.items()})

    def _create_global_buckets(self) -> Dict[str, aws.s3.Bucket]:
        """Create global S3 buckets for artifacts and logs"""
        buckets = {}

        # Artifacts bucket for CI/CD
        artifacts_bucket = aws.s3.Bucket(
            f"artifacts-{self.environment}",
            bucket=f"ha-platform-artifacts-{self.environment}-{pulumi.get_stack()}",
            versioning=aws.s3.BucketVersioningArgs(
                enabled=True
            ),
            lifecycle_rules=[
                aws.s3.BucketLifecycleRuleArgs(
                    enabled=True,
                    id="delete_old_versions",
                    noncurrent_version_expiration=aws.s3.BucketLifecycleRuleNoncurrentVersionExpirationArgs(
                        days=30
                    )
                )
            ],
            tags={
                "Environment": self.environment,
                "Purpose": "CI/CD Artifacts",
                "ManagedBy": "Pulumi"
            }
        )

        # Block public access
        aws.s3.BucketPublicAccessBlock(
            f"artifacts-{self.environment}-pab",
            bucket=artifacts_bucket.id,
            block_public_acls=True,
            block_public_policy=True,
            ignore_public_acls=True,
            restrict_public_buckets=True
        )

        buckets["artifacts"] = artifacts_bucket

        # Logs bucket for centralized logging
        logs_bucket = aws.s3.Bucket(
            f"logs-{self.environment}",
            bucket=f"ha-platform-logs-{self.environment}-{pulumi.get_stack()}",
            lifecycle_rules=[
                aws.s3.BucketLifecycleRuleArgs(
                    enabled=True,
                    id="transition_to_ia",
                    transitions=[
                        aws.s3.BucketLifecycleRuleTransitionArgs(
                            days=30,
                            storage_class="STANDARD_IA"
                        ),
                        aws.s3.BucketLifecycleRuleTransitionArgs(
                            days=90,
                            storage_class="GLACIER"
                        ),
                        aws.s3.BucketLifecycleRuleTransitionArgs(
                            days=365,
                            storage_class="DEEP_ARCHIVE"
                        )
                    ]
                ),
                aws.s3.BucketLifecycleRuleArgs(
                    enabled=True,
                    id="delete_old_logs",
                    expiration=aws.s3.BucketLifecycleRuleExpirationArgs(
                        days=2555  # 7 years for compliance
                    )
                )
            ],
            tags={
                "Environment": self.environment,
                "Purpose": "Centralized Logging",
                "ManagedBy": "Pulumi"
            }
        )

        aws.s3.BucketPublicAccessBlock(
            f"logs-{self.environment}-pab",
            bucket=logs_bucket.id,
            block_public_acls=True,
            block_public_policy=True,
            ignore_public_acls=True,
            restrict_public_buckets=True
        )

        buckets["logs"] = logs_bucket

        # Backup bucket for disaster recovery
        backup_bucket = aws.s3.Bucket(
            f"backup-{self.environment}",
            bucket=f"ha-platform-backup-{self.environment}-{pulumi.get_stack()}",
            versioning=aws.s3.BucketVersioningArgs(
                enabled=True
            ),
            lifecycle_rules=[
                aws.s3.BucketLifecycleRuleArgs(
                    enabled=True,
                    id="transition_to_glacier",
                    transitions=[
                        aws.s3.BucketLifecycleRuleTransitionArgs(
                            days=1,  # Immediate transition to reduce costs
                            storage_class="GLACIER"
                        )
                    ]
                )
            ],
            tags={
                "Environment": self.environment,
                "Purpose": "Disaster Recovery Backup",
                "ManagedBy": "Pulumi"
            }
        )

        aws.s3.BucketPublicAccessBlock(
            f"backup-{self.environment}-pab",
            bucket=backup_bucket.id,
            block_public_acls=True,
            block_public_policy=True,
            ignore_public_acls=True,
            restrict_public_buckets=True
        )

        buckets["backup"] = backup_bucket

        return buckets

    def _create_global_iam_roles(self) -> Dict[str, aws.iam.Role]:
        """Create global IAM roles for cross-region access"""
        roles = {}

        # Cross-region replication role
        assume_role_policy = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"Service": "s3.amazonaws.com"},
                    "Action": "sts:AssumeRole"
                }
            ]
        }

        replication_role = aws.iam.Role(
            f"s3-replication-{self.environment}",
            assume_role_policy=pulumi.Output.json_dumps(assume_role_policy),
            tags={
                "Environment": self.environment,
                "Purpose": "S3 Cross-Region Replication",
                "ManagedBy": "Pulumi"
            }
        )

        # Replication policy
        replication_policy = aws.iam.Policy(
            f"s3-replication-policy-{self.environment}",
            policy=pulumi.Output.json_dumps({
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Action": [
                            "s3:GetObjectVersionForReplication",
                            "s3:GetObjectVersionAcl"
                        ],
                        "Resource": "*"
                    },
                    {
                        "Effect": "Allow",
                        "Action": [
                            "s3:ReplicateObject",
                            "s3:ReplicateDelete"
                        ],
                        "Resource": "*"
                    }
                ]
            })
        )

        aws.iam.RolePolicyAttachment(
            f"s3-replication-attachment-{self.environment}",
            role=replication_role.name,
            policy_arn=replication_policy.arn
        )

        roles["s3_replication"] = replication_role

        # GitHub Actions role for CI/CD
        github_assume_role_policy = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"Federated": f"arn:aws:iam::{aws.get_caller_identity().account_id}:oidc-provider/token.actions.githubusercontent.com"},
                    "Action": "sts:AssumeRoleWithWebIdentity",
                    "Condition": {
                        "StringEquals": {
                            "token.actions.githubusercontent.com:aud": "sts.amazonaws.com"
                        },
                        "StringLike": {
                            "token.actions.githubusercontent.com:sub": "repo:YOUR_ORG/YOUR_REPO:*"  # Replace with actual repo
                        }
                    }
                }
            ]
        }

        github_role = aws.iam.Role(
            f"github-actions-{self.environment}",
            assume_role_policy=pulumi.Output.json_dumps(github_assume_role_policy),
            tags={
                "Environment": self.environment,
                "Purpose": "GitHub Actions CI/CD",
                "ManagedBy": "Pulumi"
            }
        )

        # Attach policies for GitHub Actions
        github_policies = [
            "arn:aws:iam::aws:policy/AWSCodeCommitFullAccess",
            "arn:aws:iam::aws:policy/AmazonS3FullAccess",
            "arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryFullAccess"
        ]

        for i, policy in enumerate(github_policies):
            aws.iam.RolePolicyAttachment(
                f"github-actions-policy-{i}-{self.environment}",
                role=github_role.name,
                policy_arn=policy
            )

        roles["github_actions"] = github_role

        return roles