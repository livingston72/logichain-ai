"""
LogiChain AI — Agent 3: Risk Prediction Agent
Calculates composite risk scores and generates human-readable explanations.
"""

from datetime import datetime, timedelta
import random


PRIORITY_WEIGHTS = {
    "Critical": 1.5,
    "High": 1.25,
    "Medium": 1.0,
    "Low": 0.75,
}


def calculate_risk_score(shipment: dict, incidents: list) -> tuple:
    """
    Calculate composite risk score (0-100) based on:
    - Incident severity × confidence × relevance
    - Shipment priority multiplier
    - ETA proximity (closer ETA = higher risk)
    - Number of overlapping incidents
    """
    if not incidents:
        base_score = random.uniform(5, 20)
        return round(base_score, 1), "Low", []

    # Base incident score
    incident_score = 0
    reasons = []

    for inc in incidents:
        severity_contribution = (inc["severity"] / 10) * inc["confidence"] * inc["relevance_score"]
        incident_score += severity_contribution * 25  # Scale to ~25 per major incident

        # Build reason
        delay = inc.get("expected_delay_days", 0)
        if delay > 0:
            reasons.append(
                f"{inc['type']} at {inc['affected_port']} (severity {inc['severity']}/10, "
                f"confidence {int(inc['confidence']*100)}%). Expected delay: {delay} days."
            )
        else:
            reasons.append(
                f"{inc['type']} detected in region (severity {inc['severity']}/10, "
                f"confidence {int(inc['confidence']*100)}%). May increase operational costs."
            )

    # Priority multiplier
    priority = shipment.get("priority", "Medium")
    priority_mult = PRIORITY_WEIGHTS.get(priority, 1.0)
    incident_score *= priority_mult

    if priority in ("Critical", "High"):
        reasons.append(f"Shipment priority is {priority}, amplifying risk impact.")

    # ETA proximity factor
    try:
        eta_str = shipment.get("eta", "")
        eta_date = datetime.strptime(eta_str, "%Y-%m-%d")
        days_until_eta = (eta_date - datetime.utcnow()).days

        if days_until_eta <= 2:
            incident_score *= 1.4
            reasons.append(f"ETA is in {days_until_eta} days — imminent arrival increases risk exposure.")
        elif days_until_eta <= 5:
            incident_score *= 1.15
            reasons.append(f"ETA is in {days_until_eta} days — limited buffer for delay absorption.")
    except (ValueError, TypeError):
        pass

    # Multiple incidents compound risk
    if len(incidents) >= 3:
        incident_score *= 1.2
        reasons.append(f"{len(incidents)} concurrent risk events detected — compounding effect applied.")
    elif len(incidents) >= 2:
        incident_score *= 1.1

    # Cap at 100
    final_score = min(100, round(incident_score, 1))

    # Classify
    if final_score >= 76:
        level = "Critical"
    elif final_score >= 51:
        level = "High"
    elif final_score >= 26:
        level = "Medium"
    else:
        level = "Low"

    return final_score, level, reasons


def generate_risk_explanation(shipment: dict, incidents: list, score: float, level: str, reasons: list) -> str:
    """Generate a detailed human-readable risk explanation."""
    port = shipment.get("port", "Unknown")
    shipment_id = shipment.get("shipment_id", "Unknown")
    supplier = shipment.get("supplier", "Unknown")
    eta = shipment.get("eta", "Unknown")
    items = shipment.get("items", "Cargo")

    explanation = f"Risk Assessment for {shipment_id}\n"
    explanation += f"{'='*50}\n\n"
    explanation += f"Supplier: {supplier}\n"
    explanation += f"Route: {shipment.get('origin', 'Unknown')} → {shipment.get('destination', 'Unknown')}\n"
    explanation += f"Port: {port}\n"
    explanation += f"ETA: {eta}\n"
    explanation += f"Cargo: {items}\n\n"
    explanation += f"Overall Risk: {level} ({score}/100)\n\n"

    if reasons:
        explanation += "Risk Factors:\n"
        for i, reason in enumerate(reasons, 1):
            explanation += f"  {i}. {reason}\n"

    # Add inventory/factory impact for high risk
    if score >= 50:
        buffer_days = random.randint(1, 4)
        total_delay = sum(inc.get("expected_delay_days", 0) for inc in incidents[:3])
        explanation += f"\nFactory inventory buffer: {buffer_days} days\n"
        explanation += f"Total expected delay: {total_delay} days\n"
        if total_delay > buffer_days:
            explanation += f"⚠ STOCKOUT RISK: Delay exceeds buffer by {total_delay - buffer_days} days\n"

    return explanation


def risk_prediction_agent(state) -> "AgentState":
    """
    Agent 3: Risk Prediction
    Compares shipment details against detected incidents to calculate risk.
    """
    shipment = state.extracted_shipment
    incidents = state.relevant_incidents

    score, level, reasons = calculate_risk_score(shipment, incidents)
    explanation = generate_risk_explanation(shipment, incidents, score, level, reasons)

    state.risk_assessment = {
        "shipment_id": shipment.get("shipment_id", ""),
        "risk_score": score,
        "risk_level": level,
        "reasons": reasons,
        "explanation": explanation,
        "affected_incidents": [inc["incident_id"] for inc in incidents],
        "incident_count": len(incidents),
    }

    return state
