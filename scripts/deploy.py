#!/usr/bin/env python3
"""
Multi-Region Infrastructure Deployment Script

This script provides an automated way to deploy the multi-region infrastructure
with proper ordering and validation between deployments.

Usage:
    python scripts/deploy.py --environment prod --deploy-all
    python scripts/deploy.py --environment dev --region us-east-1
"""

import argparse
import json
import subprocess
import sys
import time
from typing import Dict, List, Optional
import boto3


class InfrastructureDeployer:
    """Handles automated deployment of multi-region infrastructure"""

    def __init__(self, environment: str, access_token: str):
        self.environment = environment
        self.access_token = access_token
        self.regions = {
            "primary": "us-east-1",
            "secondary": "eu-west-1"
        }

    def run_command(self, cmd: List[str], cwd: Optional[str] = None) -> dict:
        """Run shell command and return result"""
        try:
            print(f"Running: {' '.join(cmd)}")
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                cwd=cwd,
                check=True
            )
            return {
                "success": True,
                "stdout": result.stdout,
                "stderr": result.stderr
            }
        except subprocess.CalledProcessError as e:
            return {
                "success": False,
                "stdout": e.stdout,
                "stderr": e.stderr,
                "returncode": e.returncode
            }

    def setup_environment(self):
        """Setup deployment environment"""
        print("Setting up deployment environment...")

        # Login to Pulumi
        cmd = ["pulumi", "login"]
        env = {"PULUMI_ACCESS_TOKEN": self.access_token}
        result = subprocess.run(cmd, env=env)
        if result.returncode != 0:
            raise Exception("Failed to login to Pulumi")

        # Verify AWS credentials
        try:
            boto3.client('sts').get_caller_identity()
            print("✅ AWS credentials validated")
        except Exception as e:
            raise Exception(f"AWS credentials not configured: {e}")

        print("✅ Environment setup complete")

    def deploy_global_stack(self) -> Dict[str, str]:
        """Deploy global infrastructure resources"""
        print("\n" + "="*60)
        print("DEPLOYING GLOBAL INFRASTRUCTURE")
        print("="*60)

        stack_name = f"global-{self.environment}"

        # Create/select stack
        result = self.run_command(["pulumi", "stack", "select", stack_name, "--create"])
        if not result["success"]:
            raise Exception(f"Failed to create/select stack {stack_name}")

        # Set configuration
        configs = {
            "app:name": "ha-platform",
            "app:environment": self.environment,
            "aws:region": self.regions["primary"]
        }

        for key, value in configs.items():
            result = self.run_command(["pulumi", "config", "set", key, value])
            if not result["success"]:
                print(f"Warning: Failed to set config {key}")

        # Deploy
        result = self.run_command(["pulumi", "up", "--yes"])
        if not result["success"]:
            raise Exception(f"Failed to deploy global stack: {result['stderr']}")

        # Get outputs
        result = self.run_command(["pulumi", "stack", "output", "--json"])
        if result["success"]:
            return json.loads(result["stdout"])
        else:
            return {}

    def deploy_regional_stack(self, region: str, is_primary: bool = True) -> Dict[str, str]:
        """Deploy regional infrastructure"""
        print(f"\n" + "="*60)
        print(f"DEPLOYING {region.upper()} REGIONAL INFRASTRUCTURE")
        print("="*60)

        stack_name = f"{region}-{self.environment}"

        # Create/select stack
        result = self.run_command(["pulumi", "stack", "select", stack_name, "--create"])
        if not result["success"]:
            raise Exception(f"Failed to create/select stack {stack_name}")

        # Set configuration based on environment and region
        vpc_cidr = "10.0.0.0/16" if region == "us-east-1" else "10.1.0.0/16"

        configs = {
            "app:name": "ha-platform",
            "app:environment": self.environment,
            "aws:region": region,
            "vpc:cidr": vpc_cidr,
            "vpc:enable-dns-hostnames": "true",
            "vpc:enable-dns-support": "true"
        }

        # Environment-specific configs
        if self.environment == "prod":
            configs.update({
                "eks:version": "1.29",
                "eks:node-instance-types": '["m5.large", "m5.xlarge"]',
                "eks:min-size": "3",
                "eks:max-size": "20",
                "eks:desired-size": "6",
                "aurora:instance-class": "db.r6g.xlarge",
                "monitoring:retention-days": "90"
            })
        elif self.environment == "dev":
            configs.update({
                "eks:version": "1.29",
                "eks:node-instance-types": '["t3.medium"]',
                "eks:min-size": "1",
                "eks:max-size": "3",
                "eks:desired-size": "1",
                "aurora:instance-class": "db.t4g.medium",
                "monitoring:retention-days": "7"
            })

        # Set all configurations
        for key, value in configs.items():
            result = self.run_command(["pulumi", "config", "set", key, value])
            if not result["success"]:
                print(f"Warning: Failed to set config {key}")

        # Deploy
        print(f"Starting deployment for {region} (this may take 45-60 minutes)...")
        result = self.run_command(["pulumi", "up", "--yes"])
        if not result["success"]:
            raise Exception(f"Failed to deploy regional stack {region}: {result['stderr']}")

        # Get outputs
        result = self.run_command(["pulumi", "stack", "output", "--json"])
        if result["success"]:
            return json.loads(result["stdout"])
        else:
            return {}

    def validate_deployment(self, region: str, outputs: Dict[str, str]):
        """Validate regional deployment"""
        print(f"\nValidating {region} deployment...")

        # Check EKS cluster
        if "eks_cluster_name" in outputs:
            cluster_name = outputs["eks_cluster_name"]
            print(f"Checking EKS cluster: {cluster_name}")

            # Wait for cluster to be active
            cmd = ["aws", "eks", "wait", "cluster-active", "--name", cluster_name, "--region", region]
            result = self.run_command(cmd)
            if not result["success"]:
                print(f"❌ EKS cluster {cluster_name} failed to become active")
                return False

            # Update kubeconfig
            cmd = ["aws", "eks", "update-kubeconfig", "--name", cluster_name, "--region", region]
            result = self.run_command(cmd)
            if not result["success"]:
                print(f"❌ Failed to update kubeconfig for {cluster_name}")
                return False

            # Check nodes
            cmd = ["kubectl", "get", "nodes", "--no-headers"]
            result = self.run_command(cmd)
            if result["success"]:
                node_count = len(result["stdout"].strip().split('\n'))
                print(f"✅ EKS cluster has {node_count} nodes")
            else:
                print("❌ Failed to get EKS nodes")
                return False

        # Check Aurora cluster
        if "aurora_cluster_endpoint" in outputs:
            print("✅ Aurora cluster endpoint available")

        # Check VPC
        if "vpc_id" in outputs:
            vpc_id = outputs["vpc_id"]
            print(f"✅ VPC {vpc_id} deployed successfully")

        print(f"✅ {region} deployment validation complete")
        return True

    def install_kubernetes_tools(self, region: str, cluster_name: str):
        """Install essential Kubernetes tools"""
        print(f"\nInstalling Kubernetes tools in {region}...")

        # Update kubeconfig
        cmd = ["aws", "eks", "update-kubeconfig", "--name", cluster_name, "--region", region]
        self.run_command(cmd)

        # Install AWS Load Balancer Controller using Helm
        print("Installing AWS Load Balancer Controller...")

        # Add Helm repo
        self.run_command(["helm", "repo", "add", "eks", "https://aws.github.io/eks-charts"])
        self.run_command(["helm", "repo", "update"])

        # Install chart
        helm_cmd = [
            "helm", "install", "aws-load-balancer-controller", "eks/aws-load-balancer-controller",
            "-n", "kube-system",
            "--set", f"clusterName={cluster_name}",
            "--set", "serviceAccount.create=false",
            "--set", "serviceAccount.name=aws-load-balancer-controller"
        ]
        result = self.run_command(helm_cmd)
        if result["success"]:
            print("✅ AWS Load Balancer Controller installed")
        else:
            print("❌ Failed to install AWS Load Balancer Controller")

    def deploy_all(self):
        """Deploy complete multi-region infrastructure"""
        try:
            # Setup environment
            self.setup_environment()

            # Deploy global resources
            global_outputs = self.deploy_global_stack()
            print("✅ Global stack deployed successfully")

            # Deploy primary region
            primary_outputs = self.deploy_regional_stack(
                self.regions["primary"],
                is_primary=True
            )
            print(f"✅ Primary region ({self.regions['primary']}) deployed successfully")

            # Validate primary region
            if not self.validate_deployment(self.regions["primary"], primary_outputs):
                raise Exception("Primary region validation failed")

            # Install tools in primary region
            if "eks_cluster_name" in primary_outputs:
                self.install_kubernetes_tools(
                    self.regions["primary"],
                    primary_outputs["eks_cluster_name"]
                )

            # Deploy secondary region
            secondary_outputs = self.deploy_regional_stack(
                self.regions["secondary"],
                is_primary=False
            )
            print(f"✅ Secondary region ({self.regions['secondary']}) deployed successfully")

            # Validate secondary region
            if not self.validate_deployment(self.regions["secondary"], secondary_outputs):
                raise Exception("Secondary region validation failed")

            # Install tools in secondary region
            if "eks_cluster_name" in secondary_outputs:
                self.install_kubernetes_tools(
                    self.regions["secondary"],
                    secondary_outputs["eks_cluster_name"]
                )

            # Final validation
            self.final_validation()

            print("\n" + "="*60)
            print("🎉 DEPLOYMENT COMPLETED SUCCESSFULLY!")
            print("="*60)
            print("\nNext Steps:")
            print("1. Update your domain registrar with Route53 name servers")
            print("2. Configure monitoring alerts")
            print("3. Run disaster recovery tests")
            print("4. Deploy your applications")

        except Exception as e:
            print(f"\n❌ Deployment failed: {e}")
            sys.exit(1)

    def final_validation(self):
        """Final validation of the complete deployment"""
        print("\nPerforming final validation...")

        # Check Route53 health checks
        try:
            route53 = boto3.client('route53')
            health_checks = route53.list_health_checks()
            health_check_count = len(health_checks['HealthChecks'])
            print(f"✅ {health_check_count} Route53 health checks configured")
        except Exception as e:
            print(f"❌ Failed to verify Route53 health checks: {e}")

        # Check Global Accelerator
        try:
            ga = boto3.client('globalaccelerator', region_name='us-west-2')  # GA is global service
            accelerators = ga.list_accelerators()
            accelerator_count = len(accelerators['Accelerators'])
            print(f"✅ {accelerator_count} Global Accelerator(s) configured")
        except Exception as e:
            print(f"❌ Failed to verify Global Accelerator: {e}")

        print("✅ Final validation complete")


def main():
    parser = argparse.ArgumentParser(description="Deploy multi-region infrastructure")
    parser.add_argument(
        "--environment",
        required=True,
        choices=["dev", "staging", "prod"],
        help="Environment to deploy"
    )
    parser.add_argument(
        "--deploy-all",
        action="store_true",
        help="Deploy all components (global + both regions)"
    )
    parser.add_argument(
        "--region",
        choices=["us-east-1", "eu-west-1", "global"],
        help="Deploy specific region or global resources"
    )
    parser.add_argument(
        "--access-token",
        help="Pulumi access token (or set PULUMI_ACCESS_TOKEN env var)"
    )

    args = parser.parse_args()

    # Get access token from args or environment
    import os
    access_token = args.access_token or os.getenv("PULUMI_ACCESS_TOKEN")
    if not access_token:
        print("Error: Pulumi access token required. Set PULUMI_ACCESS_TOKEN env var or use --access-token")
        sys.exit(1)

    deployer = InfrastructureDeployer(args.environment, access_token)

    if args.deploy_all:
        deployer.deploy_all()
    elif args.region == "global":
        deployer.setup_environment()
        deployer.deploy_global_stack()
    elif args.region:
        deployer.setup_environment()
        is_primary = args.region == "us-east-1"
        outputs = deployer.deploy_regional_stack(args.region, is_primary)
        deployer.validate_deployment(args.region, outputs)
    else:
        print("Error: Must specify --deploy-all or --region")
        sys.exit(1)


if __name__ == "__main__":
    main()