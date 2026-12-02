"""
HTTP routes, one blueprint per endpoint group.

Registration order defines the group order of ``GET /api/docs``.
"""

from . import agents, contracts, crypto, did, llm, metrics, trust, ui, wire

BLUEPRINTS = [
    ui.bp,
    agents.bp,
    contracts.bp,
    wire.bp,
    did.bp,
    trust.bp,
    crypto.bp,
    llm.bp,
    metrics.bp,
]


def register_routes(app) -> None:
    for bp in BLUEPRINTS:
        app.register_blueprint(bp)
