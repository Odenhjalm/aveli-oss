from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping


@dataclass(frozen=True, slots=True)
class BrowserCapabilityClassificationDefinition:
    classification_state: str
    meaning: str
    fail_closed: bool
    product_truth_unchanged: bool = True


@dataclass(frozen=True, slots=True)
class BrowserCapabilitySurfaceDefinition:
    capability_surface: str
    meaning: str


BROWSER_CAPABILITY_CLASSIFICATION_REGISTRY: Mapping[
    str,
    BrowserCapabilityClassificationDefinition,
] = MappingProxyType(
    {
        "supported": BrowserCapabilityClassificationDefinition(
            classification_state="supported",
            meaning="Browser class produced accepted capability observation.",
            fail_closed=False,
        ),
        "unsupported": BrowserCapabilityClassificationDefinition(
            classification_state="unsupported",
            meaning="Browser class is not product-supported for the capability.",
            fail_closed=True,
        ),
        "blocked": BrowserCapabilityClassificationDefinition(
            classification_state="blocked",
            meaning="Capability is blocked by policy, environment, permission, or guard.",
            fail_closed=True,
        ),
        "unavailable": BrowserCapabilityClassificationDefinition(
            classification_state="unavailable",
            meaning="Required browser, hardware, API, or media surface is unavailable.",
            fail_closed=True,
        ),
        "permission_denied": BrowserCapabilityClassificationDefinition(
            classification_state="permission_denied",
            meaning="User or browser denied permission.",
            fail_closed=True,
        ),
        "browser_limitation": BrowserCapabilityClassificationDefinition(
            classification_state="browser_limitation",
            meaning="Browser engine behavior limited capability observation.",
            fail_closed=True,
        ),
        "platform_limitation": BrowserCapabilityClassificationDefinition(
            classification_state="platform_limitation",
            meaning="Operating system or platform surface limited capability observation.",
            fail_closed=True,
        ),
        "hardware_limitation": BrowserCapabilityClassificationDefinition(
            classification_state="hardware_limitation",
            meaning="Required camera, microphone, or device capability was missing or insufficient.",
            fail_closed=True,
        ),
        "graphics_limitation": BrowserCapabilityClassificationDefinition(
            classification_state="graphics_limitation",
            meaning="GPU, WebGL, CanvasKit, or graphics capability limited behavior.",
            fail_closed=True,
        ),
        "media_limitation": BrowserCapabilityClassificationDefinition(
            classification_state="media_limitation",
            meaning="Media capture, track, codec, device, or permission behavior limited behavior.",
            fail_closed=True,
        ),
        "flutter_limitation": BrowserCapabilityClassificationDefinition(
            classification_state="flutter_limitation",
            meaning="Flutter Web exposure or semantics limited validation behavior.",
            fail_closed=True,
        ),
        "webrtc_limitation": BrowserCapabilityClassificationDefinition(
            classification_state="webrtc_limitation",
            meaning="Browser WebRTC behavior limited transport behavior.",
            fail_closed=True,
        ),
        "network_limitation": BrowserCapabilityClassificationDefinition(
            classification_state="network_limitation",
            meaning="Network reachability, policy, or transport availability limited capability observation.",
            fail_closed=True,
        ),
        "environment_limitation": BrowserCapabilityClassificationDefinition(
            classification_state="environment_limitation",
            meaning="Acceptance environment limited capability observation.",
            fail_closed=True,
        ),
        "unknown": BrowserCapabilityClassificationDefinition(
            classification_state="unknown",
            meaning="Capability observation is insufficient for a more specific classification.",
            fail_closed=True,
        ),
    }
)

BROWSER_CAPABILITY_SURFACE_REGISTRY: Mapping[
    str,
    BrowserCapabilitySurfaceDefinition,
] = MappingProxyType(
    {
        "camera": BrowserCapabilitySurfaceDefinition(
            capability_surface="camera",
            meaning="Camera availability, permission, capture, or track behavior.",
        ),
        "microphone": BrowserCapabilitySurfaceDefinition(
            capability_surface="microphone",
            meaning="Microphone availability, permission, capture, or track behavior.",
        ),
        "video_receive": BrowserCapabilitySurfaceDefinition(
            capability_surface="video_receive",
            meaning="Learner receive-side video observation.",
        ),
        "audio_receive": BrowserCapabilitySurfaceDefinition(
            capability_surface="audio_receive",
            meaning="Learner receive-side audio observation.",
        ),
        "blur_effect": BrowserCapabilitySurfaceDefinition(
            capability_surface="blur_effect",
            meaning="Background blur capability observation.",
        ),
        "background_image_effect": BrowserCapabilitySurfaceDefinition(
            capability_surface="background_image_effect",
            meaning="Background image replacement capability observation.",
        ),
        "camera_switch": BrowserCapabilitySurfaceDefinition(
            capability_surface="camera_switch",
            meaning="Camera switching capability observation.",
        ),
        "mute_control": BrowserCapabilitySurfaceDefinition(
            capability_surface="mute_control",
            meaning="Mute and unmute capability observation.",
        ),
        "graphics": BrowserCapabilitySurfaceDefinition(
            capability_surface="graphics",
            meaning="Graphics, WebGL, CanvasKit, or rendering capability observation.",
        ),
        "flutter_semantics": BrowserCapabilitySurfaceDefinition(
            capability_surface="flutter_semantics",
            meaning="Flutter Web semantics and accessibility capability observation.",
        ),
        "webrtc_transport": BrowserCapabilitySurfaceDefinition(
            capability_surface="webrtc_transport",
            meaning="WebRTC transport capability observation.",
        ),
        "network": BrowserCapabilitySurfaceDefinition(
            capability_surface="network",
            meaning="Network reachability or transport availability observation.",
        ),
        "environment": BrowserCapabilitySurfaceDefinition(
            capability_surface="environment",
            meaning="Acceptance environment capability observation.",
        ),
    }
)
