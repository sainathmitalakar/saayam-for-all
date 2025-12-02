#!/usr/bin/env python3
"""
Multi-Region High Availability Infrastructure

Main Pulumi program that orchestrates the deployment of production-grade
infrastructure across multiple AWS regions for 99.9999% availability.

Usage:
    pulumi stack init <stack-name>
    pulumi config set aws:region <region>
    pulumi config set app:environment <environment>
    pulumi up
"""

import pulumi
import pulumi_aws as aws
from infrastructure.stacks.global_stack import GlobalStack
from infrastructure.stacks.regional_stack import RegionalStack


def main():
    """Main function to deploy infrastructure based on stack configuration"""

    # Get configuration
    config = pulumi.Config()
    aws_config = pulumi.Config("aws")
    app_config = pulumi.Config("app")

    current_region = aws_config.require("region")
    environment = app_config.require("environment")
    app_name = app_config.get("name", "ha-platform")

    # Get stack name to determine deployment type
    stack = pulumi.get_stack()

    # Primary and secondary regions for multi-region setup
    primary_region = "us-east-1"
    secondary_region = "eu-west-1"

    # Domain configuration (replace with your actual domain)
    domain_name = f"{environment}.example.com"  # Replace with actual domain

    # Determine what to deploy based on stack name
    if stack.startswith("global"):
        # Deploy global resources
        deploy_global_stack(domain_name, environment)

    elif stack.startswith(primary_region) or stack.startswith("us-east-1"):
        # Deploy primary region resources
        deploy_regional_stack(primary_region, environment, is_primary=True)

    elif stack.startswith(secondary_region) or stack.startswith("eu-west-1"):
        # Deploy secondary region resources
        deploy_regional_stack(secondary_region, environment, is_primary=False)

    else:
        # Default: deploy to current region
        is_primary = current_region == primary_region
        deploy_regional_stack(current_region, environment, is_primary)


def deploy_global_stack(domain_name: str, environment: str):
    """Deploy global infrastructure resources"""

    # Regional endpoint mappings (these would be populated after regional deployments)
    # For now, using placeholder values
    regional_endpoints = {
        "us-east-1": f"https://api-us-east-1.{domain_name}",
        "eu-west-1": f"https://api-eu-west-1.{domain_name}"
    }

    # Create global stack
    global_stack = GlobalStack(
        domain_name=domain_name,
        regional_endpoints=regional_endpoints,
        environment=environment
    )

    # Export global outputs
    pulumi.export("domain_name", domain_name)
    pulumi.export("environment", environment)
    pulumi.export("deployment_type", "global")


def deploy_regional_stack(region: str, environment: str, is_primary: bool):
    """Deploy regional infrastructure resources"""

    # Get VPC configuration
    vpc_config = pulumi.Config("vpc")
    vpc_cidr = vpc_config.get("cidr", "10.0.0.0/16")

    # Adjust CIDR for different regions to avoid conflicts
    if region == "eu-west-1" and vpc_cidr == "10.0.0.0/16":
        vpc_cidr = "10.1.0.0/16"

    # Get availability zones for the region
    availability_zones = aws.get_availability_zones(
        state="available",
        opts=pulumi.InvokeOptions(provider=aws.Provider(
            f"provider-{region}",
            region=region
        ))
    ).names[:3]  # Use first 3 AZs

    # Create regional stack
    regional_stack = RegionalStack(
        region=region,
        environment=environment,
        availability_zones=availability_zones,
        vpc_cidr=vpc_cidr,
        is_primary_region=is_primary
    )

    # Export regional outputs
    pulumi.export("deployment_type", "regional")
    pulumi.export("is_primary_region", is_primary)


if __name__ == "__main__":
    main()