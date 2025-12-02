"""
Global Front Door Component

Implements Route53 DNS, AWS Global Accelerator, and CloudFront for global traffic distribution
and failover with < 60 second RTO requirement for six-nines availability.
"""

import pulumi
import pulumi_aws as aws
from typing import Dict, List, Optional
from pulumi import ComponentResource, ResourceOptions


class GlobalFrontDoor(ComponentResource):
    """
    Global Front Door component providing:
    - Route53 hosted zone and health checks
    - AWS Global Accelerator for traffic distribution
    - CloudFront with multi-origin failover
    - SSL/TLS termination with ACM certificates
    """

    def __init__(
        self,
        name: str,
        domain_name: str,
        regional_endpoints: Dict[str, str],
        environment: str,
        opts: Optional[ResourceOptions] = None
    ):
        """
        Initialize Global Front Door

        Args:
            name: Resource name prefix
            domain_name: Primary domain name (e.g., example.com)
            regional_endpoints: Dict of region -> endpoint URL mappings
            environment: Environment name (dev, staging, prod, etc.)
            opts: Pulumi resource options
        """
        super().__init__("custom:global:FrontDoor", name, None, opts)

        self.domain_name = domain_name
        self.regional_endpoints = regional_endpoints
        self.environment = environment

        # Create Route53 hosted zone
        self.hosted_zone = self._create_hosted_zone()

        # Create SSL certificates
        self.certificates = self._create_ssl_certificates()

        # Create Global Accelerator
        self.global_accelerator = self._create_global_accelerator()

        # Create CloudFront distribution
        self.cloudfront_distribution = self._create_cloudfront_distribution()

        # Create Route53 health checks and records
        self.health_checks = self._create_health_checks()
        self.dns_records = self._create_dns_records()

        # Export important attributes
        self.register_outputs({
            "hosted_zone_id": self.hosted_zone.zone_id,
            "hosted_zone_name_servers": self.hosted_zone.name_servers,
            "global_accelerator_dns_name": self.global_accelerator.dns_name,
            "global_accelerator_hosted_zone_id": self.global_accelerator.hosted_zone_id,
            "cloudfront_distribution_id": self.cloudfront_distribution.id,
            "cloudfront_domain_name": self.cloudfront_distribution.domain_name,
            "primary_domain_name": f"api.{self.domain_name}",
            "static_domain_name": f"static.{self.domain_name}"
        })

    def _create_hosted_zone(self) -> aws.route53.Zone:
        """Create Route53 hosted zone for the domain"""
        return aws.route53.Zone(
            f"{self.domain_name.replace('.', '-')}-zone",
            name=self.domain_name,
            comment=f"Hosted zone for {self.environment} environment - Multi-region HA setup",
            tags={
                "Environment": self.environment,
                "Purpose": "Global DNS",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )

    def _create_ssl_certificates(self) -> Dict[str, aws.acm.Certificate]:
        """Create ACM certificates for CloudFront (us-east-1) and regional use"""
        certificates = {}

        # CloudFront certificate (must be in us-east-1)
        cloudfront_cert = aws.acm.Certificate(
            f"{self.domain_name.replace('.', '-')}-cloudfront-cert",
            domain_name=f"*.{self.domain_name}",
            subject_alternative_names=[self.domain_name],
            validation_method="DNS",
            tags={
                "Environment": self.environment,
                "Purpose": "CloudFront SSL",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(
                parent=self,
                provider=aws.Provider(
                    "us-east-1-provider",
                    region="us-east-1"
                )
            )
        )

        # Certificate validation
        cloudfront_cert_validation = aws.acm.CertificateValidation(
            f"{self.domain_name.replace('.', '-')}-cloudfront-validation",
            certificate_arn=cloudfront_cert.arn,
            validation_record_fqdns=[
                aws.route53.Record(
                    f"{self.domain_name.replace('.', '-')}-cloudfront-validation-record",
                    zone_id=self.hosted_zone.zone_id,
                    name=cloudfront_cert.domain_validation_options[0].resource_record_name,
                    type=cloudfront_cert.domain_validation_options[0].resource_record_type,
                    records=[cloudfront_cert.domain_validation_options[0].resource_record_value],
                    ttl=60,
                    opts=ResourceOptions(parent=self)
                ).fqdn
            ],
            opts=ResourceOptions(
                parent=self,
                provider=aws.Provider(
                    "us-east-1-provider",
                    region="us-east-1"
                )
            )
        )

        certificates["cloudfront"] = cloudfront_cert_validation.certificate_arn
        return certificates

    def _create_global_accelerator(self) -> aws.globalaccelerator.Accelerator:
        """Create AWS Global Accelerator for traffic distribution"""
        accelerator = aws.globalaccelerator.Accelerator(
            f"ga-{self.environment}",
            name=f"ha-platform-{self.environment}",
            ip_address_type="IPV4",
            enabled=True,
            attributes=aws.globalaccelerator.AcceleratorAttributesArgs(
                flow_logs_enabled=True,
                flow_logs_s3_bucket=f"ha-platform-{self.environment}-ga-logs",
                flow_logs_s3_prefix="global-accelerator/"
            ),
            tags={
                "Environment": self.environment,
                "Purpose": "Global Traffic Distribution",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )

        # Create listener
        listener = aws.globalaccelerator.Listener(
            f"ga-listener-{self.environment}",
            accelerator_arn=accelerator.id,
            client_affinity="SOURCE_IP",
            protocol="TCP",
            port_ranges=[
                aws.globalaccelerator.ListenerPortRangeArgs(
                    from_port=80,
                    to_port=80
                ),
                aws.globalaccelerator.ListenerPortRangeArgs(
                    from_port=443,
                    to_port=443
                )
            ],
            opts=ResourceOptions(parent=self)
        )

        # Create endpoint groups for each region
        for i, (region, endpoint) in enumerate(self.regional_endpoints.items()):
            aws.globalaccelerator.EndpointGroup(
                f"ga-endpoint-group-{region}",
                listener_arn=listener.id,
                endpoint_group_region=region,
                traffic_dial_percentage=100,  # Equal traffic distribution
                health_check_grace_period_seconds=30,
                health_check_interval_seconds=30,
                health_check_path="/health",
                health_check_port=443,
                health_check_protocol="HTTPS",
                threshold_count=3,
                endpoint_configurations=[
                    aws.globalaccelerator.EndpointGroupEndpointConfigurationArgs(
                        endpoint_id=endpoint,
                        weight=100
                    )
                ],
                opts=ResourceOptions(parent=self)
            )

        return accelerator

    def _create_cloudfront_distribution(self) -> aws.cloudfront.Distribution:
        """Create CloudFront distribution with multi-origin failover"""

        # S3 bucket for static content
        s3_bucket = aws.s3.Bucket(
            f"static-content-{self.environment}",
            bucket=f"ha-platform-static-{self.environment}-{pulumi.get_stack()}",
            tags={
                "Environment": self.environment,
                "Purpose": "Static Content",
                "ManagedBy": "Pulumi"
            },
            opts=ResourceOptions(parent=self)
        )

        # Origin Access Identity
        oai = aws.cloudfront.OriginAccessIdentity(
            f"oai-{self.environment}",
            comment=f"OAI for {self.environment} static content",
            opts=ResourceOptions(parent=self)
        )

        # S3 bucket policy
        aws.s3.BucketPolicy(
            f"static-content-policy-{self.environment}",
            bucket=s3_bucket.id,
            policy=pulumi.Output.all(s3_bucket.arn, oai.iam_arn).apply(
                lambda args: f"""{{
                    "Version": "2012-10-17",
                    "Statement": [
                        {{
                            "Effect": "Allow",
                            "Principal": {{
                                "AWS": "{args[1]}"
                            }},
                            "Action": "s3:GetObject",
                            "Resource": "{args[0]}/*"
                        }}
                    ]
                }}"""
            ),
            opts=ResourceOptions(parent=self)
        )

        # CloudFront distribution
        distribution = aws.cloudfront.Distribution(
            f"cloudfront-{self.environment}",
            aliases=[f"static.{self.domain_name}"],
            enabled=True,
            is_ipv6_enabled=True,
            default_root_object="index.html",

            origins=[
                # Primary origin - S3
                aws.cloudfront.DistributionOriginArgs(
                    domain_name=s3_bucket.bucket_regional_domain_name,
                    origin_id="S3-Primary",
                    s3_origin_config=aws.cloudfront.DistributionOriginS3OriginConfigArgs(
                        origin_access_identity=oai.cloudfront_access_identity_path
                    )
                ),
                # Secondary origins - Regional API endpoints
                *[
                    aws.cloudfront.DistributionOriginArgs(
                        domain_name=endpoint.replace("https://", "").replace("http://", ""),
                        origin_id=f"API-{region}",
                        custom_origin_config=aws.cloudfront.DistributionOriginCustomOriginConfigArgs(
                            http_port=80,
                            https_port=443,
                            origin_protocol_policy="https-only",
                            origin_ssl_protocols=["TLSv1.2"]
                        )
                    ) for region, endpoint in self.regional_endpoints.items()
                ]
            ],

            default_cache_behavior=aws.cloudfront.DistributionDefaultCacheBehaviorArgs(
                allowed_methods=["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"],
                cached_methods=["GET", "HEAD"],
                target_origin_id="S3-Primary",
                compress=True,
                viewer_protocol_policy="redirect-to-https",
                forwarded_values=aws.cloudfront.DistributionDefaultCacheBehaviorForwardedValuesArgs(
                    query_string=False,
                    cookies=aws.cloudfront.DistributionDefaultCacheBehaviorForwardedValuesCookiesArgs(
                        forward="none"
                    )
                ),
                min_ttl=0,
                default_ttl=3600,
                max_ttl=86400
            ),

            # Cache behaviors for API endpoints
            ordered_cache_behaviors=[
                aws.cloudfront.DistributionOrderedCacheBehaviorArgs(
                    path_pattern="/api/*",
                    allowed_methods=["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"],
                    cached_methods=["GET", "HEAD", "OPTIONS"],
                    target_origin_id=f"API-{list(self.regional_endpoints.keys())[0]}",  # Primary region
                    compress=True,
                    viewer_protocol_policy="redirect-to-https",
                    forwarded_values=aws.cloudfront.DistributionOrderedCacheBehaviorForwardedValuesArgs(
                        query_string=True,
                        headers=["*"],
                        cookies=aws.cloudfront.DistributionOrderedCacheBehaviorForwardedValuesCookiesArgs(
                            forward="all"
                        )
                    ),
                    min_ttl=0,
                    default_ttl=0,  # No caching for API calls
                    max_ttl=0
                )
            ],

            # Geographic restrictions
            restrictions=aws.cloudfront.DistributionRestrictionsArgs(
                geo_restriction=aws.cloudfront.DistributionRestrictionsGeoRestrictionArgs(
                    restriction_type="none"
                )
            ),

            # SSL configuration
            viewer_certificate=aws.cloudfront.DistributionViewerCertificateArgs(
                acm_certificate_arn=self.certificates["cloudfront"],
                ssl_support_method="sni-only",
                minimum_protocol_version="TLSv1.2_2021"
            ),

            # Logging
            logging_config=aws.cloudfront.DistributionLoggingConfigArgs(
                bucket=s3_bucket.bucket_regional_domain_name,
                prefix="cloudfront-logs/",
                include_cookies=False
            ),

            tags={
                "Environment": self.environment,
                "Purpose": "Global CDN",
                "ManagedBy": "Pulumi"
            },

            opts=ResourceOptions(parent=self)
        )

        return distribution

    def _create_health_checks(self) -> Dict[str, aws.route53.HealthCheck]:
        """Create Route53 health checks for each regional endpoint"""
        health_checks = {}

        for region, endpoint in self.regional_endpoints.items():
            health_check = aws.route53.HealthCheck(
                f"health-check-{region}",
                type="HTTPS",
                fqdn=endpoint.replace("https://", "").replace("http://", ""),
                port=443,
                resource_path="/health",
                failure_threshold=3,
                request_interval="30",
                cloudwatch_alarm_region=region,
                cloudwatch_logs_region=region,
                tags={
                    "Name": f"API Health Check - {region}",
                    "Environment": self.environment,
                    "Region": region,
                    "ManagedBy": "Pulumi"
                },
                opts=ResourceOptions(parent=self)
            )

            health_checks[region] = health_check

        return health_checks

    def _create_dns_records(self) -> Dict[str, aws.route53.Record]:
        """Create Route53 DNS records with failover routing"""
        records = {}

        # API subdomain with latency-based routing to Global Accelerator
        api_record = aws.route53.Record(
            "api-record",
            zone_id=self.hosted_zone.zone_id,
            name=f"api.{self.domain_name}",
            type="A",
            aliases=[aws.route53.RecordAliasArgs(
                name=self.global_accelerator.dns_name,
                zone_id=self.global_accelerator.hosted_zone_id,
                evaluate_target_health=True
            )],
            opts=ResourceOptions(parent=self)
        )

        # Static content subdomain to CloudFront
        static_record = aws.route53.Record(
            "static-record",
            zone_id=self.hosted_zone.zone_id,
            name=f"static.{self.domain_name}",
            type="A",
            aliases=[aws.route53.RecordAliasArgs(
                name=self.cloudfront_distribution.domain_name,
                zone_id=self.cloudfront_distribution.hosted_zone_id,
                evaluate_target_health=True
            )],
            opts=ResourceOptions(parent=self)
        )

        # Regional failover records for direct access
        primary_region = list(self.regional_endpoints.keys())[0]
        secondary_region = list(self.regional_endpoints.keys())[1] if len(self.regional_endpoints) > 1 else None

        if secondary_region:
            # Primary region record
            primary_record = aws.route53.Record(
                f"api-primary-{primary_region}",
                zone_id=self.hosted_zone.zone_id,
                name=f"api-primary.{self.domain_name}",
                type="CNAME",
                records=[self.regional_endpoints[primary_region].replace("https://", "").replace("http://", "")],
                ttl=60,
                set_identifier=f"primary-{primary_region}",
                failover_routing_policy=aws.route53.RecordFailoverRoutingPolicyArgs(
                    type="PRIMARY"
                ),
                health_check_id=self.health_checks[primary_region].id,
                opts=ResourceOptions(parent=self)
            )

            # Secondary region record
            secondary_record = aws.route53.Record(
                f"api-secondary-{secondary_region}",
                zone_id=self.hosted_zone.zone_id,
                name=f"api-primary.{self.domain_name}",
                type="CNAME",
                records=[self.regional_endpoints[secondary_region].replace("https://", "").replace("http://", "")],
                ttl=60,
                set_identifier=f"secondary-{secondary_region}",
                failover_routing_policy=aws.route53.RecordFailoverRoutingPolicyArgs(
                    type="SECONDARY"
                ),
                health_check_id=self.health_checks[secondary_region].id,
                opts=ResourceOptions(parent=self)
            )

            records["primary"] = primary_record
            records["secondary"] = secondary_record

        records["api"] = api_record
        records["static"] = static_record

        return records