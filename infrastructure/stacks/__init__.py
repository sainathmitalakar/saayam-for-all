"""
Infrastructure Stacks Package

Contains Pulumi stack definitions for multi-region high-availability infrastructure.
"""

from .global_stack import GlobalStack
from .regional_stack import RegionalStack

__all__ = [
    "GlobalStack",
    "RegionalStack"
]