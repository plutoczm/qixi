"""HTTP route groups for the 寻栖 modular monolith (BE2 / S12.34).

Each module exposes ``register_<group>_routes(app, ctx)`` and receives every
dependency through the injected :class:`stay_agent.app_context.AppContext`, so
routes never reach for module globals, suppliers or the database directly.
"""
