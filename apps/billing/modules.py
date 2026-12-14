"""The parts of SalesTracker a plan can include.

Field sales itself (attendance, live map, outlets, products, visits, orders,
beat plans, messages) is in every plan. These modules come on top. A company
on its free trial has all of them.

`PATHS` says which API addresses belong to each module, by prefix after
/api/v1/. The longest matching prefix wins, so "reports/sales" can belong to
Reports while "reports/stock-summary" belongs to Distribution.
"""

MODULES = {
    "distribution": {
        "name": "Distribution",
        "description": "Distributor stock, deliveries, stock requests, deposits, outlet dues and damage claims.",
    },
    "reports": {
        "name": "Reports",
        "description": "Sales reports, team ranking, and the reps' own reports in the app.",
    },
    "targets": {
        "name": "Targets",
        "description": "Monthly sales targets for each rep, and progress against them.",
    },
    "offers": {
        "name": "Offers",
        "description": "Trade offers and schemes that reps see in the app.",
    },
    "team": {
        "name": "Leave and expenses",
        "description": "Reps ask for leave and claim expenses; managers decide.",
    },
    "gps_alerts": {
        "name": "Fake GPS alerts",
        "description": "A list of fake GPS and location jumps, and alerts to managers' phones.",
    },
}

ALL = tuple(MODULES)

PATHS = {
    # Distribution
    "indents": "distribution",
    "primary-invoices": "distribution",
    "deposits": "distribution",
    "deliveries": "distribution",
    "damage-claims": "distribution",
    "stock": "distribution",
    "distribution/": "distribution",
    "outlet-dues": "distribution",
    "outlet-payments": "distribution",
    "reports/order-vs-delivery": "distribution",
    "reports/stock-summary": "distribution",
    "reports/money-summary": "distribution",
    "field/dues": "distribution",
    # Reports
    "reports/sales": "reports",
    "reports/ranking": "reports",
    "field/reports/": "reports",
    # The rest
    "targets": "targets",
    "offers": "offers",
    "leave-requests": "team",
    "expenses": "team",
    "location/gps-alerts": "gps_alerts",
}


def module_for_path(path):
    """The module an API path belongs to, or None when every plan has it."""
    prefix = "/api/v1/"
    if not path.startswith(prefix):
        return None
    rest = path[len(prefix):]
    best = None
    for start, module in PATHS.items():
        if rest.startswith(start) and (best is None or len(start) > len(best[0])):
            # "stock" must not catch "stockists": whole words only.
            tail = rest[len(start):]
            if start.endswith("/") or tail == "" or tail[0] in "/?":
                best = (start, module)
    return best[1] if best else None


def clean(modules):
    """Known module codes only, in the standard order."""
    wanted = set(modules or ())
    return [code for code in ALL if code in wanted]
