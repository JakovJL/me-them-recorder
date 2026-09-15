"""Domain mixin modules for the WebApi bridge.

``gui/web_api.py`` stays the composition root: it defines ``WebApi`` and its
``__init__`` plus the cross-domain event/exit plumbing, and inherits the
domain mixins from this package. The public js_api contract is frozen — every
method remains reachable on the same ``WebApi`` object, so the frontend, the
tray, and the tests are unaffected by the split.
"""
