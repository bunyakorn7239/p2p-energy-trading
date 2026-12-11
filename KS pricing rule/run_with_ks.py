"""
run_with_ks.py — start the EXISTING web app with the KS pricing rule added.

    python "KS pricing rule/run_with_ks.py"                    (port 5001)
    gunicorn --chdir "KS pricing rule" run_with_ks:app          (deploy)

What it does: import backend/server.py exactly as `python server.py` would
(same Flask app, same routes, same Safety 1/2, same hourly market), then
register one extra Blueprint (/api/ks/*, /ks). No file outside this folder is
edited, so `python backend/server.py` still runs the original app unchanged.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(os.path.dirname(HERE), "backend")
for p in (BACKEND, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)
os.chdir(BACKEND)            # server.py reads paths relative to backend/

import server                # noqa: E402  existing app (routes registered on import)
from ks_api import bp_ks     # noqa: E402

if "ks_pricing_rule" not in server.app.blueprints:
    server.app.register_blueprint(bp_ks)
app = server.app

if __name__ == "__main__":
    print("P2P app + KS pricing rule  ->  http://localhost:5001  (KS page: /ks)")
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5001)), debug=False)
