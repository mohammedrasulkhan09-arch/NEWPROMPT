from flask import Flask, render_template, request, jsonify
from database import init_db, query, execute
from swarm import coordinate_response
from datetime import datetime, timezone

app = Flask(__name__)
init_db()

@app.get("/")
def home():
    return render_template("index.html")

@app.get("/api/dashboard")
def dashboard():
    return jsonify({
        "incidents": query("SELECT * FROM incidents ORDER BY created_at DESC"),
        "inventory": query("SELECT * FROM inventory ORDER BY item"),
        "vehicles": query("SELECT * FROM vehicles ORDER BY id"),
        "orders": query("SELECT * FROM relief_orders ORDER BY created_at DESC LIMIT 20"),
        "stats": {
            "active_incidents": query("SELECT COUNT(*) AS n FROM incidents WHERE status != 'Resolved'")[0]["n"],
            "available_vehicles": query("SELECT COUNT(*) AS n FROM vehicles WHERE status = 'Available'")[0]["n"],
            "open_orders": query("SELECT COUNT(*) AS n FROM relief_orders WHERE status != 'Delivered'")[0]["n"],
            "inventory_items": query("SELECT COUNT(*) AS n FROM inventory")[0]["n"]
        }
    })

@app.post("/api/incidents")
def create_incident():
    d = request.get_json(force=True)
    required = ["name", "location", "severity", "people"]
    if any(not str(d.get(k, "")).strip() for k in required):
        return jsonify(error="Please complete all required incident fields."), 400
    if int(d["people"]) < 1:
        return jsonify(error="Affected population must be at least 1."), 400
    execute("""INSERT INTO incidents(name,location,severity,people,weather,lat,lng,status)
        VALUES(?,?,?,?,?,?,?,'Active')""",
        (d["name"],d["location"],d["severity"],int(d["people"]),
         d.get("weather","Unknown"),float(d.get("lat",17.385)),float(d.get("lng",78.4867))))
    return jsonify(ok=True)

@app.post("/api/inventory")
def update_inventory():
    d=request.get_json(force=True)
    if not d.get("item") or int(d.get("quantity",-1)) < 0:
        return jsonify(error="Enter an item and a non-negative quantity."),400
    execute("UPDATE inventory SET quantity=? WHERE item=?",(int(d["quantity"]),d["item"]))
    return jsonify(ok=True)

@app.post("/api/vehicles")
def update_vehicle():
    d=request.get_json(force=True)
    execute("UPDATE vehicles SET status=?, lat=?, lng=? WHERE id=?",
            (d["status"],float(d["lat"]),float(d["lng"]),int(d["id"])))
    return jsonify(ok=True)

@app.post("/api/coordinate")
def coordinate():
    d=request.get_json(force=True)
    incident=query("SELECT * FROM incidents WHERE id=?",(int(d["incident_id"]),))
    if not incident: return jsonify(error="Incident not found."),404
    inv=query("SELECT * FROM inventory")
    fleet=query("SELECT * FROM vehicles")
    blocked=query("SELECT * FROM road_segments WHERE blocked=1")
    result=coordinate_response(incident[0],inv,fleet,blocked)
    order_id=execute("""INSERT INTO relief_orders(incident_id,priority,summary,vehicle,route,status,created_at)
        VALUES(?,?,?,?,?,'Awaiting approval',?)""",
        (incident[0]["id"],result["priority"],result["summary"],
         result["assignment"]["vehicle"] or "Unassigned",
         " → ".join(result["route"]["nodes"]),datetime.now(timezone.utc).isoformat()))
    result["order_id"]=order_id
    return jsonify(result)

@app.post("/api/orders/<int:order_id>/status")
def order_status(order_id):
    d=request.get_json(force=True)
    allowed={"Approved","Dispatched","Delivered","Cancelled"}
    if d.get("status") not in allowed: return jsonify(error="Invalid status."),400
    execute("UPDATE relief_orders SET status=? WHERE id=?",(d["status"],order_id))
    if d["status"]=="Dispatched":
        order=query("SELECT vehicle FROM relief_orders WHERE id=?",(order_id,))
        if order and order[0]["vehicle"]!="Unassigned":
            execute("UPDATE vehicles SET status='On mission' WHERE name=?",(order[0]["vehicle"],))
    return jsonify(ok=True)

@app.get("/api/health")
def health():
    return jsonify(status="ok", service="RESQ-SWARM", mode="simulation")

if __name__=="__main__":
    app.run(host="127.0.0.1",port=5000,debug=True)
