"""
Volleyball Analytics ML Manager Module

This module provides a unified interface for all machine learning models
used in volleyball analytics, including object detection, segmentation,
action recognition, and game state classification.
"""

from .ml_manager import MLManager
from .settings import ModelWeightsConfig, YOLOTrainingConfig, VideoMAETrainingConfig
from .enums import YOLOModelType, PlayerDetectionMode, GameState, VolleyballAction


def __getattr__(name):
    # UnifiedTrainer pulls in the training stack (pytorchvideo — the optional
    # `train` extra). Import it lazily so `from ml_manager import MLManager`
    # works for the app/worker without training dependencies installed.
    if name == "UnifiedTrainer":
        from .training.trainer import UnifiedTrainer
        return UnifiedTrainer
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__version__ = "1.0.0"
__author__ = "Volleyball Analytics Team"

__all__ = [
    "MLManager",
    "ModelWeightsConfig",
    "YOLOTrainingConfig",
    "VideoMAETrainingConfig",
    "UnifiedTrainer",
    "YOLOModelType",
    "PlayerDetectionMode", 
    "GameState",
    "VolleyballAction"
]
