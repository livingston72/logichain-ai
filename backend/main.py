"""
LogiChain AI — Flask Backend
Main application with REST endpoints and agent workflow orchestration.
Switched from FastAPI to Flask to avoid pydantic_core DLL issues on restricted systems.
"""

import asyncio
import json
import os
import uuid
import time
import threading
from datetime import datetime
from functools import wraps

from flask import Flask, request, jsonify, send_file, Response
from flask_cors import CORS
from sqlalchemy.orm import Session

from database import get_db, engine, Base, SessionLocal
from models import Shipment, Incident, RiskReport, Recommendation, UploadedDocument
from seed_data import seed_database
from agents.graph import build_workflow_graph, AgentState
from agents.document_intake import extract_text_from_file
from agents.risk_prediction import calculate_risk_score
from agents.mitigation import generate_recommendations, generate_executive_summary


# --- App Setup ---

app = Flask(__name__)
CORS(app)

# Uploads directory
UPLOAD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)


def get_session():
    return SessionLocal()


# --- Startup: Create tables and seed ---

with app.app_context():
    Base.metadata.create_all(bind=engine)
    seed_database()


# --- Dashboard Stats ---

@app.route("/api/dashboard/stats", methods=["GET"])
def get_dashboard_stats():
    db = get_session()
    try:
        total_shipments = db.query(Shipment).count()
        high_risk = db.query(Shipment).filter(Shipment.risk_level.in_(["High", "Critical"])).count()
        critical = db.query(Shipment).filter(Shipment.risk_level == "Critical").count()
        open_incidents = db.query(Incident).filter(Incident.active == True).count()
        total_recs = db.query(Recommendation).count()

        risk_dist = {"Low": 0, "Medium": 0, "High": 0, "Critical": 0}
        for level in risk_dist:
            risk_dist[level] = db.query(Shipment).filter(Shipment.risk_level == level).count()

        port_delays = {}
        ports = ["Singapore", "Shanghai", "Rotterdam", "Los Angeles", "Mumbai", "Dubai"]
        for port in ports:
            shipments = db.query(Shipment).filter(Shipment.port == port).all()
            if shipments:
                avg = sum(s.risk_score for s in shipments) / len(shipments)
                port_delays[port] = round(avg, 1)
            else:
                port_delays[port] = 0

        all_shipments = db.query(Shipment).all()
        avg_risk = sum(s.risk_score for s in all_shipments) / max(len(all_shipments), 1)

        return jsonify({
            "active_shipments": total_shipments,
            "high_risk_shipments": high_risk,
            "critical_shipments": critical,
            "open_incidents": open_incidents,
            "total_recommendations": total_recs,
            "avg_risk_score": round(avg_risk, 1),
            "risk_distribution": risk_dist,
            "port_delays": port_delays,
        })
    finally:
        db.close()


# --- Shipments ---

@app.route("/api/shipments", methods=["GET"])
def get_shipments():
    db = get_session()
    try:
        shipments = db.query(Shipment).order_by(Shipment.risk_score.desc()).all()
        return jsonify([{
            "id": s.id,
            "shipment_id": s.shipment_id,
            "supplier": s.supplier,
            "origin": s.origin,
            "destination": s.destination,
            "port": s.port,
            "eta": s.eta,
            "items": s.items,
            "quantity": s.quantity,
            "weight": s.weight,
            "container_id": s.container_id,
            "priority": s.priority,
            "status": s.status,
            "risk_score": s.risk_score,
            "risk_level": s.risk_level,
            "created_at": s.created_at.isoformat() if s.created_at else None,
        } for s in shipments])
    finally:
        db.close()


@app.route("/api/shipments/<shipment_id>", methods=["GET"])
def get_shipment(shipment_id):
    db = get_session()
    try:
        shipment = db.query(Shipment).filter(Shipment.shipment_id == shipment_id).first()
        if not shipment:
            return jsonify({"error": "Shipment not found"}), 404

        reports = db.query(RiskReport).filter(RiskReport.shipment_id == shipment.id).all()
        report_data = []
        for r in reports:
            recs = db.query(Recommendation).filter(Recommendation.risk_report_id == r.id).all()
            report_data.append({
                "report_id": r.report_id,
                "overall_risk": r.overall_risk,
                "risk_score": r.risk_score,
                "reasons": r.reasons if isinstance(r.reasons, list) else json.loads(r.reasons or "[]"),
                "affected_incidents": r.affected_incidents if isinstance(r.affected_incidents, list) else json.loads(r.affected_incidents or "[]"),
                "executive_summary": r.executive_summary,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "recommendations": [{
                    "action": rec.action,
                    "action_type": rec.action_type,
                    "alternative_port": rec.alternative_port,
                    "alternative_supplier": rec.alternative_supplier,
                    "business_impact": rec.business_impact,
                    "confidence": rec.confidence,
                    "priority": rec.priority,
                    "estimated_cost_impact": rec.estimated_cost_impact,
                } for rec in recs]
            })

        return jsonify({
            "shipment": {
                "id": shipment.id,
                "shipment_id": shipment.shipment_id,
                "supplier": shipment.supplier,
                "origin": shipment.origin,
                "destination": shipment.destination,
                "port": shipment.port,
                "eta": shipment.eta,
                "items": shipment.items,
                "quantity": shipment.quantity,
                "weight": shipment.weight,
                "container_id": shipment.container_id,
                "priority": shipment.priority,
                "status": shipment.status,
                "risk_score": shipment.risk_score,
                "risk_level": shipment.risk_level,
            },
            "risk_reports": report_data,
        })
    finally:
        db.close()


# --- Incidents ---

@app.route("/api/incidents", methods=["GET"])
def get_incidents():
    db = get_session()
    try:
        incidents = db.query(Incident).order_by(Incident.severity.desc()).all()
        return jsonify([{
            "id": inc.id,
            "incident_id": inc.incident_id,
            "type": inc.type,
            "severity": inc.severity,
            "affected_port": inc.affected_port,
            "description": inc.description,
            "confidence": inc.confidence,
            "active": inc.active,
            "region": inc.region,
            "expected_delay_days": inc.expected_delay_days,
            "timestamp": inc.timestamp.isoformat() if inc.timestamp else None,
        } for inc in incidents])
    finally:
        db.close()


# --- Risk Reports ---

@app.route("/api/risk-reports", methods=["GET"])
def get_risk_reports():
    db = get_session()
    try:
        reports = db.query(RiskReport).order_by(RiskReport.created_at.desc()).all()
        result = []
        for r in reports:
            shipment = db.query(Shipment).filter(Shipment.id == r.shipment_id).first()
            recs = db.query(Recommendation).filter(Recommendation.risk_report_id == r.id).all()

            reasons = r.reasons
            if isinstance(reasons, str):
                try:
                    reasons = json.loads(reasons)
                except:
                    reasons = [reasons]

            affected = r.affected_incidents
            if isinstance(affected, str):
                try:
                    affected = json.loads(affected)
                except:
                    affected = [affected]

            result.append({
                "report_id": r.report_id,
                "shipment_id": shipment.shipment_id if shipment else "Unknown",
                "overall_risk": r.overall_risk,
                "risk_score": r.risk_score,
                "reasons": reasons,
                "affected_incidents": affected,
                "executive_summary": r.executive_summary,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "recommendations": [{
                    "id": rec.id,
                    "action": rec.action,
                    "action_type": rec.action_type,
                    "alternative_port": rec.alternative_port,
                    "alternative_supplier": rec.alternative_supplier,
                    "business_impact": rec.business_impact,
                    "confidence": rec.confidence,
                    "priority": rec.priority,
                    "estimated_cost_impact": rec.estimated_cost_impact,
                } for rec in recs]
            })
        return jsonify(result)
    finally:
        db.close()


# --- Report Download ---

@app.route("/api/reports/<report_id>/download", methods=["GET"])
def download_report(report_id):
    db = get_session()
    try:
        report = db.query(RiskReport).filter(RiskReport.report_id == report_id).first()
        if not report:
            return jsonify({"error": "Report not found"}), 404

        shipment = db.query(Shipment).filter(Shipment.id == report.shipment_id).first()
        recs = db.query(Recommendation).filter(Recommendation.risk_report_id == report.id).all()

        content = f"LOGICHAIN AI — RISK ASSESSMENT REPORT\n"
        content += f"{'='*60}\n"
        content += f"Report ID: {report.report_id}\n"
        content += f"Generated: {report.created_at.strftime('%Y-%m-%d %H:%M UTC') if report.created_at else 'N/A'}\n\n"

        if shipment:
            content += f"SHIPMENT DETAILS\n{'-'*40}\n"
            content += f"Shipment ID: {shipment.shipment_id}\n"
            content += f"Supplier: {shipment.supplier}\n"
            content += f"Route: {shipment.origin} → {shipment.destination}\n"
            content += f"Port: {shipment.port}\n"
            content += f"ETA: {shipment.eta}\n"
            content += f"Items: {shipment.items}\n"
            content += f"Container: {shipment.container_id}\n"
            content += f"Priority: {shipment.priority}\n\n"

        content += f"RISK ASSESSMENT\n{'-'*40}\n"
        content += f"Overall Risk: {report.overall_risk}\n"
        content += f"Risk Score: {report.risk_score}/100\n\n"

        reasons = report.reasons
        if isinstance(reasons, str):
            try:
                reasons = json.loads(reasons)
            except:
                reasons = [reasons]

        if reasons:
            content += f"RISK FACTORS\n{'-'*40}\n"
            for i, reason in enumerate(reasons, 1):
                content += f"  {i}. {reason}\n"
            content += "\n"

        if recs:
            content += f"RECOMMENDATIONS\n{'-'*40}\n"
            for i, rec in enumerate(recs, 1):
                content += f"\n  {i}. [{rec.priority}] {rec.action}\n"
                content += f"     Type: {rec.action_type}\n"
                content += f"     Confidence: {int(rec.confidence * 100)}%\n"
                content += f"     Cost Impact: {rec.estimated_cost_impact}\n"
                content += f"     Business Impact: {rec.business_impact}\n"

        content += f"\n{'='*60}\n"
        content += f"EXECUTIVE SUMMARY\n{'-'*40}\n"
        content += report.executive_summary or "No summary available."
        content += f"\n\n{'='*60}\n"
        content += "LogiChain AI — Autonomous Risk Assessment System\n"

        return Response(
            content,
            mimetype="text/plain",
            headers={
                "Content-Disposition": f'attachment; filename="risk_report_{report_id}.txt"'
            }
        )
    finally:
        db.close()


# --- File Upload & Agent Workflow ---

@app.route("/api/upload", methods=["POST"])
def upload_document():
    if "file" not in request.files:
        return jsonify({"error": "No file provided"}), 400

    file = request.files["file"]
    if not file.filename:
        return jsonify({"error": "No filename"}), 400

    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in ("pdf", "docx", "txt"):
        return jsonify({"error": "Unsupported file type. Use PDF, DOCX, or TXT."}), 400

    file_path = os.path.join(UPLOAD_DIR, f"{uuid.uuid4().hex}_{file.filename}")
    file.save(file_path)

    raw_text = extract_text_from_file(file_path, ext)
    if not raw_text and ext in ("pdf", "docx"):
        try:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                raw_text = f.read()
        except:
            raw_text = ""

    db = get_session()
    try:
        # Run agent workflow synchronously
        graph = build_workflow_graph()
        state = AgentState(
            raw_text=raw_text,
            filename=file.filename,
            file_type=ext,
            db_session=db,
        )

        # Run synchronously (no async in Flask)
        loop = asyncio.new_event_loop()
        state = loop.run_until_complete(graph.run(state))
        loop.close()

        extracted = state.extracted_shipment

        shipment = db.query(Shipment).filter(
            Shipment.shipment_id == extracted.get("shipment_id")
        ).first()

        if not shipment:
            shipment = Shipment(
                shipment_id=extracted.get("shipment_id", f"SHP-{uuid.uuid4().hex[:8].upper()}"),
                supplier=extracted.get("supplier", "Unknown"),
                origin=extracted.get("origin", "Unknown"),
                destination=extracted.get("destination", "Unknown"),
                port=extracted.get("port", "Unknown"),
                eta=extracted.get("eta", ""),
                items=extracted.get("items", "General Cargo"),
                quantity=extracted.get("quantity", 0),
                weight=extracted.get("weight", 0),
                container_id=extracted.get("container_id", ""),
                priority=extracted.get("priority", "Medium"),
                status="In Transit",
                risk_score=state.risk_assessment.get("risk_score", 0),
                risk_level=state.risk_assessment.get("risk_level", "Low"),
            )
            db.add(shipment)
            db.flush()
        else:
            shipment.risk_score = state.risk_assessment.get("risk_score", 0)
            shipment.risk_level = state.risk_assessment.get("risk_level", "Low")

        doc = UploadedDocument(
            filename=file.filename,
            file_type=ext,
            extracted_text=raw_text[:5000],
            structured_data=json.dumps(extracted),
            shipment_id=shipment.id,
        )
        db.add(doc)

        report_id = f"RPT-{uuid.uuid4().hex[:8].upper()}"
        risk_report = RiskReport(
            report_id=report_id,
            shipment_id=shipment.id,
            overall_risk=state.risk_assessment.get("risk_level", "Low"),
            risk_score=state.risk_assessment.get("risk_score", 0),
            reasons=json.dumps(state.risk_assessment.get("reasons", [])),
            affected_incidents=json.dumps(state.risk_assessment.get("affected_incidents", [])),
            executive_summary=state.executive_summary,
        )
        db.add(risk_report)
        db.flush()

        for rec in state.recommendations:
            recommendation = Recommendation(
                risk_report_id=risk_report.id,
                action=rec["action"],
                action_type=rec["action_type"],
                alternative_port=rec.get("alternative_port", ""),
                alternative_supplier=rec.get("alternative_supplier", ""),
                business_impact=rec.get("business_impact", ""),
                confidence=rec.get("confidence", 0.8),
                priority=rec.get("priority", "Medium"),
                estimated_cost_impact=rec.get("estimated_cost_impact", ""),
            )
            db.add(recommendation)

        db.commit()

        return jsonify({
            "document_id": doc.id,
            "filename": file.filename,
            "extracted_fields": extracted,
            "workflow_id": state.workflow_id,
            "message": f"Document processed. Risk level: {shipment.risk_level} ({shipment.risk_score}/100)",
        })

    except Exception as e:
        db.rollback()
        return jsonify({"error": str(e)}), 500
    finally:
        db.close()


# --- What-If Simulation ---

@app.route("/api/what-if", methods=["POST"])
def what_if_simulation():
    data = request.get_json()
    if not data:
        return jsonify({"error": "No data provided"}), 400

    target_port = data.get("target_port", "")
    scenario = data.get("scenario", "")
    severity = data.get("severity_override", 9)

    db = get_session()
    try:
        affected_shipments = db.query(Shipment).filter(Shipment.port == target_port).all()

        if not affected_shipments:
            return jsonify({
                "scenario": scenario,
                "target_port": target_port,
                "affected_shipments": [],
                "total_affected": 0,
                "summary": f"No active shipments routed through {target_port}.",
            })

        existing_incidents = db.query(Incident).filter(
            Incident.affected_port == target_port, Incident.active == True
        ).all()

        simulated_incident = {
            "incident_id": f"SIM-{uuid.uuid4().hex[:6].upper()}",
            "type": scenario.replace("_", " ").title(),
            "severity": severity,
            "affected_port": target_port,
            "description": f"Simulated scenario: {scenario} at {target_port}",
            "confidence": 0.95,
            "expected_delay_days": severity,
            "relevance_score": 0.95,
            "match_reasons": ["Simulated scenario — direct port impact"],
        }

        impacts = []
        for ship in affected_shipments:
            original_score = ship.risk_score
            original_level = ship.risk_level

            all_incidents = [{
                "incident_id": inc.incident_id,
                "type": inc.type,
                "severity": inc.severity,
                "affected_port": inc.affected_port,
                "confidence": inc.confidence,
                "expected_delay_days": inc.expected_delay_days,
                "relevance_score": 0.8,
                "match_reasons": [],
            } for inc in existing_incidents]
            all_incidents.append(simulated_incident)

            ship_dict = {
                "shipment_id": ship.shipment_id,
                "port": ship.port,
                "priority": ship.priority,
                "eta": ship.eta,
            }
            new_score, new_level, _ = calculate_risk_score(ship_dict, all_incidents)

            from agents.mitigation import ALTERNATIVE_PORTS
            alt_ports = ALTERNATIVE_PORTS.get(target_port, ["Nearby alternative port"])
            rec = f"Reroute via {alt_ports[0]}. Switch to air freight if priority is Critical."

            impacts.append({
                "shipment_id": ship.shipment_id,
                "original_risk": original_level,
                "new_risk": new_level,
                "original_score": original_score,
                "new_score": new_score,
                "delay_days": severity,
                "recommendation": rec,
            })

        avg_increase = sum(i["new_score"] - i["original_score"] for i in impacts) / max(len(impacts), 1)
        critical_count = sum(1 for i in impacts if i["new_risk"] == "Critical")

        summary = (
            f"What-If Analysis: {scenario.replace('_', ' ').title()} at {target_port}\n\n"
            f"{len(impacts)} shipment(s) would be affected. "
            f"Average risk score increase: {avg_increase:.1f} points.\n"
            f"Critical shipments: {critical_count}. "
            f"Immediate rerouting recommended for high-priority cargo."
        )

        return jsonify({
            "scenario": scenario,
            "target_port": target_port,
            "affected_shipments": impacts,
            "total_affected": len(impacts),
            "summary": summary,
        })
    finally:
        db.close()


# --- Analyze All Shipments ---

@app.route("/api/analyze-all", methods=["POST"])
def analyze_all_shipments():
    db = get_session()
    try:
        shipments = db.query(Shipment).all()
        incidents = db.query(Incident).filter(Incident.active == True).all()

        analyzed = 0
        for ship in shipments:
            relevant = []
            for inc in incidents:
                relevance = 0.0
                if inc.affected_port.lower() == ship.port.lower():
                    relevance = 0.8
                elif inc.region == "Global":
                    relevance = 0.4
                if relevance > 0:
                    relevant.append({
                        "incident_id": inc.incident_id,
                        "type": inc.type,
                        "severity": inc.severity,
                        "affected_port": inc.affected_port,
                        "confidence": inc.confidence,
                        "expected_delay_days": inc.expected_delay_days,
                        "relevance_score": relevance,
                        "match_reasons": [],
                    })

            ship_dict = {
                "shipment_id": ship.shipment_id,
                "port": ship.port,
                "priority": ship.priority,
                "eta": ship.eta,
                "supplier": ship.supplier,
                "origin": ship.origin,
                "destination": ship.destination,
                "items": ship.items,
            }

            score, level, reasons = calculate_risk_score(ship_dict, relevant)
            ship.risk_score = score
            ship.risk_level = level

            recs = generate_recommendations(
                ship_dict,
                {"risk_score": score, "risk_level": level, "incident_count": len(relevant)},
                relevant
            )
            summary = generate_executive_summary(
                ship_dict,
                {"risk_score": score, "risk_level": level, "incident_count": len(relevant)},
                recs
            )

            report = RiskReport(
                report_id=f"RPT-{uuid.uuid4().hex[:8].upper()}",
                shipment_id=ship.id,
                overall_risk=level,
                risk_score=score,
                reasons=json.dumps(reasons),
                affected_incidents=json.dumps([i["incident_id"] for i in relevant]),
                executive_summary=summary,
            )
            db.add(report)
            db.flush()

            for rec in recs:
                db.add(Recommendation(
                    risk_report_id=report.id,
                    action=rec["action"],
                    action_type=rec["action_type"],
                    alternative_port=rec.get("alternative_port", ""),
                    alternative_supplier=rec.get("alternative_supplier", ""),
                    business_impact=rec.get("business_impact", ""),
                    confidence=rec.get("confidence", 0.8),
                    priority=rec.get("priority", "Medium"),
                    estimated_cost_impact=rec.get("estimated_cost_impact", ""),
                ))

            analyzed += 1

        db.commit()
        return jsonify({"message": f"Analyzed {analyzed} shipments", "analyzed": analyzed})
    except Exception as e:
        db.rollback()
        return jsonify({"error": str(e)}), 500
    finally:
        db.close()


# --- Health Check ---

@app.route("/api/health", methods=["GET"])
def health_check():
    return jsonify({"status": "healthy", "service": "LogiChain AI", "version": "1.0.0"})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, debug=True)
