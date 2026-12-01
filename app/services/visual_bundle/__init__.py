"""
Visual bundle - the spec behind Saarthi's interactive visual pane (tabs of
charts, slicers, measure toggle, pivot table). See bundle_builder.py for
the format and app/static/js/visuals/ for the renderer.
"""
from .bundle_builder import build_visual_bundle, describe_bundle, BUNDLE_VERSION
from .response_hook import attach_visual_bundle

__all__ = ["build_visual_bundle", "describe_bundle", "attach_visual_bundle", "BUNDLE_VERSION"]
