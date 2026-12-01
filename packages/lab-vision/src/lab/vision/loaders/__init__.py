"""Perception loader implementations and their stable ABI."""

from __future__ import annotations

from lab.vision.loaders.base import Device, Loader, ModelLoadError, ModelSpec
from lab.vision.loaders.birefnet import BiRefNetLoader
from lab.vision.loaders.depth_anything import DepthAnythingLoader
from lab.vision.loaders.dfine import COCO_LABELS, DFineLoader, normalize_coco_query
from lab.vision.loaders.esrgan import RealEsrganLoader
from lab.vision.loaders.florence2 import Florence2Loader
from lab.vision.loaders.gdino import GroundingDinoLoader
from lab.vision.loaders.rtdetr import RtDetrLoader
from lab.vision.loaders.sam2 import Sam2Loader
from lab.vision.loaders.swin2sr import Swin2SRLoader
from lab.vision.loaders.upernet import UperNetLoader
from lab.vision.loaders.vitpose import VitPoseLoader
from lab.vision.loaders.wd_tagger import WdTaggerLoader

__all__ = [
    "COCO_LABELS",
    "BiRefNetLoader",
    "DFineLoader",
    "DepthAnythingLoader",
    "Device",
    "Florence2Loader",
    "GroundingDinoLoader",
    "Loader",
    "ModelLoadError",
    "ModelSpec",
    "RealEsrganLoader",
    "RtDetrLoader",
    "Sam2Loader",
    "Swin2SRLoader",
    "UperNetLoader",
    "VitPoseLoader",
    "WdTaggerLoader",
    "normalize_coco_query",
]
