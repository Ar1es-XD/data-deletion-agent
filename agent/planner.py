"""Stage 3: Deletion-route planner with lookalike/phishing domain verification."""

from __future__ import annotations

from urllib.parse import urlparse

from agent.models import CompanyCase, DeletionRoute


def verify_domain_matches(route_target: str, primary_domain: str) -> tuple[bool, str]:
    """Verify that an email or URL target belongs to the company's primary domain."""
    if "@" in route_target and not route_target.startswith("http"):
        target_domain = route_target.split("@")[-1].strip().lower()
    else:
        parsed = urlparse(route_target)
        host = (parsed.hostname or "").lower()
        # Local demo mock portal URLs include /portal/<company_id>/...
        if host in ("127.0.0.1", "localhost"):
            return True, host
        target_domain = host

    primary = primary_domain.lower()
    if target_domain == primary or target_domain.endswith("." + primary):
        return True, target_domain
    return False, target_domain


def plan_routes(
    case: CompanyCase,
    portal_base_url: str | None = None,
    route_overrides: dict[str, list[dict[str, str]]] | None = None,
) -> CompanyCase:
    """Choose and verify deletion routes for a company marked for deletion."""
    if case.policy_decision != "delete":
        return case

    candidates: list[DeletionRoute] = []

    if route_overrides and case.company_id in route_overrides:
        for item in route_overrides[case.company_id]:
            ok, dom = verify_domain_matches(item["target"], case.primary_domain)
            candidates.append(
                DeletionRoute(
                    channel=item["channel"],
                    target=item["target"],
                    domain=dom,
                    verified_domain=ok,
                )
            )
    else:
        # Prefer web form on mock portal for social/gaming companies if portal is running
        if portal_base_url and case.category in ("social", "gaming"):
            form_url = f"{portal_base_url.rstrip('/')}/portal/{case.company_id}/delete"
            ok, dom = verify_domain_matches(form_url, case.primary_domain)
            candidates.append(
                DeletionRoute(channel="form", target=form_url, domain=dom, verified_domain=ok)
            )

        # Standard email routes: privacy@ -> support@ -> grievance@
        for channel, prefix in (("email", "privacy"), ("email", "support"), ("grievance", "grievance")):
            addr = f"{prefix}@{case.primary_domain}"
            ok, dom = verify_domain_matches(addr, case.primary_domain)
            candidates.append(
                DeletionRoute(channel=channel, target=addr, domain=dom, verified_domain=ok)
            )

    # Filter out any unverified / lookalike domains
    verified_routes = [r for r in candidates if r.verified_domain]
    blocked = [r for r in candidates if not r.verified_domain]
    for b in blocked:
        case.notes.append(f"Blocked unverified/lookalike route: {b.target} (expected {case.primary_domain})")

    case.routes = verified_routes
    case.active_route_idx = 0
    if verified_routes:
        case.status = "planned"
    else:
        case.status = "failed"
        case.notes.append("No verified deletion routes available")
    return case
