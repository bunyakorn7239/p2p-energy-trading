"""
ks_api.py — Flask Blueprint for the KS pricing rule (no existing route changed).

    POST /api/ks/compare                same payload as /api/analyze
    GET  /api/ks/market/slot/<slot_id>  shadow KS bill of a cleared hourly slot
    GET  /api/ks/health
    GET  /ks                            comparison page (web/ks.html)

Registered by run_with_ks.py only; backend/server.py is not edited.
"""
from __future__ import annotations

import os
from flask import Blueprint, jsonify, request, send_from_directory

import ks_bridge
import ks_pricing as KP

WEB_DIR = os.path.join(ks_bridge.HERE, "web")
bp_ks = Blueprint("ks_pricing_rule", __name__)


@bp_ks.route("/api/ks/health", methods=["GET"])
def ks_health():
    return jsonify(ok=True, proposed=KP.PROPOSED, rules=KP.ALL_RULES)


@bp_ks.route("/api/ks/compare", methods=["POST"])
def ks_compare():
    payload = request.get_json(silent=True) or {}
    tou = payload.pop("tou", None)
    return jsonify(ks_bridge.analyze_with_ks(payload, tou=tou))


@bp_ks.route("/api/ks/market/slot/<slot_id>", methods=["GET"])
def ks_market_slot(slot_id):
    return jsonify(ks_bridge.reprice_market_slot(slot_id))


@bp_ks.route("/ks", methods=["GET"])
def ks_page():
    return send_from_directory(WEB_DIR, "ks.html")
