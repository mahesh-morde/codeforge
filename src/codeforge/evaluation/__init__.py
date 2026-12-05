"""
CodeForge Evaluation Subsystem.
Benchmark evaluation engine for coding agents, reproducible packaging,
mathematical metrics, and tamper-resistant audit reports.
"""

from codeforge.evaluation.models import (
    EvaluationStatus,
    AgentType,
    CandidateTaskPackage,
    AgentInvocationConfig,
    AgentExecutionResult,
    AttemptRecord,
    TaskEvaluationSummary,
    EvaluationMetrics,
    EvaluationRunConfig,
    EvaluationManifest,
    AgentMetadata,
)
from codeforge.evaluation.policy import EvaluationPolicy
from codeforge.evaluation.agent_protocol import BaseAgentAdapter
from codeforge.evaluation.agent_registry import AgentRegistry, default_registry
from codeforge.evaluation.adapters import MockAgent, GenericCommandAgent
from codeforge.evaluation.task_presenter import TaskPresenter, HiddenEvaluationArtifacts
from codeforge.evaluation.workspace import CandidateWorkspaceManager
from codeforge.evaluation.patch_collector import PatchCollector, CandidatePatchInfo
from codeforge.evaluation.evaluation_runner import EvaluationRunner
from codeforge.evaluation.metrics import MetricsEngine, compute_pass_at_k
from codeforge.evaluation.reporting import EvaluationReporter, EvaluationComparator
from codeforge.evaluation.reproducibility import (
    EvaluationArtifactManager,
    EvaluationVerifier,
    EvaluationVerificationResult,
)
from codeforge.evaluation.exceptions import (
    EvaluationError,
    AgentRegistrationError,
    AgentExecutionError,
    AgentTimeoutError,
    InvalidPatchError,
    WorkspaceIsolationError,
    SandboxExecutionError,
    TaskIneligibleError,
    EvaluationTamperError,
)

__all__ = [
    "EvaluationStatus",
    "AgentType",
    "CandidateTaskPackage",
    "AgentInvocationConfig",
    "AgentExecutionResult",
    "AttemptRecord",
    "TaskEvaluationSummary",
    "EvaluationMetrics",
    "EvaluationRunConfig",
    "EvaluationManifest",
    "AgentMetadata",
    "EvaluationPolicy",
    "BaseAgentAdapter",
    "AgentRegistry",
    "default_registry",
    "MockAgent",
    "GenericCommandAgent",
    "TaskPresenter",
    "HiddenEvaluationArtifacts",
    "CandidateWorkspaceManager",
    "PatchCollector",
    "CandidatePatchInfo",
    "EvaluationRunner",
    "MetricsEngine",
    "compute_pass_at_k",
    "EvaluationReporter",
    "EvaluationComparator",
    "EvaluationArtifactManager",
    "EvaluationVerifier",
    "EvaluationVerificationResult",
    "EvaluationError",
    "AgentRegistrationError",
    "AgentExecutionError",
    "AgentTimeoutError",
    "InvalidPatchError",
    "WorkspaceIsolationError",
    "SandboxExecutionError",
    "TaskIneligibleError",
    "EvaluationTamperError",
]
